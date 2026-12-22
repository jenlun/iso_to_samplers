"""Third AKWF test for the E6400 (see AKWF_TEST.md): where does the loop end?

Test 2 found a 75-frame sine loop sounding like a saw while the same sine
unlooped was clean, so the loop the E6400 plays is not the loop stored. Every
preset here is that 75-frame sine loop (root D5, one zone, filter open) with
the stored loop end moved by -2..+2 frames from what mpc2emu writes. The one
that sounds like a pure sine has the right loop end.

Also: a bank not made with mpc2emu (EIV/AKWF.dmg) fills a mono sample's
right-channel position fields with the left's; mpc2emu leaves them zero, which EOS
reports as "Mono End Zero!!". Here they are filled.

    .venv/bin/python tests/hardware/akwf_ab3.py [output image]
"""
from __future__ import annotations

import math
import re
import struct
import sys
import tempfile
from pathlib import Path

import numpy as np

from isosamp import env  # noqa: F401
from models.common import Bank, Envelope, LoopType, Preset, SampleData, VoiceLayer, ZoneMapping
from writers.e4b_writer import write_e4b
from writers.iso_builder import build_emu_hdd, emu_hdd_append

RATE, PERIOD, PRE, POST, PEAK = 44100, 75, 4, 16, 0.89
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else \
    Path("/Volumes/Media/Sounds/Hardware/AKWF Test 3/emu/HD1_ISO.hda")


def fill_right_fields(data: bytes) -> bytes:
    """Copy each mono sample's left start/end/loop fields into the right ones."""
    b = bytearray(data)
    for m in re.finditer(b"E3S1", b):
        i = m.start() + 8
        if i + 94 > len(b) or struct.unpack_from("<I", b, i + 22)[0] != 92:
            continue                                   # a TOC entry, not a sample body
        if struct.unpack_from("<H", b, i + 60)[0] & 0x40:
            continue                                   # stereo: right fields are real
        for left in (22, 30, 38, 46):
            b[i + left + 4:i + left + 8] = b[i + left:i + left + 4]
    return bytes(b)


def main() -> None:
    midi = 69 + 12 * math.log2(RATE / PERIOD / 440)
    root, tune = round(midi), round((round(midi) - midi) * 100)
    cyc = PEAK * np.sin(2 * np.pi * np.arange(PERIOD) / PERIOD)
    y = np.concatenate([cyc[-PRE:], np.tile(cyc, 2)[:PERIOD + POST]])
    pcm = np.round(y * 32767).astype("<i2").tobytes()
    bank = Bank(name="AKWF LOOP TEST")
    for shift in (-2, -1, 0, 1, 2):
        sn = f"Sine75 {shift:+d}"
        bank.samples.append(SampleData(
            name=sn, data=pcm, sample_rate=RATE, channels=1, bit_depth=16,
            loop_type=LoopType.FORWARD, loop_start=PRE, loop_end=PRE + PERIOD - 1 + shift,
            root_note=root))
        v = VoiceLayer(zones=[ZoneMapping(sample_name=sn, root_key=root, fine_tune=tune)])
        v.amp_env = Envelope(0.002, 0.1, 1.0, 0.1)
        bank.presets.append(Preset(name=f"Loop end {shift:+d}", voices=[v]))
    for i, p in enumerate(bank.presets):
        p.program_number = i
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as d:
        e4b = Path(d) / "AKWF LOOP TEST.E4B"
        write_e4b(bank, str(e4b))
        e4b.write_bytes(fill_right_fields(e4b.read_bytes()))
        if OUT.exists():
            OUT.unlink()
        build_emu_hdd([], str(OUT), "AKWFTEST3", 64)
        emu_hdd_append(str(OUT), [str(e4b)], folder="AKWF TEST 3", on_duplicate="rename")
    for i, p in enumerate(bank.presets):
        print(f"{i:03d}  {p.name}")
    print(OUT)


if __name__ == "__main__":
    main()
