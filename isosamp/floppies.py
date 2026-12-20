"""A collection of Akai floppies or Emulator II banks (a folder or .zip of
disk images) as one disc.

Each floppy is a unit. A disk with programs gives those; a disk without
any gives programs made from its samples (s900.auto_presets), unless it is
one of a set ("GrandPiano1", "GrandPiano2") whose programs are on another
disk: then it only lends its samples. Programs find their samples on their
own disk first, then on the other disks of the set.

Identical disks (the same image bytes) are kept once per source: the first
in disc order, then in order within the collection."""
from __future__ import annotations

import hashlib
import re
from functools import lru_cache
from pathlib import Path

from .floppy import EII_EXTS, EXTS, family, files, raw_image
from .store import open_store

PROGRAM = {ord("P"), 0x70, 0xF0}
SAMPLE = {ord("S"), 0x73, 0xF3}


def _natural(s: str) -> list:
    return [int(t) if t.isdigit() else t.casefold() for t in re.split(r"(\d+)", s)]


def is_collection(path: Path) -> bool:
    """A folder or .zip whose files are floppy images."""
    exts = EXTS + EII_EXTS
    if path.is_file() and path.suffix.lower() == ".zip":
        return any(n.lower().endswith(exts) for n in open_store(str(path)).names)
    if path.is_dir():
        if any(p.suffix.lower() in (".akp", ".exb") for p in path.rglob("*")):
            return False
        return any(p.suffix.lower() in exts for p in path.rglob("*"))
    return False


def set_stem(name: str) -> str:
    """'Lofi bass - disk 10.IMG' -> 'Lofi bass'; 'GrandPiano1' -> 'GrandPiano'."""
    stem = name.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    s = re.sub(r"[\s_-]*(disk|part|vol\.?|pt\.?)?[\s_-]*\d+$", "", stem, flags=re.I).strip(" _-")
    return s or stem


def _bytes16(f, fam: str) -> int:
    if fam == "s900":
        return int.from_bytes(f.data[0x10:0x14], "little") * 2 if len(f.data) >= 0x14 else 0
    return max(0, f.size - 150)


@lru_cache(maxsize=64)
def index(path: str, loose: bool = False) -> tuple[dict, ...]:
    """Every disk of the collection: name (path inside it), family, md5,
    programs, samples, sample names, 16-bit size, folder and set. loose:
    only the disks at the top, not those in subfolders (discs.toml
    `loose = true`, for a folder whose subfolders are discs of their own)."""
    st = open_store(path)
    out = []
    for n in sorted(st.names, key=_natural):
        if loose and "/" in n:
            continue
        if n.lower().endswith(EII_EXTS):
            out.append(_eii_entry(st, n))
            continue
        if not n.lower().endswith(EXTS):
            continue
        try:
            img = raw_image(n, st.read(n))
        except ValueError as ex:
            out.append({"name": n, "error": str(ex)})
            continue
        fam = family(img)
        if not fam:
            out.append({"name": n, "error": "not an Akai disk, or an empty one"})
            continue
        fs = files(img)
        smp = [f for f in fs if f.type in SAMPLE]
        folder = n.rsplit("/", 1)[0] if "/" in n else ""
        out.append({"name": n, "family": fam, "md5": hashlib.md5(img).hexdigest(),
                    "programs": sum(f.type in PROGRAM for f in fs), "samples": len(smp),
                    "snames": [f.name.strip().upper() for f in smp],
                    "size": sum(_bytes16(f, fam) for f in smp),
                    "folder": folder, "set": (folder, set_stem(n).casefold())})
    return tuple(out)


def _eii_entry(st, n: str) -> dict:
    from .eii import read_bank, sample_bytes
    data = st.read(n)
    try:
        bank = read_bank(data)
    except (IndexError, ValueError) as ex:
        return {"name": n, "error": f"unreadable Emulator II bank: {ex}"}
    playable = [pr for pr in bank["presets"] if any(s for _lo, _hi, s in pr["runs"])]
    used = {v for pr in playable for _lo, _hi, s in pr["runs"] for v, _r in s}
    folder = n.rsplit("/", 1)[0] if "/" in n else ""
    if not playable:
        return {"name": n, "error": "no preset with a sample"}
    return {"name": n, "family": "eii", "md5": hashlib.md5(data).hexdigest(),
            "programs": len(playable), "samples": len(used), "snames": [],
            "size": sample_bytes(data), "folder": folder, "set": (folder, n.casefold())}


@lru_cache(maxsize=8)
def disk_files(path: str, name: str) -> tuple:
    return tuple(files(raw_image(name, open_store(path).read(name))))


