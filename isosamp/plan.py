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
AUTO_MERGE_BELOW = 8 * 2**20   # merge = "auto": source banks smaller than this are merged


@dataclass
class EmuBank:
    disc: Disc
    folder: str          # EMU-fs folder (16 chars)
    name: str            # bank name (16 chars)
    units: list[Unit]
    group: str = ""

    @property
    def size(self) -> int:
        return sum(u.size for u in self.units)


@dataclass
class AkaiFolder:
    disc: Disc
    path: tuple[str, ...]
    units: list[Unit]
    group: str = ""


def emu_name(s: str) -> str:
    s = re.sub(r"\s+", " ", s.encode("ascii", "replace").decode()).strip()
    return s[:EMU_NAME]


def _pack(disc: Disc, units: list[Unit], cap: int) -> list[list[Unit]]:
    """Keep the disc's order; start a new bank when the next unit would push
    it over the size cap or E4B's preset or sample count."""
    bins: list[list[Unit]] = [[]]
    tot = [0, 0, 0]
    shared = _shared_sizes(disc, units)
    seen: set[int] = set()
    for u in units:
        np_, ns = disc.count(u)
        size = u.size
        if shared:        # Roland/Emulator X presets share samples: count each once per bank
            new = shared[id(u)] - seen
            size = sum(shared["len"][i] for i in new)
            ns = len(new)
        if bins[-1] and (tot[0] + size > cap or tot[1] + np_ > MAX_PRESETS
                         or tot[2] + ns > MAX_SAMPLES):
            bins.append([])
            tot = [0, 0, 0]
            seen = set()
            if shared:
                size, ns = u.size, u.n_samples
        bins[-1].append(u)
        if shared:
            seen |= shared[id(u)]
        tot = [tot[0] + size, tot[1] + np_, tot[2] + ns]
    return bins


def _shared_sizes(disc: Disc, units: list[Unit]) -> dict:
    """For Roland patches and Emulator X presets: each unit's sample ids, and
    every sample's size."""
    if units and units[0].kind == "exb":
        from .exb import read_bank, sample_bytes
        out: dict = {}
        sizes: dict = {}
        for u in units:
            path, rel, pr = u.ref
            out[id(u)] = {(rel, i) for i in pr["sids"]}
            for i in pr["sids"]:
                sizes[(rel, i)] = sample_bytes(read_bank(path, rel), i)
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
        if disc.merge == "auto" and not disc.is_akai and not disc.is_roland and not disc.is_exb:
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
        if disc.is_akai or disc.is_roland or disc.is_exb or disc.merge is True:
            out.append(AkaiFolder(disc, base, units, group))
        else:
            out += [AkaiFolder(disc, base + (path_name(u.name),), [u], group) for u in units]
    return out
