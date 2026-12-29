"""Which output banks and folders each disc becomes.

E-mu: one EMU-fs folder per disc; each group becomes one bank, or several
("Strings 1", "Strings 2") when it would exceed the bank size cap. A disc with
merge = false keeps its source banks one for one.

Akai: <disc name>/<group>/ holds the group's programs and WAVs. A source E-mu
bank that is kept whole (merge = false) gets its own subfolder."""
from __future__ import annotations

import re
from dataclasses import dataclass

from .catalog import Disc, Unit

EMU_NAME = 16
MAX_PRESETS = 1000      # E4B limits
MAX_SAMPLES = 999
AUTO_MERGE_BELOW = 8 * 2**20
AKAI_SPLIT_ABOVE = 1900 * 2**20  # a FAT16 disk holds 2 GB; a larger category is split
AKAI_FOLDER_CAP = 1500 * 2**20   # into folders of at most this   # merge = "auto": source banks smaller than this are merged


@dataclass
class EmuBank:
    disc: Disc
    folder: str          # EMU-fs folder (16 chars)
    name: str            # bank name (16 chars)
    units: list[Unit]
    group: str = ""

    @property
    def size(self) -> int:
        """Sample bytes, each shared sample counted once."""
        shared = _shared_sizes(self.disc, self.units)
        if not shared:
            return sum(u.size for u in self.units)
        ids = set().union(*(shared[id(u)] for u in self.units))
        return sum(shared["len"][i] for i in ids)


@dataclass
class AkaiFolder:
    disc: Disc
    path: tuple[str, ...]
    units: list[Unit]
    group: str = ""


def emu_name(s: str) -> str:
    s = re.sub(r"\s+", " ", s.encode("ascii", "replace").decode()).strip()
    return s[:EMU_NAME]


def _pack(disc: Disc, units: list[Unit], cap: int, target: str = "emu",
          max_presets: int = MAX_PRESETS, max_samples: int = MAX_SAMPLES) -> list[list[Unit]]:
    """Keep the disc's order; start a new bank when the next unit would push
    it over the size cap or E4B's preset or sample count.

    Roland patches and Emulator X presets share samples, so a bank's size is
    its distinct samples. Each unit then goes to the first bank where its new
    samples fit (first fit): presets on the same samples are seldom adjacent,
    and one bank holds them all for the cost of one. A bank whose first unit
    is already over the cap still takes units that add no samples."""
    shared = _shared_sizes(disc, units, target)
    if not shared:
        bins: list[list[Unit]] = [[]]
        tot = [0, 0, 0]
        for u in units:
            np_, ns = disc.count(u)
            if bins[-1] and (tot[0] + u.size > cap or tot[1] + np_ > max_presets
                             or tot[2] + ns > max_samples):
                bins.append([])
                tot = [0, 0, 0]
            bins[-1].append(u)
            tot = [tot[0] + u.size, tot[1] + np_, tot[2] + ns]
        return bins
    size_of = shared["len"]
    bins, seen, tots = [], [], []      # per bank: units, sample ids, [bytes, presets]
    for u in units:
        np_ = disc.count(u)[0]
        ids = shared[id(u)]
        for b, sn, t in zip(bins, seen, tots):
            new = ids - sn
            add = sum(size_of[i] for i in new)
            if ((not new or t[0] + add <= cap) and t[1] + np_ <= max_presets
                    and len(sn) + len(new) <= max_samples):
                b.append(u)
                sn |= new
                t[0] += add
                t[1] += np_
                break
        else:
            bins.append([u])
            seen.append(set(ids))
            tots.append([sum(size_of[i] for i in ids), np_])
    return bins


