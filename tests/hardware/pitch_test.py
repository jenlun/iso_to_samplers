"""Are unlooped samples off pitch, and is it the loop points? (2026-12-30:
looped sounds were right and unlooped ones about 2 semitones off.)

Every bank has one preset, a 440 Hz sine with root A4 over the whole keyboard,
so A4 should read 440 Hz on a tuner, in four variants of the sample header:

  PITCH LOOPED   the sine looped (the reference that sounds right)
  PITCH OLD      unlooped, loop points at the first and last frame, as
                 mpc2emu writes them (EOS reports "Mono Start Zero!!")
  PITCH NEW      unlooped, loop points as unlooped_points sets them now
                 (6 frames in, 5 from the end; right fields too)
  PITCH EOS      unlooped, left loop points moved as the integrity tool moved
                 them, right fields as they were (an exact copy of EOS's fix)

    .venv/bin/python tests/hardware/pitch_test.py [output image]
    .venv/bin/python tests/hardware/pitch_test.py --rates [output image]

Result 1 (2026-12-30, E6400): all four in tune. So the loop points are not it.
Result 2: all in tune too. The "2 semitones high" presets were following a
pitch bend the controller (an E4K) kept sending, through cord 01 (Pitch wheel
-> Pitch) of the default cord set mpc2emu writes on filter-envelope voices.

--rates, test 2: real banks have samples at other rates (27778 for EII,
31250, 22050...), which mpc2emu pitches with header field 58; at 44.1 kHz it is
0, so test 1 never used it. EOS's own banks set option bit 0x10 on unlooped
samples (0x38); mpc2emu writes 0x20. One bank per rate, three presets each,
all a 440 Hz sine rooted on A4:
  0 Looped           options 0x39, as mpc2emu writes a loop
  1 Unlooped         options 0x20, as mpc2emu writes it
  2 Unlooped bit 10  options 0x30
"""
from __future__ import annotations

import re
import struct
import sys
import tempfile
from pathlib import Path

import numpy as np

from isosamp import env  # noqa: F401
from isosamp.emu_out import eos_edges, eos_loops, fill_right_fields, unlooped_points
from models.common import Bank, Envelope, LoopType, Preset, SampleData, VoiceLayer, ZoneMapping
from writers.e4b_writer import write_e4b
from writers.iso_builder import build_emu_hdd, emu_hdd_append

RATE, HZ, SECONDS = 44100, 440.0, 3
RATES = "--rates" in sys.argv
ARGS = [a for a in sys.argv[1:] if a != "--rates"]
OUT = Path(ARGS[0]) if ARGS else \
    Path(f"/Users/jelu/Hardware/Pitch Test{' 2' if RATES else ''}/emu/HD1_ISO.hda")
KEEP = Path(__file__).resolve().parents[2] / "out" / "pitch_test"


def bank(name: str, looped: bool, rate: int = RATE) -> Bank:
    n = rate * SECONDS
    period = rate / HZ                       # loop 100 periods
    y = 0.7 * np.sin(2 * np.pi * HZ * np.arange(n) / rate)
    y[:64] *= np.linspace(0, 1, 64)
    if not looped:
        y[-2000:] *= np.linspace(1, 0, 2000)
    pcm = np.round(y * 32767).astype("<i2").tobytes()
    ls = rate // 10
    le = ls + round(100 * period) - 1
    s = SampleData(name="Sine A440", data=pcm, sample_rate=rate, channels=1, bit_depth=16,
                   loop_type=LoopType.FORWARD if looped else LoopType.NO_LOOP,
                   loop_start=ls if looped else 0, loop_end=le if looped else 0, root_note=69)
    v = VoiceLayer(zones=[ZoneMapping(sample_name=s.name, root_key=69)])
    v.amp_env = Envelope(0.002, 0.1, 1.0, 0.2)
    p = Preset(name=name.title(), voices=[v])
    p.program_number = 0
    return Bank(name=name, samples=[s], presets=[p])


