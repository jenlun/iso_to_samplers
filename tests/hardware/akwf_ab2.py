"""Second AKWF test for the E6400 (see AKWF_TEST.md): loop seam or interpolation?

The first test found a sine's single 600-frame loop "pretty good, some fuzz
above C5", and the band-limited copies (2 to 64 cycles in 600 frames) worse.
Two causes fit: a glitch at the loop seam (once per loop, so worse at high
notes, and bigger when a loop holds more cycles per frame), or interpolation
that degrades with fewer samples per cycle. Here every preset is a sine, one
zone over the keyboard, filter open; compare them on the same notes, C5 and up:

  1 Loop600   one 600-frame cycle, looped            (the first test's Raw)
  2 Loop8x    8 cycles of 600 frames, 4800 looped    seam 8x rarer, same cycle
  3 Long600   10 s of 600-frame cycles, no loop      no seam at all
  4 Long75    10 s of 75-frame cycles, no loop       no seam, few samples/cycle
  5 Loop75    one 75-frame cycle, looped             seam + few samples/cycle
  6 Loop2400  one 2400-frame cycle, looped           more samples per cycle

    .venv/bin/python tests/hardware/akwf_ab2.py [output image]
"""
from __future__ import annotations

import math
import sys
import tempfile
from pathlib import Path

import numpy as np

from isosamp import env  # noqa: F401
from models.common import Bank, Envelope, LoopType, Preset, SampleData, VoiceLayer, ZoneMapping
from writers.e4b_writer import write_e4b
from writers.iso_builder import build_emu_hdd, emu_hdd_append

RATE = 44100
PEAK = 0.89
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else \
    Path("/Volumes/Media/Sounds/Hardware/AKWF Test 2/emu/HD1_ISO.hda")


def sine(period: int, frames: int) -> np.ndarray:
    return PEAK * np.sin(2 * np.pi * np.arange(frames) / period)


def root_of(period: int) -> tuple[int, int]:
    """(root key, fine tune in cents) of a period in frames at 44.1 kHz."""
    midi = 69 + 12 * math.log2(RATE / period / 440)
    root = round(midi)
    return root, round((root - midi) * 100)


def main() -> None:
    bank = Bank(name="AKWF SEAM TEST")
    pre, post = 4, 16
    cases = [  # name, period, frames of the body, looped
        ("1 Loop600", 600, 600, True),
        ("2 Loop8x", 600, 4800, True),
        ("3 Long600", 600, RATE * 10, False),
        ("4 Long75", 75, RATE * 10, False),
        ("5 Loop75", 75, 75, True),
        ("6 Loop2400", 2400, 2400, True),
    ]
    for name, period, frames, looped in cases:
        body = sine(period, frames)
        if looped:   # the loop with its own frames on either side, as built
            y = np.concatenate([body[-pre:], body, body[:post]])
            ls, le = pre, pre + frames - 1
        else:
            y, ls, le = body, 0, 0
        root, tune = root_of(period)
        pcm = np.round(y * 32767).astype("<i2")
        sn = f"S{name[:14]}"
        bank.samples.append(SampleData(
            name=sn, data=pcm.tobytes(), sample_rate=RATE, channels=1, bit_depth=16,
            loop_type=LoopType.FORWARD if looped else LoopType.NO_LOOP,
            loop_start=ls, loop_end=le, root_note=root))
        v = VoiceLayer(zones=[ZoneMapping(sample_name=sn, root_key=root, fine_tune=tune)])
        v.amp_env = Envelope(0.002, 0.1, 1.0, 0.1)
        bank.presets.append(Preset(name=f"Sine {name}"[:16], voices=[v]))
    for i, p in enumerate(bank.presets):
        p.program_number = i
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as d:
        e4b = Path(d) / "AKWF SEAM TEST.E4B"
        write_e4b(bank, str(e4b))
        if OUT.exists():
            OUT.unlink()
        build_emu_hdd([], str(OUT), "AKWFTEST2", 64)
        emu_hdd_append(str(OUT), [str(e4b)], folder="AKWF TEST 2", on_duplicate="rename")
    for i, p in enumerate(bank.presets):
        print(f"{i:03d}  {p.name}")
    print(OUT)


if __name__ == "__main__":
    main()
