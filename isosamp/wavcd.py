"""Sample CDs as folders of WAVs (CD rips with the programs gone): each sound
becomes a preset, rebuilt from what the WAVs still carry.

A disc is a folder of folders of WAVs, often the volumes of an Akai CD
("Partition A/BRASS 1/TRP C3.wav"). What is left of each sound is its
samples' `smpl` chunks (root key, loop) and their names. So, per folder:

**Sounds.** A sample's *family* is its name without the note ("TRP C3",
"ADHYPA24" -> "TRP", "ADHYPA"), a left/right marker ("-L", "R ") or a
trailing number. One family is one sound. Akai's 12-character names cut
some names short ("R  F#1  DANC" beside "F#1  DANCE-L"), so a family whose
key starts another's is the same family.

**Root keys.** From `smpl` when it says something: a root other than 60,
or roots that differ within the family (60 is what most converters write
when they know nothing). Otherwise from a note in the name, with the
disc's octave convention: the offset most of the disc's samples with both
a note and a telling `smpl` show (C3 = 48 on some discs, 60 on others).
Failing both, the pitch is measured (YIN, isosamp/pitch.py) when that is clear.

**Key map.** Roots that differ make a multisample, the keyboard split
half-way between roots. A family whose samples share one root (or have
none) is a kit: one sample per key from C2 at its own pitch (Optigan
discs, drum hits, loops). Several samples on one root with others on
other roots are takes: the first take of each root makes the preset, the
second a preset "... 2", and so on. Families that differ only in a final
P / M / F (Xsample: "TROP", "TROM", "TROF") are velocity layers of one
preset, soft to loud. Left and right samples of the same root and length
are joined into a stereo sample; otherwise they are panned.

**Envelope.** None of the programs' settings survive, so presets play the
samples as they are: looped samples sustain and release in 0.3 s, one-shot
multisamples release in 0.25 s, kits play out (1.5 s release)."""
from __future__ import annotations

import re
import struct
from collections import Counter
from functools import lru_cache
from pathlib import Path

import numpy as np

DRUMS = re.compile(r"DRUM|KIT|PERC|KICK|SNARE|HHAT|HI-?HAT|CYMB|TOM|CLAP|BD|SD|HH|HITS?\b|FX|"
                   r"LOOP|BREAK|BEAT|GROOVE|SEQ", re.I)
NOTE = re.compile(r"(?<![A-Z0-9#])([A-G])(#|B(?![A-Z]))?(-?\d)(?![\d.+]|[A-Z]{2})")
LR = re.compile(r"(?:[\s_.-]+-?|-)\(?([LR])\)?$|^([LR])\s+|\s([LR])\s")
KIT_FIRST = 36            # C2
KIT_KEYS = 92             # up to key 127
SEMI = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


# ── reading ─────────────────────────────────────────────────────────────────

def header(path: Path) -> dict | None:
    """fmt and smpl of a WAV without reading its audio: rate, channels, bits,
    frames, root (None without smpl), loop (start, end exclusive) or None."""
    try:
        with open(path, "rb") as f:
            h = f.read(12)
            if h[:4] != b"RIFF" or h[8:12] != b"WAVE":
                return None
            out = {"root": None, "loop": None}
            while True:
                c = f.read(8)
                if len(c) < 8:
                    break
                cid, n = c[:4], struct.unpack("<I", c[4:])[0]
                if cid == b"fmt ":
                    b = f.read(n)
                    fmt, ch, rate = struct.unpack_from("<HHI", b)
                    out.update(ch=ch, rate=rate, bits=struct.unpack_from("<H", b, 14)[0], fmt=fmt)
                elif cid == b"smpl":
                    b = f.read(n)
                    out["root"] = struct.unpack_from("<I", b, 12)[0]
                    if n >= 52 and struct.unpack_from("<I", b, 28)[0]:
                        ls, le = struct.unpack_from("<II", b, 44)
                        out["loop"] = (ls, le + 1)
                elif cid == b"data":
                    out["data"] = n
                    f.seek(n + (n & 1), 1)
                else:
                    f.seek(n + (n & 1), 1)
                if n & 1 and cid in (b"fmt ", b"smpl"):
                    f.seek(1, 1)
    except OSError:
        return None
    if "rate" not in out or "data" not in out or out["bits"] not in (8, 16, 24) or out["fmt"] not in (1, 0xFFFE):
        return None
    out["frames"] = out["data"] // (out["ch"] * out["bits"] // 8)
    if out["loop"] and not (0 <= out["loop"][0] < out["loop"][1] <= out["frames"]):
        out["loop"] = None
    return out if out["frames"] > 0 else None