def eos_copy(data: bytes) -> bytes:
    """Left loop points as the integrity tool set them; right fields left zero
    as mpc2emu wrote them (EOS did not touch them)."""
    b = bytearray(data)
    for m in re.finditer(b"E3S1", b):
        i = m.start() + 8
        if i + 94 > len(b) or struct.unpack_from("<I", b, i + 22)[0] != 92:
            continue
        start, end = struct.unpack_from("<I", b, i + 22)[0], struct.unpack_from("<I", b, i + 30)[0]
        struct.pack_into("<I", b, i + 38, start + 12)
        struct.pack_into("<I", b, i + 46, end - 10)
    return bytes(b)


def options(data: bytes, value: int) -> bytes:
    b = bytearray(data)
    for m in re.finditer(b"E3S1", b):
        i = m.start() + 8
        if i + 94 <= len(b) and struct.unpack_from("<I", b, i + 22)[0] == 92:
            struct.pack_into("<H", b, i + 60, value)
    return bytes(b)


def rates() -> None:
    from isosamp.emu_out import EDGE  # noqa: F401
    KEEP.mkdir(parents=True, exist_ok=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    if OUT.exists():
        OUT.unlink()
    build_emu_hdd([], str(OUT), "PITCHTST2", 64)
    with tempfile.TemporaryDirectory() as t:
        for rate in (22050, 27778, 31250, 32000, 48000):
            parts = [bank("Looped", True, rate), bank("Unlooped", False, rate),
                     bank("Unlooped bit 10", False, rate)]
            b = Bank(name=f"RATE {rate}")
            for k, (pb, tag) in enumerate(zip(parts, ("L", "U", "B"))):
                s = pb.samples[0]
                s.name = f"Sine {tag} {rate}"
                pb.presets[0].voices[0].zones[0].sample_name = s.name
                pb.presets[0].name = ("Looped", "Unlooped", "Unlooped bit 10")[k]
                pb.presets[0].program_number = k
                b.samples.append(s)
                b.presets.append(pb.presets[0])
            eos_loops(b)
            eos_edges(b)
            tmp = Path(t) / f"{b.name}.E4B"
            write_e4b(b, str(tmp))
            raw = bytearray(unlooped_points(fill_right_fields(tmp.read_bytes())))
            third = [m.start() for m in re.finditer(b"E3S1", raw)
                     if struct.unpack_from("<I", raw, m.start() + 30)[0] == 92][2] + 8
            struct.pack_into("<H", raw, third + 60, 0x30)
            tmp.write_bytes(bytes(raw))
            (KEEP / tmp.name).write_bytes(tmp.read_bytes())
            emu_hdd_append(str(OUT), [str(tmp)], folder="PITCH TEST 2", on_duplicate="rename")
    print(OUT)


def main() -> None:
    if RATES:
        return rates()
    variants = [("PITCH LOOPED", True, lambda r: unlooped_points(fill_right_fields(r))),
                ("PITCH OLD", False, fill_right_fields),
                ("PITCH NEW", False, lambda r: unlooped_points(fill_right_fields(r))),
                ("PITCH EOS", False, eos_copy)]
    KEEP.mkdir(parents=True, exist_ok=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    if OUT.exists():
        OUT.unlink()
    build_emu_hdd([], str(OUT), "PITCHTEST", 64)
    with tempfile.TemporaryDirectory() as t:
        for name, looped, post in variants:
            b = bank(name, looped)
            eos_loops(b)
            eos_edges(b)
            tmp = Path(t) / f"{name}.E4B"
            write_e4b(b, str(tmp))
            tmp.write_bytes(post(tmp.read_bytes()))
            (KEEP / tmp.name).write_bytes(tmp.read_bytes())
            emu_hdd_append(str(OUT), [str(tmp)], folder="PITCH TEST", on_duplicate="rename")
    print(OUT)


if __name__ == "__main__":
    main()