def _shared_sizes(disc: Disc, units: list[Unit], target: str = "emu") -> dict:
    """For Roland patches and Emulator X presets: each unit's sample ids, and
    every sample's size."""
    if units and units[0].kind == "exb":
        from .exb import LIMIT, fit, read_bank, sample_bytes
        out: dict = {}
        sizes: dict = {}
        for u in units:       # as trimmed to fit the sampler (exb.fit)
            path, rel, pr = u.ref
            b = read_bank(path, rel)
            f = fit(b, pr, LIMIT[target])
            ids = set() if f["skip"] else {(rel, i, f["div"], f["mono"]) for i in f["sids"]}
            out[id(u)] = ids
            for k in ids:
                sizes[k] = sample_bytes(b, k[1]) // k[2] // (b["channels"].get(k[1], 1) if k[3] else 1)
        out["len"] = sizes
        return out
    if not units or units[0].kind != "roland":
        return {}
    from .roland import patch_samples, read_disc
    d = read_disc(str(disc.path))
    out: dict = {id(u): patch_samples(d, u.ref) for u in units}
    out["len"] = [s["audio_len"] for s in d["samples"]]
    return out


def emu_plan(disc: Disc, bank_mb: int) -> list[EmuBank]:
    cap = bank_mb * 2**20
    banks = []
    for group, units in disc.groups().items():
        if not disc.merge:
            banks += [EmuBank(disc, disc.short, emu_name(u.name), [u], group) for u in units]
            continue
        if (disc.merge == "auto" and not disc.is_akai and not disc.is_roland and not disc.is_exb
                and not disc.is_floppies and not disc.is_waves and not disc.is_wavcd):
            # E-mu CDs: a large source bank is already a sensible unit; only
            # small ones (one-preset "sprint" banks and the like) are merged.
            big = [u for u in units if u.size >= AUTO_MERGE_BELOW]
            banks += [EmuBank(disc, disc.short, emu_name(u.name), [u], group) for u in big]
            units = [u for u in units if u.size < AUTO_MERGE_BELOW]
            if not units:
                continue
        bins = _pack(disc, units, cap)
        for i, b in enumerate(bins, 1):
            name = group if len(bins) == 1 else f"{group[:EMU_NAME - 3]} {i}"
            banks.append(EmuBank(disc, disc.short, emu_name(name), b, group))
    # EMU-fs folders hold at most 100 banks.
    if len(banks) > 100:
        for i, b in enumerate(banks):
            b.folder = emu_name(f"{disc.short[:13]} {i // 100 + 1}")
    return banks


def path_name(s: str) -> str:
    """A folder or file name the S6000 and FAT accept."""
    s = re.sub(r'[\\/:*?"<>|]', "-", s.encode("ascii", "replace").decode())
    return re.sub(r"\s+", " ", s).strip(" .")


def akai_plan(disc: Disc) -> list[AkaiFolder]:
    groups = disc.groups()
    out = []
    for group, units in groups.items():
        base = (path_name(disc.name),) + ((path_name(group),) if len(groups) > 1 else ())
        if disc.is_roland or disc.is_exb or disc.is_floppies or disc.is_waves or disc.is_wavcd:
            # samples shared between programs: split only a category too big
            # for one disk, into "<group> 1", "<group> 2", ...
            sh = _shared_sizes(disc, units, "akai")
            total = sum(sh["len"][i] for i in set().union(*(sh[id(u)] for u in units))) \
                if sh else sum(u.size for u in units)
            bins = [units] if total <= AKAI_SPLIT_ABOVE else \
                _pack(disc, units, AKAI_FOLDER_CAP, "akai", 10**9, 10**9)
            if len(bins) == 1:
                out.append(AkaiFolder(disc, base, units, group))
            else:
                stem = base if len(groups) > 1 else base + (path_name(group),)
                out += [AkaiFolder(disc, stem[:-1] + (path_name(f"{group} {i}"),), b, group)
                        for i, b in enumerate(bins, 1)]
        elif disc.is_akai or disc.merge is True:
            out.append(AkaiFolder(disc, base, units, group))
        else:
            out += [AkaiFolder(disc, base + (path_name(u.name),), [u], group) for u in units]
    return out
