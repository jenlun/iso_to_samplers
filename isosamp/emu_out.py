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


LOOP_HEAD = 6   # frames EOS wants before a loop start
LOOP_TAIL = 8   # frames after a loop's last frame (EOS asks for 7 to the end)


def eos_edges(bank) -> None:
    """Silent first and last frames, and room around loops, as EOS wants them.

    EOS checks that the first two and last two frames of every channel are
    zero and reports "Mono Start Zero!!" (or End, Left, Right) otherwise
    (mpc2emu docs/EIII_FORMAT.md; EOS 4.71 writes these guards itself on
    import). Sample-CD rips start and end on non-zero audio. Where an end
    is not already silent, EDGE zero frames are added there rather than
    overwriting the audio.

    A loop must also start 6 frames or more into the sample and end 7 or more
    before its end (EIII_FORMAT.md). Emulator III samples mostly loop to their
    last frame; the E6400 lets that pass, EOS 3.0 on an E4K does not. So a
    loop start too near the beginning gets more silence before it, and a loop
    end too near the end gets the loop's own continuation after it (the
    frames the sampler plays next anyway), then the silent frames.

    Runs after eos_loops: the loop's last frame is then loop_end - 1. A copy,
    so cached source samples are not changed."""
    out = []
    for s in bank.samples:
        fb = 2 * max(1, s.channels)
        n = len(s.data) // fb
        if s.bit_depth != 16 or n < EDGE:
            out.append(s)
            continue
        looped = s.loop_type != LoopType.NO_LOOP and 0 <= s.loop_start < s.loop_end <= n
        z = bytes(EDGE * fb)
        pre = EDGE if s.data[:EDGE * fb] != z else 0
        data = s.data
        if looped:
            pre = max(pre, LOOP_HEAD - s.loop_start)
            last = s.loop_end - 1
            if n - 1 - last < LOOP_TAIL:
                loop = data[s.loop_start * fb:(last + 1) * fb]
                more = (loop * (LOOP_TAIL // max(1, len(loop) // fb) + 1))[:LOOP_TAIL * fb]
                data = data[:(last + 1) * fb] + more
        post = EDGE if data[-EDGE * fb:] != z else 0
        if pre or post or data is not s.data:
            s = copy.copy(s)
            s.data = bytes(pre * fb) + data + bytes(post * fb)
            if looped:
                s.loop_start += pre
                s.loop_end += pre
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


def unlooped_points(data: bytes) -> bytes:
    """An unlooped sample's loop points 6 frames in from its start and 5 back
    from its end, as EOS's integrity tool sets them.

    mpc2emu writes them at the first and last frame. EOS reports that on
    load and its integrity tool moves them (MBIRA NO ROOM test, E6400,
    2026-12-30: loop start +12 bytes, loop end -10 bytes, nothing else
    changed but run-time fields). Runs after fill_right_fields, so a mono
    sample's right fields move with the left ones."""
    b = bytearray(data)
    for m in re.finditer(b"E3S1", b):
        i = m.start() + 8
        if i + 94 > len(b) or struct.unpack_from("<I", b, i + 22)[0] != 92:
            continue                          # a table-of-contents entry, not a sample
        if struct.unpack_from("<H", b, i + 60)[0] & 0x01:
            continue                          # looped: eos_edges gave it room
        for ch in (0, 4):
            start, end = struct.unpack_from("<I", b, i + 22 + ch)[0], \
                struct.unpack_from("<I", b, i + 30 + ch)[0]
            if end - start < 2 * 12:
                continue                      # too short to move them
            struct.pack_into("<I", b, i + 38 + ch, start + 12)
            struct.pack_into("<I", b, i + 46 + ch, end - 10)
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
        dest.write_bytes(unlooped_points(fill_right_fields(dest.read_bytes())))
        how = "converted"
        n_presets, n_samples = len(bank.presets), len(bank.samples)
        presets = [[p.name, getattr(p, "source", "")] for p in bank.presets]
    return {"disc": b.disc.name, "group": b.group, "folder": b.folder, "bank": b.name,
            "file": dest.stem,
            "how": how, "presets": n_presets, "samples": n_samples, "presets_list": presets, "mb": round(dest.stat().st_size / 2**20, 1),
            "sources": " | ".join(u.key for u in b.units),
            "trimmed": [] if kinds == {"e4b"} else
            [getattr(p, "source", "") for p in bank.presets if getattr(p, "trimmed", False)]}