@lru_cache(maxsize=8)
def duplicates(peers: tuple[tuple[str, bool], ...]) -> dict[tuple[str, bool], set[str]]:
    """{(collection, loose): disk names that repeat an earlier disk}, over the
    collections of one source in disc order."""
    seen: set[str] = set()
    out: dict = {}
    for p in peers:
        out[p] = set()
        for d in index(*p):
            if "md5" not in d:
                continue
            if d["md5"] in seen:
                out[p].add(d["name"])
            seen.add(d["md5"])
    return out


def units(disc) -> list:
    """The disc's floppies as units, grouped by subfolder, else by set
    (several disks of one name), else under the disc's own name."""
    from .catalog import Unit
    path = str(disc.path)
    idx = index(path, disc.loose)
    dup = duplicates(tuple(disc.peers)).get((path, disc.loose), set()) if disc.peers else set()
    with_programs = {d["set"] for d in idx if d.get("programs")}
    per_set: dict = {}
    for d in idx:
        if "set" in d:
            per_set[d["set"]] = per_set.get(d["set"], 0) + 1
    out = []
    for d in idx:
        if "error" in d or d["name"] in dup or not d["samples"]:
            continue
        if not d["programs"] and d["set"] in with_programs:
            continue                    # lends its samples to the set's programs
        stem = d["name"].rsplit("/", 1)[-1].rsplit(".", 1)[0]
        if d["family"] == "eii":
            from .eii import category
            group = category(stem, path) or disc.name
        elif d["folder"]:
            group = d["folder"].split("/")[0]
        elif per_set[d["set"]] >= 2:
            group = set_stem(d["name"])
        else:
            group = disc.name
        key = d["name"].rsplit(".", 1)[0]
        out.append(Unit(key, stem, "floppy", d["size"], (path, d["name"], disc.loose), group=group,
                        n_presets=d["programs"] or d["samples"], n_samples=d["samples"]))
    return out


class _SetPool:
    """Sample files by name: the disk's own, then the rest of its set's."""

    def __init__(self, path: str, loose: bool, disk: dict, own: list):
        self.path, self.loose, self.disk = path, loose, disk
        self.own = {f.name.strip().upper(): f for f in own if f.type in SAMPLE}

    def get(self, key: str):
        key = key.strip().upper()
        if key in self.own:
            return self.own[key]
        if not self.disk["programs"]:
            return None
        for d in index(self.path, self.loose):
            if d.get("set") == self.disk["set"] and d["name"] != self.disk["name"] \
                    and key in d["snames"]:
                for f in disk_files(self.path, d["name"]):
                    if f.type in SAMPLE and f.name.strip().upper() == key:
                        return f
        return None


def add_disk(ref: tuple[str, str, bool], bank, log: list[str], source: str) -> int:
    """Append one floppy's programs (or programs made from its samples)."""
    from .extract import quiet
    from .s900 import Loader, auto_presets, program_preset, read_program, s1000_sample, s900_sample
    path, name, loose = ref
    disk = next(d for d in index(path, loose) if d["name"] == name)
    if disk["family"] == "eii":
        from .eii import add_bank
        stem = name.rsplit("/", 1)[-1].rsplit(".", 1)[0]
        return add_bank(open_store(path).read(name), stem, bank, log, source)
    fs = disk_files(path, name)
    pool = _SetPool(path, loose, disk, list(fs))
    taken = {s.name for s in bank.samples}
    s900 = disk["family"] == "s900"
    loader = Loader(bank, pool, taken, log, s900_sample if s900 else s1000_sample)
    progs = [f for f in fs if f.type in PROGRAM]
    presets = []
    if not progs:
        stem = name.rsplit("/", 1)[-1].rsplit(".", 1)[0]
        presets = auto_presets(stem, [f for f in fs if f.type in SAMPLE], loader)
    elif s900:
        for f in progs:
            p = program_preset(read_program(f), loader, log)
            if p is None:
                log.append(f"{name}/{f.name}: no keygroup has a sample")
            else:
                presets.append(p)
    else:
        from parsers.akai_s3000_parser import build_preset_from_program, parse_program_bytes

        def load(sname: str):
            f = pool.get(sname)
            return f.data if f else None

        cache: dict = {}
        with quiet(log):
            for f in progs:
                prog = parse_program_bytes(f.data, fallback_name=f.name, s3000=f.type >= 0xF0)
                if prog is None:
                    log.append(f"{name}: unreadable program {f.name}")
                    continue
                missing: set = set()
                p = build_preset_from_program(prog, load, bank, fallback_name=f.name,
                                              cache=cache, taken=taken, quiet=True,
                                              missing_out=missing)
                if missing:
                    log.append(f"{name}/{f.name}: {len(missing)} sample(s) not on the disk set")
                if p is None:
                    log.append(f"{name}/{f.name}: no keygroup has a sample")
                    continue
                from .extract import fix_constant_pitch
                fix_constant_pitch(p, f.data, f.type >= 0xF0)
                presets.append(p)
    for p in presets:
        p.source = source
        bank.presets.append(p)
    return len(presets)
