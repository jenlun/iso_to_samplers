# AKWF A/B test: what to check on the E6400

The AKWF Waveforms presets were heard with distortion or noise on the E6400, both before and after the loops were padded (2f0ba13). This bank finds the cause by changing one thing per preset.

Built with:

```
.venv/bin/python tests/hardware/akwf_ab.py
```

That writes `/Volumes/Media/Sounds/Hardware/AKWF Test/emu/HD1_ISO.hda` (64 MB). It has one bank, `AKWF AB TEST`, in the folder `AKWF TEST`.

Two waveforms: a pure sine, where any noise or distortion is plain to hear, and the harmonically dense `AKWF_0001` ("Mix"). Each comes in eight presets (Sine 000–007, Mix 008–015):

| # | Preset | What changes |
|---|---|---|
| 1 | Raw | the 600-frame cycle as it is, one zone over the keyboard, filter open, plain organ envelope |
| 2 | Copies | the eight band-limited copies instead, still filter open |
| 3 | Copy-12 | as 2, 12 dB quieter |
| 4 | Patch | the synth patch as built: 4-pole LP 1.5 kHz, resonance 15%, filter envelope, vibrato |
| 5 | Patch-12 | as 4, 12 dB quieter |
| 6 | NoRes | as 4, no resonance |
| 7 | NoEnv | as 4, no filter envelope, velocity or key tracking |
| 8 | 2Pole | as 4, with a 2-pole low-pass |

How to read the result:
- **1 distorts:** the sample or its header is wrong, whatever the patch.
- **1 is clean, 2 distorts:** the band-limited copies are wrong.
- **2 is clean, 4 distorts:** the filter is the cause. Then 5–8 say which part of it:
  - **5 clean:** headroom: the filter overloads at full level.
  - **6 clean:** resonance.
  - **7 clean:** the envelope sweep.
  - **8 clean:** the 4-pole type.
