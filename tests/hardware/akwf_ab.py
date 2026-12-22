"""An A/B bank for the AKWF distortion heard on the E6400 (see AKWF_TEST.md).

Two waveforms (a sine, where any noise or distortion is plain to hear, and a dense one), eight presets each; every step changes one thing:
  1 Raw      the 600-frame cycle as it is, one zone over the keyboard, filter off
  2 Copies   the eight band-limited copies, filter off
  3 Copy-12  as 2, 12 dB quieter
  4 Patch    the synth patch as built (4-pole LP 1.5 kHz, res 15%, filter env, vibrato)
  5 Patch-12 as 4, 12 dB quieter
  6 NoRes    as 4 without resonance
  7 NoEnv    as 4 without the filter envelope, velocity or key tracking
  8 2Pole    as 4 with a 2-pole low-pass

    .venv/bin/python tests/hardware/akwf_ab.py [output image]
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import numpy as np

from isosamp import akwf, env  # noqa: F401
from models.common import Bank, Envelope, LoopType, Preset, SampleData, VoiceLayer, ZoneMapping
from writers.e4b_writer import write_e4b
from writers.iso_builder import build_emu_hdd, emu_hdd_append

ROOT = Path("/Volumes/Media/Sounds/AKWF_ORG")
WAVES = [("Sine", ROOT / "AKWF_bw_perfectwaves/AKWF_sin.wav"),
         ("Mix", ROOT / "AKWF_0001/AKWF_0001.wav")]
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else \
    Path("/Volumes/Media/Sounds/Hardware/AKWF Test/emu/HD1_ISO.hda")


def sample(bank, name, y, root):
    pcm = np.clip(np.round(akwf.padded(y) * 32767), -32768, 32767).astype("<i2")
    bank.samples.append(SampleData(name=name, data=pcm.tobytes(), sample_rate=44100,
                                   channels=pcm.shape[1], bit_depth=16, loop_type=LoopType.FORWARD,
                                   loop_start=akwf.PRE, loop_end=akwf.PRE + akwf.CYCLE - 1,
                                   root_note=root))
    return name


def plain(zones):
    v = VoiceLayer(zones=zones)
    v.amp_env = Envelope(0.002, 0.1, 1.0, 0.1)
    return v


def main() -> None:
    bank = Bank(name="AKWF AB TEST")
    for tag, path in WAVES:
        x, _ = akwf.read_cycle(path)
        lv = akwf.levels(x)
        # raw: the cycle itself, resampled to 600 frames only if it is not
        X = np.fft.rfft(x, axis=0)
        raw = np.fft.irfft(X * (akwf.CYCLE / len(x)), akwf.CYCLE, axis=0) if len(x) != akwf.CYCLE else x
        raw = raw * (akwf.PEAK / np.abs(raw).max())
        r = sample(bank, f"{tag} raw", raw, akwf.BASE_KEY)
        names = [sample(bank, f"{tag} c{k}", y, z[2]) for k, (y, z) in enumerate(zip(lv, akwf.zones()))]

        def copies(db=0.0):
            return [ZoneMapping(sample_name=n, lo_key=lo, hi_key=hi, root_key=root,
                                fine_tune=akwf.TUNE, volume=db)
                    for n, (lo, hi, root) in zip(names, akwf.zones())]

        def patch(db=0.0, **kw):
            v = akwf.voice_for("synth", copies(db))
            for k, val in kw.items():
                setattr(v, k, val)
            return v

        variants = [
            ("1 Raw", plain([ZoneMapping(sample_name=r, root_key=akwf.BASE_KEY, fine_tune=akwf.TUNE)])),
            ("2 Copies", plain(copies())),
            ("3 Copy-12", plain(copies(-12.0))),
            ("4 Patch", patch()),
            ("5 Patch-12", patch(-12.0)),
            ("6 NoRes", patch(filter_resonance=0.0)),
            ("7 NoEnv", patch(filter_env_cents=0.0, velocity_to_filter_cents=0.0, filter_keytrack=0.0)),
            ("8 2Pole", patch(filter_type=2)),
        ]
        for label, v in variants:
            bank.presets.append(Preset(name=f"{tag} {label}"[:16], voices=[v]))
    for i, p in enumerate(bank.presets):
        p.program_number = i
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as d:
        e4b = Path(d) / "AKWF AB TEST.E4B"
        write_e4b(bank, str(e4b))
        if OUT.exists():
            OUT.unlink()
        build_emu_hdd([], str(OUT), "AKWFTEST", 64)
        emu_hdd_append(str(OUT), [str(e4b)], folder="AKWF TEST", on_duplicate="rename")
    for i, p in enumerate(bank.presets):
        print(f"{i:03d}  {p.name}")
    print(OUT)


if __name__ == "__main__":
    main()
