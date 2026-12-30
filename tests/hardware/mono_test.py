"""Small banks for finding out what EOS objects to ("Mono Start Zero!!" and the
like) on banks isosamp converts.

Test 1 (2026-12-30, E6400): the same preset with and without room around its
loop, and a preset whose sample loops from its first frames. Only that one
was reported; the integrity tool then moved its loop to frame 6, and moved the
loop points of its UNLOOPED samples from the first and last frame to 6 frames
in and 5 from the end (emu_out.unlooped_points).

Test 2, this script: banks through the full pipeline (eos_loops, eos_edges,
write_e4b, fill_right_fields, unlooped_points), none of which should be
reported:
  MBIRA FIXED  the test 1 Mbira preset (Vol. 1 Emulator Standards)
  WAV CD       one preset from Wizoo Powered Nord (a WAV sample CD)
Copies of the banks go to out/mono_test/.

    .venv/bin/python tests/hardware/mono_test.py [output image]
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from isosamp import env  # noqa: F401
from isosamp.catalog import load_discs
from isosamp.emu_out import eos_edges, eos_loops, fill_right_fields, unlooped_points
from isosamp.extract import units_bank
from isosamp.plan import emu_plan
from models.common import Bank, LoopType
from writers.e4b_writer import write_e4b
from writers.iso_builder import build_emu_hdd, emu_hdd_append

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else \
    Path("/Volumes/Media/Sounds/Hardware/Mono Test 2/emu/HD1_ISO.hda")
KEEP = ROOT / "out" / "mono_test"


def names(p):
    return list(dict.fromkeys(z.sample_name for v in p.voices for z in v.zones))


def one_preset(disc_name: str, bank_name: str, pick) -> Bank:
    d = [d for d in load_discs(ROOT / "discs.toml", Path("/Volumes/Media/Sounds/ISO"), None)
         if d.name == disc_name][0]
    src = units_bank(d, [u for b in emu_plan(d, 96) for u in b.units], bank_name, [],
                     target="emu")
    by = {s.name: s for s in src.samples}
    p = pick(src.presets, by)
    p.program_number = 0
    return Bank(name=bank_name, samples=[by[n] for n in names(p)], presets=[p])


def early_loop(presets, by):
    early = [p for p in presets if any(
        by[n].loop_type != LoopType.NO_LOOP and by[n].loop_start < 6 for n in names(p))]
    return min(early, key=lambda p: len(names(p)))


def main() -> None:
    banks = [one_preset("EIII Vol. 1 Emulator Standards", "MBIRA FIXED", early_loop),
             one_preset("Wizoo Powered Nord", "WAV CD", lambda ps, by: ps[0])]
    KEEP.mkdir(parents=True, exist_ok=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    if OUT.exists():
        OUT.unlink()
    build_emu_hdd([], str(OUT), "MONOTEST", 64)
    with tempfile.TemporaryDirectory() as t:
        for b in banks:
            eos_loops(b)
            eos_edges(b)
            tmp = Path(t) / f"{b.name}.E4B"
            write_e4b(b, str(tmp))
            raw = tmp.read_bytes()
            tmp.write_bytes(unlooped_points(fill_right_fields(raw)))
            (KEEP / tmp.name).write_bytes(tmp.read_bytes())
            emu_hdd_append(str(OUT), [str(tmp)], folder="MONO TEST 2", on_duplicate="rename")
            print(f"{b.name}: preset {b.presets[0].name!r}, {len(b.samples)} sample(s)")
    print(OUT)


if __name__ == "__main__":
    main()
