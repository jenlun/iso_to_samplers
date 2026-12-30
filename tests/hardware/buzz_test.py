"""The four Buzz samples of Emulator Standards' Alien Voice (LA Synth 1), to
play on the sampler (2026-12-30: Alien Voice sounded 2 semitones high, also
when EOS loaded the original EIII bank from the CD; the samples at their
stored rates measure in tune on a computer).

Result: all in tune on the E6400; Alien Voice was following a pitch bend the
controller kept sending (cord 01, Pitch wheel -> Pitch). Not a conversion bug.

One bank, BUZZ TEST:
  0..3  Buzz C2..C5, each alone over the whole keyboard on its Alien Voice
        root (48, 60, 72, 83), filter open, no envelope tricks
  4     Alien Voice's first layer: the four zones as converted, filter open
  5     Sine A440, rooted A4 (known to play in tune)
Through the same steps as every converted bank.

    .venv/bin/python tests/hardware/buzz_test.py [output image]
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import numpy as np

from isosamp import env  # noqa: F401
from isosamp.catalog import load_discs
from isosamp.emu_out import eos_edges, eos_loops, fill_right_fields, unlooped_points
from isosamp.extract import units_bank
from isosamp.plan import emu_plan
from models.common import Bank, Envelope, LoopType, Preset, SampleData, VoiceLayer, ZoneMapping
from writers.e4b_writer import write_e4b
from writers.iso_builder import build_emu_hdd, emu_hdd_append

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else \
    Path("/Users/jelu/Hardware/Buzz Test/emu/HD1_ISO.hda")


def voice(zones):
    v = VoiceLayer(zones=zones)
    v.amp_env = Envelope(0.002, 0.1, 1.0, 0.3)
    return v


def main() -> None:
    d = [d for d in load_discs(ROOT / "discs.toml", Path("/Volumes/Media/Sounds/ISO"), None)
         if d.name == "EIII Vol. 1 Emulator Standards"][0]
    b = [b for b in emu_plan(d, 96) if b.name == "Synths+FX"][0]
    src = units_bank(d, b.units, b.name, [], target="emu")
    alien = [p for p in src.presets if p.name == "Alien Voice"][0]
    zones = alien.voices[0].zones
    by = {s.name: s for s in src.samples}
    bank = Bank(name="BUZZ TEST")
    bank.samples = [by[z.sample_name] for z in zones]
    for z in zones:
        bank.presets.append(Preset(name=z.sample_name, voices=[voice(
            [ZoneMapping(sample_name=z.sample_name, root_key=z.root_key)])]))
    bank.presets.append(Preset(name="Alien Voice L1", voices=[voice(
        [ZoneMapping(sample_name=z.sample_name, lo_key=z.lo_key, hi_key=z.hi_key,
                     root_key=z.root_key) for z in zones])]))
    t = np.arange(44100 * 3) / 44100
    sine = np.round(0.7 * 32767 * np.sin(2 * np.pi * 440 * t)).astype("<i2").tobytes()
    bank.samples.append(SampleData(name="Sine A440", data=sine, sample_rate=44100, channels=1,
                                   bit_depth=16, loop_type=LoopType.FORWARD, loop_start=4410,
                                   loop_end=4410 + 10022 - 1, root_note=69))
    bank.presets.append(Preset(name="Sine A440", voices=[voice(
        [ZoneMapping(sample_name="Sine A440", root_key=69)])]))
    for i, p in enumerate(bank.presets):
        p.program_number = i
    eos_loops(bank)
    eos_edges(bank)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    if OUT.exists():
        OUT.unlink()
    build_emu_hdd([], str(OUT), "BUZZTEST", 64)
    with tempfile.TemporaryDirectory() as tmpd:
        e4b = Path(tmpd) / "BUZZ TEST.E4B"
        write_e4b(bank, str(e4b))
        raw = e4b.read_bytes()
        e4b.write_bytes(unlooped_points(fill_right_fields(raw)))
        keep = ROOT / "out" / "buzz_test"
        keep.mkdir(parents=True, exist_ok=True)
        (keep / e4b.name).write_bytes(e4b.read_bytes())
        emu_hdd_append(str(OUT), [str(e4b)], folder="BUZZ TEST", on_duplicate="rename")
    for i, p in enumerate(bank.presets):
        z = p.voices[0].zones
        print(f"{i:03d} {p.name:16} " + ", ".join(f"{x.sample_name} root {x.root_key} keys {x.lo_key}-{x.hi_key}" for x in z))
    print(OUT)


if __name__ == "__main__":
    main()
