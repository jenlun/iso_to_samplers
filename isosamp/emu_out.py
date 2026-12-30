"""E-mu E6400 Ultra output: E4B banks, then EMU-fs (or FAT) disk images.

Akai and EIII units are converted by mpc2emu (common model -> write_e4b).
E4B units are never converted: a bank made of one source bank is copied
byte for byte, and several are merged with VinSamLib's assembler, which
copies preset and sample chunks verbatim."""
from __future__ import annotations

import copy
import re
import struct
from pathlib import Path

from . import env  # noqa: F401
from .extract import quiet, units_bank
from .plan import EmuBank
from vinsamlib.banks import e4b as vs_e4b  # noqa: E402
from models.common import LoopType  # noqa: E402
from writers.e4b_writer import write_e4b  # noqa: E402

E4B_MAX_PRESETS = 1000


def eos_loops(bank) -> None:
    """Make mpc2emu's loops play as the E6400 plays them.

    mpc2emu stores a loop's end as the frame BEFORE its last frame (from
    ConvertWithMoss's reading of third-party banks). On the E6400 Ultra the
    stored value is the last frame itself: a 75-frame sine loop is clean only
    with the stored end one frame later than mpc2emu writes (AKWF test 3,
    2026-12-22). One frame short is inaudible on a long loop and a buzz on a
    single cycle. So each looped sample goes to the writer with its loop end one
    frame later; a copy, so cached source samples are not changed."""
    out = []
    for s in bank.samples:
        n = len(s.data) // (2 * max(1, s.channels))
        if s.loop_type != LoopType.NO_LOOP and s.loop_start < s.loop_end < n:
            s = copy.copy(s)
            s.loop_end += 1
        out.append(s)
    bank.samples = out


EDGE = 2   # frames EOS wants silent at each end of a sample


def eos_edges(bank) -> None:
    """Silent first and last frames, as EOS wants them.

    EOS checks that the first two and last two frames of every channel are
    zero and reports "Mono Start Zero!!" (or End, Left, Right) otherwise
    (mpc2emu docs/EIII_FORMAT.md; EOS 4.71 writes these guards itself on
    import). Sample-CD rips start and end on non-zero audio. Where an end
    is not already silent, EDGE zero frames are added there rather than
    overwriting the audio, and the loop moves with the start. A copy, so
    cached source samples are not changed."""
    out = []
    for s in bank.samples:
        fb = 2 * max(1, s.channels)
        z = bytes(EDGE * fb)
        head = s.data[:EDGE * fb] != z
        tail = s.data[-EDGE * fb:] != z
        if s.bit_depth == 16 and len(s.data) >= EDGE * fb and (head or tail):
            s = copy.copy(s)
            s.data = (z if head else b"") + s.data + (z if tail else b"")
            if head and s.loop_type != LoopType.NO_LOOP:
                s.loop_start += EDGE
                s.loop_end += EDGE
        out.append(s)
    bank.samples = out


def fill_right_fields(data: bytes) -> bytes:
    """A mono sample's right-channel start/end/loop fields, equal to the left's,
    as a bank not made with mpc2emu (EIV/AKWF.dmg) has them. mpc2emu leaves them zero, which EOS reports as "Mono
    End Zero!!" (its integrity tool then fills them)."""
    b = bytearray(data)
    for m in re.finditer(b"E3S1", b):
        i = m.start() + 8
        if i + 94 > len(b) or struct.unpack_from("<I", b, i + 22)[0] != 92:
            continue                          # a table-of-contents entry, not a sample
        opts = struct.unpack_from("<H", b, i + 60)[0]
        if opts & 0x40 or not opts & 0x20:
            continue                          # stereo, or right channel only
        for left in (22, 30, 38, 46):
            b[i + left + 4:i + left + 8] = b[i + left:i + left + 4]
    return bytes(b)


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
        eos_loops(bank)
        eos_edges(bank)
        with quiet(log):
            write_e4b(bank, str(dest))
        dest.write_bytes(fill_right_fields(dest.read_bytes()))
        how = "converted"
        n_presets, n_samples = len(bank.presets), len(bank.samples)
        presets = [[p.name, getattr(p, "source", "")] for p in bank.presets]
    return {"disc": b.disc.name, "group": b.group, "folder": b.folder, "bank": b.name,
            "file": dest.stem,
            "how": how, "presets": n_presets, "samples": n_samples, "presets_list": presets, "mb": round(dest.stat().st_size / 2**20, 1),
            "sources": " | ".join(u.key for u in b.units),
            "trimmed": [] if kinds == {"e4b"} else
            [getattr(p, "source", "") for p in bank.presets if getattr(p, "trimmed", False)]}