def read_pcm(path: Path) -> tuple[np.ndarray, int]:
    """int16 frames x channels, and the rate; 8- and 24-bit WAVs converted."""
    b = path.read_bytes()
    pos, ch, rate, bits, pcm = 12, 1, 44100, 16, None
    while pos + 8 <= len(b):
        cid, n = b[pos:pos + 4], struct.unpack_from("<I", b, pos + 4)[0]
        c = b[pos + 8:pos + 8 + n]
        if cid == b"fmt ":
            _, ch, rate = struct.unpack_from("<HHI", c)
            bits = struct.unpack_from("<H", c, 14)[0]
        elif cid == b"data":
            pcm = c
        pos += 8 + n + (n & 1)
    if bits == 16:
        x = np.frombuffer(pcm[:len(pcm) // (2 * ch) * 2 * ch], "<i2")
    elif bits == 8:
        x = ((np.frombuffer(pcm, np.uint8).astype(np.int16) - 128) << 8)
    else:
        a = np.frombuffer(pcm[:len(pcm) // (3 * ch) * 3 * ch], np.uint8).reshape(-1, 3)
        x = (a[:, 1].astype(np.int16) | (a[:, 2].astype(np.int16) << 8)).astype(np.int16)
    x = x[:len(x) // ch * ch]
    return x.reshape(-1, ch).astype("<i2"), rate


PITCH_CACHE = Path(__file__).resolve().parents[1] / "out" / "wavcd-pitch.json"
_cache: dict | None = None


def detect_pitch(path: Path) -> int | None:
    """detect_pitch_uncached, remembered in out/wavcd-pitch.json by path,
    size and time (measuring takes most of the time of planning a disc)."""
    import json
    global _cache
    if _cache is None:
        try:
            _cache = json.loads(PITCH_CACHE.read_text())
        except (OSError, ValueError):
            _cache = {}
    st = path.stat()
    key = f"{path}|{st.st_size}|{int(st.st_mtime)}"
    if key not in _cache:
        _cache[key] = detect_pitch_uncached(path)
        _cache["_dirty"] = True
    return _cache[key]


def save_pitch_cache() -> None:
    import json
    if _cache and _cache.pop("_dirty", False):
        PITCH_CACHE.parent.mkdir(exist_ok=True)
        PITCH_CACHE.write_text(json.dumps(_cache))


def detect_pitch_uncached(path: Path) -> int | None:
    """The MIDI key of a clearly pitched sample (YIN, isosamp/pitch.py, over
    its loop or the part after the attack), or None."""
    from .pitch import detect
    from .s900 import PITCHED
    h = header(path)
    try:
        pcm, rate = read_pcm(path)
    except Exception:
        return None
    note, conf = detect(pcm.mean(axis=1), rate, (h["loop"][0], h["loop"][1] - 1) if h and h["loop"] else None)
    if conf < PITCHED or not 0 <= note <= 127:
        return None
    return int(round(note))


# ── names ───────────────────────────────────────────────────────────────────

def _clean(stem: str) -> str:
    s = re.sub(r"\.(AIF|AIFF|WAV)$", "", stem.upper())
    return re.sub(r"\s+", " ", s).strip()


def side(stem: str) -> str:
    """'L', 'R' or '' from a left/right marker."""
    m = LR.search(_clean(stem))
    return next((g for g in m.groups() if g), "") if m else ""


def name_note(stem: str) -> int | None:
    """The key a note in the name says, C4 = 60 ('TRP C3' -> 48), or None."""
    s = LR.sub(" ", _clean(stem))
    found = list(NOTE.finditer(s))
    if not found:
        return None
    m = found[-1]
    k = 12 * (int(m.group(3)) + 1) + SEMI[m.group(1)] + (1 if m.group(2) == "#" else -1 if m.group(2) else 0)
    return k if 0 <= k <= 127 else None


def family(stem: str) -> str:
    """The sound a sample belongs to: its name without note, side marker or
    trailing number ('TRP C3' -> 'TRP', 'ADHYPA24' -> 'ADHYPA')."""
    s = LR.sub(" ", _clean(stem))
    found = list(NOTE.finditer(s))
    if found:       # the number before a note names the sound ("A21 C1")
        m = found[-1]
        s = s[:m.start()] + " " + s[m.end():]
        s = re.sub(r"[\s_.#-]+$", "", s)
    else:
        s = re.sub(r"[\s_.#-]*\d*[\s_.#-]*$", "", s)
    s = re.sub(r"\s+", " ", s).strip(" -_.")
    return s


def loose_family(stem: str) -> str:
    """A coarser family: the letters of the name alone, notes and numbers
    gone ("48-BOLERO WE" -> "BOLEROWE", "01 152PSYKO3" -> "PSYKO",
    "51501C#" -> "")."""
    s = LR.sub(" ", _clean(stem))
    s = NOTE.sub(" ", s)
    s = re.sub(r"(?<=\d)[A-G](#|B)?(?![A-Z])", " ", s)
    return re.sub(r"[^A-Z]", "", s)


def _natural(s: str) -> list:
    return [int(t) if t.isdigit() else t.casefold() for t in re.split(r"(\d+)", s)]


# ── sounds ──────────────────────────────────────────────────────────────────

def _families(stems: list[str], rx: str = "") -> dict[str, list[str]]:
    fams: dict[str, list[str]] = {}
    for s in sorted(stems, key=_natural):
        m = re.match(rx, s, re.I) if rx else None
        fams.setdefault(m.group(1) if m else family(s), []).append(s)
    if rx:
        return fams
    # names cut short: a key that starts another key is the same family
    keys = sorted(fams, key=len, reverse=True)
    for k in keys:
        if len(k) < 3 or k not in fams:
            continue
        for other in list(fams):
            if other != k and len(other) > len(k) and other.startswith(k) and len(other) - len(k) <= 2:
                fams[other] += fams.pop(k)
                break
    return fams


def _vel_groups(fams: dict[str, list[str]]) -> list[list[str]]:
    """Families differing only in a final P / M / F, soft to loud; the rest
    alone."""
    order = {"P": 0, "M": 1, "F": 2}
    by_base: dict[str, list[str]] = {}
    for k in fams:
        if len(k) >= 3 and k[-1] in order and k[-2] != " ":
            by_base.setdefault(k[:-1], []).append(k)
    out, used = [], set()
    for base, ks in by_base.items():
        if len(ks) >= 2 and len({k[-1] for k in ks}) == len(ks):
            out.append(sorted(ks, key=lambda k: order[k[-1]]))
            used |= set(ks)
    out += [[k] for k in fams if k not in used]
    return sorted(out, key=lambda g: _natural(g[0]))


def disc_offset(heads: dict[str, dict]) -> int:
    """The disc's octave convention: smpl root minus name note (C4 = 60),
    taken where both exist and the root is not the default 60."""
    c = Counter()
    for rel, h in heads.items():
        n = name_note(Path(rel).stem)
        if n is not None and h["root"] not in (None, 60):
            d = h["root"] - n
            if d % 12 == 0 and abs(d) <= 24:
                c[d] += 1
    return c.most_common(1)[0][0] if c else 0


def _roots(root: Path, rels: list[str], heads: dict, offset: int) -> dict[str, int | None]:
    smpl = {r: heads[r]["root"] for r in rels}
    if all(v is not None for v in smpl.values()) and (
            len(set(smpl.values())) > 1 or next(iter(smpl.values())) != 60):
        return smpl
    names = {r: name_note(Path(r).stem) for r in rels}
    if all(v is not None for v in names.values()) and (len(rels) == 1 or len(set(names.values())) > 1):
        return {r: max(0, min(127, v + offset)) for r, v in names.items()}
    return {r: None for r in rels}


def _zones_split(roots: list[int]) -> list[tuple[int, int]]:
    """Key range of each (sorted, distinct) root: split half-way."""
    out = []
    for i, r in enumerate(roots):
        lo = 0 if i == 0 else (roots[i - 1] + r) // 2 + 1
        hi = 127 if i == len(roots) - 1 else (r + roots[i + 1]) // 2
        out.append((lo, hi))
    return out


def _one_shots(root: Path, rels: list[str], heads: dict) -> bool:
    """A folder of hits and noises: hardly a loop, no root other than the
    default, no notes in the names, and hardly a sample of clear pitch."""
    if len(rels) < 3 or sum(bool(heads[r]["loop"]) for r in rels) > len(rels) // 10:
        return False
    if any(heads[r]["root"] not in (None, 60) for r in rels):
        return False
    if sum(name_note(Path(r).stem) is not None for r in rels) * 4 > len(rels):
        return False
    probe = rels[:: max(1, len(rels) // 12)][:12]
    return sum(detect_pitch(root / r) is not None for r in probe) * 4 <= len(probe)


def plan_folder(root: Path, folder: str, rels: list[str], heads: dict, offset: int,
                drumish: bool, rx: str = "", kit: bool = False) -> list[dict]:
    """The presets of one folder: dicts with name, layers [[zone...]] (one
    list per velocity layer), kind ('multi', 'kit' or 'single'). A folder
    that comes out mostly as single samples is planned again with the
    coarser families (loose_family)."""
    out = _plan_folder(root, folder, rels, heads, offset, drumish, rx, kit)
    small = sum(p["kind"] == "single" or (p["kind"] == "kit" and len(p["layers"][0]) <= 4)
                for p in out)
    if not rx and not kit and small >= 4 and small * 2 >= len(out):
        again = _plan_folder(root, folder, rels, heads, offset, drumish, "", False, loose=True)
        if len(again) < len(out):
            out = again
    kits = [p for p in out if p["kind"] == "kit"]
    if len(kits) >= 4 and not kit:
        # many little kits: one kit of the folder, sound after sound
        items = []
        for p in kits:
            items += [z["rel"] for z in p["layers"][0]]
        fname = Path(folder).name if folder else ""
        rest = [p for p in out if p["kind"] != "kit"]
        for i in range(0, len(items), KIT_KEYS):
            zones = [dict(rel=it, lo=KIT_FIRST + j, hi=KIT_FIRST + j, root=KIT_FIRST + j, pan=0)
                     for j, it in enumerate(items[i:i + KIT_KEYS])]
            rest.append({"name": _pname(fname, "Kit" if i == 0 else f"Kit {i // KIT_KEYS + 1}", bool(rest) or i > 0),
                         "kind": "kit", "layers": [zones]})
        out = rest
    return out


def _plan_folder(root: Path, folder: str, rels: list[str], heads: dict, offset: int,
                 drumish: bool, rx: str = "", kit: bool = False, loose: bool = False) -> list[dict]:
    stems = {Path(r).stem: r for r in rels}
    fname = Path(folder).name if folder else ""
    if loose:
        fams = {}
        for x in sorted(stems, key=_natural):
            fams.setdefault(loose_family(x), []).append(x)
    else:
        fams = _families(list(stems), rx)
    if kit:
        out = []
        for fam, ss in fams.items():
            rs = [stems[x] for x in ss]
            for i, (_k, zones) in enumerate(_kit(rs, {r: None for r in rs}, {r: "" for r in rs})):
                out.append({"name": _pname("", fam if i == 0 else f"{fam} {i + 1}", True),
                            "kind": "kit", "layers": [zones]})
        return out
    # a folder whose samples all have their own root (a smpl other than the
    # default 60) is one instrument, however its names run (Mellotron:
    # "A#18VOICE CH", "C#38VOICE CH"; "300 STRINGS": cellos below violas)
    if not drumish and not kit and not rx and _one_shots(root, rels, heads):
        drumish = True
    if drumish and not any(heads[r]["loop"] for r in rels):
        # a folder of drum one-shots: one kit
        rs = sorted(rels, key=lambda r: _natural(Path(r).stem))
        sides = {r: side(Path(r).stem) for r in rs}
        return [{"name": _pname(fname, "Kit" if i == 0 else f"Kit {i + 1}", i > 0), "kind": "kit",
                 "layers": [zones]}
                for i, (_k, zones) in enumerate(_kit(rs, {r: None for r in rs}, sides))]
    sm = [heads[r]["root"] for r in rels if side(Path(r).stem) != "R"]
    if len(fams) > 1 and None not in sm and len(sm) >= 3 and len(set(sm)) == len(sm) \
            and set(sm) != {60}:
        fams = {fname or "Sound": sorted(stems, key=_natural)}
    out = []
    for vg in _vel_groups(fams):
        layers = []
        kinds = set()
        for fam in vg:
            members = [stems[s] for s in fams[fam]]
            presets = _family_presets(root, members, heads, offset, drumish)
            kinds |= {k for k, _ in presets}
            layers.append(presets)
        # velocity layers only when every layer is one preset; else each alone
        if len(vg) > 1 and all(len(p) == 1 for p in layers):
            label = vg[0][:-1].strip()
            out.append({"name": _pname(fname, label, len(fams) > len(vg)), "kind": kinds.pop() if len(kinds) == 1 else "multi",
                        "layers": [p[0][1] for p in layers]})
            continue
        for fam, presets in zip(vg, layers):
            for i, (kind, zones) in enumerate(presets):
                label = fam if i == 0 else f"{fam} {i + 1}".strip()
                out.append({"name": _pname(fname, label, len(fams) > 1 or i > 0), "kind": kind,
                            "layers": [zones]})
    # one-shots of no pitch (hits, noises) together as one kit
    loose = [p for p in out if p["kind"] == "loose"]
    if len(loose) >= 2:
        out = [p for p in out if p["kind"] != "loose"]
        rs = [p["layers"][0][0]["rel"] for p in loose]
        for i, (_k, zones) in enumerate(_kit(rs, {r: None for r in rs}, {r: "" for r in rs})):
            out.append({"name": _pname(fname, "Kit" if i == 0 else f"Kit {i + 1}", True), "kind": "kit",
                        "layers": [zones]})
    for p in out:
        if p["kind"] == "loose":
            p["kind"] = "single"
    names: Counter = Counter()
    for p in out:       # unique within the folder
        names[p["name"]] += 1
        if names[p["name"]] > 1:
            p["name"] = f"{p['name'][:13]} {names[p['name']]}"
    return out


def _pname(folder: str, fam: str, several: bool) -> str:
    folder = re.sub(r"\s+", " ", folder).strip()
    fam = fam.title() if fam.isupper() else fam
    if not several or not fam:
        n = folder or fam
    elif not folder or fam.casefold().startswith(folder.casefold()[:6]) or (
            len(fam) >= 5 and len(re.findall(r"[A-Za-z]", fam)) >= 4 and fam != "Kit"):
        n = fam
    else:
        n = f"{folder[:16 - min(len(fam), 8) - 1]} {fam[:8]}"
    n = n.title() if n.isupper() else n
    return n[:16].strip() or "Sound"


def _family_presets(root: Path, members: list[str], heads: dict, offset: int,
                    drumish: bool) -> list[tuple[str, list[dict]]]:
    """(kind, zones) per preset of one family. A zone: rel (or (left, right)),
    lo, hi, root, pan."""
    roots = _roots(root, members, heads, offset)
    # stereo pairs: same root, one L one R
    sides = {r: side(Path(r).stem) for r in members}
    if len(members) > 1 and all(v is None for v in roots.values()) and not drumish:
        det = {r: detect_pitch(root / r) for r in members}
        if sum(v is not None for v in det.values()) >= max(2, len(members) * 0.75) and \
                len({v for v in det.values() if v is not None}) > 1:
            roots = {r: det[r] if det[r] is not None else None for r in members}
            members = [r for r in members if roots[r] is not None]
    by_root: dict = {}
    for r in members:
        by_root.setdefault(roots[r], []).append(r)
    known = sorted(k for k in by_root if k is not None)
    if len(members) == 1:
        r = members[0]
        k = roots[r]
        if k is None and not drumish:
            k = detect_pitch(root / r)
        if k is None and not heads[r]["loop"]:
            return [("loose", [dict(rel=r, lo=0, hi=127, root=60, pan=0)])]
        return [("single", [dict(rel=r, lo=0, hi=127, root=60 if k is None else k, pan=0)])]
    if len(known) <= 1 or None in by_root:
        return _kit(members, roots, sides)
    # pair L/R within each root
    takes: dict[int, list] = {}
    for k in known:
        rs = by_root[k]
        ls = [r for r in rs if sides[r] == "L"]
        rr = [r for r in rs if sides[r] == "R"]
        rest = [r for r in rs if not sides[r]]
        items = [(a, b) for a, b in zip(ls, rr)] + [(x,) for x in ls[len(rr):] + rr[len(ls):]] + [(x,) for x in rest]
        takes[k] = items
    n = max(len(v) for v in takes.values())
    if drumish and all(not heads[r]["loop"] for r in members):
        # a drum map: each sample on its own key
        zones = []
        for k in known:
            for item in takes[k][:1]:
                zones.append(_zone(item, k, k, k))
        return [("kit", zones)]
    out = []
    for t in range(n):
        ks = [k for k in known if len(takes[k]) > t]
        if t > 0 and len(ks) < 2:
            break
        zones = [_zone(takes[k][t], lo, hi, k) for k, (lo, hi) in zip(ks, _zones_split(ks))]
        out.append(("multi", zones))
    return out


def _zone(item: tuple, lo: int, hi: int, root: int) -> dict:
    return dict(rel=item if len(item) == 2 else item[0], lo=lo, hi=hi, root=root, pan=0)


def _kit(members: list[str], roots: dict, sides: dict) -> list[tuple[str, list[dict]]]:
    """One sample (or L/R pair) per key from C2, at its own pitch; KIT_KEYS
    per preset."""
    items, used = [], set()
    for r in members:
        if r in used:
            continue
        mate = None
        if sides[r] in ("L", "R"):
            want = "R" if sides[r] == "L" else "L"
            fam = LR.sub(" ", _clean(Path(r).stem)).strip()
            mate = next((m for m in members if m not in used and m != r and sides[m] == want
                         and LR.sub(" ", _clean(Path(m).stem)).strip() == fam), None)
        if mate:
            used |= {r, mate}
            items.append((r, mate) if sides[r] == "L" else (mate, r))
        else:
            used.add(r)
            items.append((r,))
    out = []
    for i in range(0, len(items), KIT_KEYS):
        zones = []
        for j, it in enumerate(items[i:i + KIT_KEYS]):
            k = KIT_FIRST + j
            zones.append(dict(rel=it if len(it) == 2 else it[0], lo=k, hi=k, root=k, pan=0))
        out.append(("kit", zones))
    return out


# ── the disc ────────────────────────────────────────────────────────────────

def is_collection(path: Path) -> bool:
    """A folder of folders of WAVs longer than single cycles, with no
    programs or banks: a sample CD as WAVs."""
    if not path.is_dir():
        return False
    from .akwf import _frames
    files = list(path.rglob("*"))
    # a program anywhere makes it a CD with programs, even if folders of
    # plain WAVs come first (Akai S6000 CD-ROM 3 and 5, World Sounds)
    if any(p.suffix.lower() in (".akp", ".exb", ".e4b", ".img", ".hfe", ".eii", ".out")
           for p in files):
        return False
    n = 0
    for p in files:
        if p.suffix.lower() == ".wav" and not p.name.startswith("."):
            if _frames(p) > 4096:
                return True
            n += 1
            if n >= 16:
                return False
    return False


@lru_cache(maxsize=8)
def index(path: str) -> tuple:
    """(heads by rel path, folders: rel folder -> [rel wav]) of a disc."""
    root = Path(path)
    heads, folders = {}, {}
    for p in sorted(root.rglob("*")):
        if p.suffix.lower() != ".wav" or p.name.startswith(".") or not p.is_file():
            continue
        rel = p.relative_to(root).as_posix()
        h = header(p)
        if h is None:
            continue
        heads[rel] = h
        folders.setdefault(str(Path(rel).parent) if "/" in rel else "", []).append(rel)
    return heads, folders


@lru_cache(maxsize=8)
def presets(path: str, rx: str = "", kit: bool = False) -> tuple:
    """(folder, preset plan) for every sound on the disc, in folder order.
    discs.toml can give a disc [wav] family = a regex whose group 1 is the
    sound a file belongs to, and kit = true to lay every sound out as a kit."""
    root = Path(path)
    heads, folders = index(path)
    off = disc_offset(heads)
    out = []
    for folder in sorted(folders, key=_natural):
        rels = [r for r in folders[folder] if not re.match(r"SILENCE", Path(r).stem, re.I)]
        if not rels:
            continue
        drumish = bool(DRUMS.search(folder)) or bool(DRUMS.search(root.name))
        for p in plan_folder(root, folder, rels, heads, off, drumish, rx, kit):
            out.append((folder, p))
    save_pitch_cache()
    return tuple(out)


def _rels(p: dict) -> list[str]:
    out = []
    for layer in p["layers"]:
        for z in layer:
            out += list(z["rel"]) if isinstance(z["rel"], tuple) else [z["rel"]]
    return out


def units(disc) -> list:
    from .catalog import Unit
    heads, _ = index(str(disc.path))
    out = []
    for folder, p in presets(str(disc.path), disc.wav.get("family", ""), disc.wav.get("kit", False)):
        rels = _rels(p)
        size = sum(heads[r]["frames"] * heads[r]["ch"] * 2 for r in set(rels))
        out.append(Unit(f"{folder or disc.short}/{p['name']}", p["name"], "wavcd", size,
                        (str(disc.path), folder, p), group=disc.short[:13],
                        n_presets=1, n_samples=len(set(rels))))
    return out


def add_preset(ref: tuple, bank, log: list[str], source: str) -> int:
    from models.common import Envelope, LoopType, Preset, SampleData, VoiceLayer, ZoneMapping
    from .extract import _unique
    path, folder, p = ref
    root = Path(path)
    heads, _ = index(path)
    taken = {s.name for s in bank.samples}
    made: dict = {}

    def sample(rel, key: int) -> str | None:
        if rel in made:
            return made[rel]
        try:
            if isinstance(rel, tuple):
                (l, rate), (r, rate2) = read_pcm(root / rel[0]), read_pcm(root / rel[1])
                if rate != rate2 or len(l) != len(r):
                    made[rel] = None
                    return None
                pcm = np.concatenate([l[:, :1], r[:, :1]], axis=1)
                h = heads[rel[0]]
            else:
                pcm, rate = read_pcm(root / rel)
                h = heads[rel]
        except Exception as ex:
            log.append(f"{source}: unreadable WAV {rel} ({ex})")
            made[rel] = None
            return None
        stem = Path(rel[0] if isinstance(rel, tuple) else rel).stem
        nm = _unique(LR.sub(" ", _clean(stem)).strip()[:16] if isinstance(rel, tuple) else stem.strip()[:16], taken)
        loop = h["loop"]
        bank.samples.append(SampleData(
            name=nm, data=pcm.astype("<i2").tobytes(), sample_rate=rate, channels=pcm.shape[1],
            bit_depth=16, loop_type=LoopType.FORWARD if loop else LoopType.NO_LOOP,
            loop_start=loop[0] if loop else 0, loop_end=loop[1] - 1 if loop else 0,
            root_note=key))
        made[rel] = nm
        return nm

    nl = len(p["layers"])
    vel = [(0, 127)] if nl == 1 else [(0, 79), (80, 127)] if nl == 2 else \
        [(round(128 * i / nl), round(128 * (i + 1) / nl) - 1) for i in range(nl)]
    zones, looped = [], False
    for (vlo, vhi), layer in zip(vel, p["layers"]):
        for z in layer:
            if isinstance(z["rel"], tuple):
                nm = sample(z["rel"], z["root"])
                pairs = [(nm, 0.0)] if nm else [(sample(z["rel"][0], z["root"]), -1.0),
                                                (sample(z["rel"][1], z["root"]), 1.0)]
                h = heads[z["rel"][0]]
            else:
                pairs, h = [(sample(z["rel"], z["root"]), 0.0)], heads[z["rel"]]
            looped |= bool(h["loop"])
            for nm, pan in pairs:
                if nm is None:
                    continue
                zones.append(ZoneMapping(sample_name=nm, lo_key=z["lo"], hi_key=z["hi"],
                                         lo_vel=vlo, hi_vel=vhi, root_key=z["root"], pan=pan))
    if not zones:
        log.append(f"{source}: no readable samples")
        return 0
    if p["kind"] == "kit":
        env = Envelope(attack=0.0, decay=0.0, sustain=1.0, release=1.5)
    elif looped:
        env = Envelope(attack=0.002, decay=0.0, sustain=1.0, release=0.3)
    else:
        env = Envelope(attack=0.0, decay=0.0, sustain=1.0, release=0.25)
    pr = Preset(name=p["name"][:16], voices=[VoiceLayer(zones=zones, amp_env=env)])
    pr.source = source
    bank.presets.append(pr)
    return 1


def summary(path: str, rx: str = "", kit: bool = False) -> dict:
    ps = presets(path, rx, kit)
    c = Counter(p["kind"] for _f, p in ps)
    return {"presets": len(ps), **c, "velocity": sum(len(p["layers"]) > 1 for _f, p in ps)}
