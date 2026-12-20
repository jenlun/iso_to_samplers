"""E-mu E6400 Ultra output: E4B banks, then EMU-fs (or FAT) disk images.

Akai and EIII units are converted by mpc2emu (common model -> write_e4b).
E4B units are never converted: a bank made of one source bank is copied
byte for byte, and several are merged with VinSamLib's assembler, which
copies preset and sample chunks verbatim."""
from __future__ import annotations

import re
from pathlib import Path

from . import env  # noqa: F401
from .extract import quiet, units_bank
from .plan import EmuBank
from vinsamlib.banks import e4b as vs_e4b  # noqa: E402
from writers.e4b_writer import write_e4b  # noqa: E402

E4B_MAX_PRESETS = 1000


def file_name(s: str) -> str:
    return re.sub(r'[\\/:*?"<>|]', "-", s).strip()


def write_bank(b: EmuBank, dest: Path, log: list[str]) -> dict:
    """Write one bank to `dest`; returns a report row."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    kinds = {u.kind for u in b.units}
    if kinds == {"e4b"}:
        if len(b.units) == 1:
            dest.write_bytes(b.disc.read(b.units[0]))
            how = "copied"
            srcs = None
        else:
            sel, srcs = [], []
            for u in b.units:
                src = vs_e4b.parse_bytes(b.disc.read(u), u.key)
                sel += [(src, p) for p in src.presets]
                srcs += [u.key] * len(src.presets)
            if len(sel) > E4B_MAX_PRESETS:
                raise ValueError(f"{b.name}: {len(sel)} presets, E4B allows {E4B_MAX_PRESETS}")
            dest.write_bytes(vs_e4b.assemble(sel))
            how = "merged"
        parsed = vs_e4b.parse_bytes(dest.read_bytes(), str(dest))
        n_presets, n_samples = len(parsed.presets), len(parsed.samples)
        srcs = srcs or [b.units[0].key] * n_presets
        presets = [[p.name, s] for p, s in zip(parsed.presets, srcs)]
    else:
        bank = units_bank(b.disc, b.units, b.name, log, target="emu")
        if not bank.presets:
            raise ValueError(f"{b.name}: no presets")
        with quiet(log):
            write_e4b(bank, str(dest))
        how = "converted"
        n_presets, n_samples = len(bank.presets), len(bank.samples)
        presets = [[p.name, getattr(p, "source", "")] for p in bank.presets]
    return {"disc": b.disc.name, "group": b.group, "folder": b.folder, "bank": b.name,
            "file": dest.stem,
            "how": how, "presets": n_presets, "samples": n_samples, "presets_list": presets, "mb": round(dest.stat().st_size / 2**20, 1),
            "sources": " | ".join(u.key for u in b.units),
            "trimmed": [] if kinds == {"e4b"} else
            [getattr(p, "source", "") for p in bank.presets if getattr(p, "trimmed", False)]}
