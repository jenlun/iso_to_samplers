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

## Result 1 (2026-12-22)

- **Sine 000 Raw:** pretty good, with some fuzz from about C5 up.
- **The rest:** increasingly worse.

So the band-limited copies make things worse, and the cause isn't the filter alone.

## Test 2: loop seam or interpolation?

Built with `.venv/bin/python tests/hardware/akwf_ab2.py`. It writes `/Volumes/Media/Sounds/Hardware/AKWF Test 2/emu/HD1_ISO.hda`, with one bank, `AKWF SEAM TEST`. Every preset is a sine on one zone over the keyboard, with the filter open:

| # | Preset | Sample |
|---|---|---|
| 000 | Loop600 | one 600-frame cycle, looped (Raw above) |
| 001 | Loop8x | 8 cycles of 600 frames, looped: the seam comes 8× less often |
| 002 | Long600 | 10 s of 600-frame cycles, no loop: no seam at all |
| 003 | Long75 | 10 s of 75-frame cycles, no loop: no seam, few samples per cycle |
| 004 | Loop75 | one 75-frame cycle, looped |
| 005 | Loop2400 | one 2400-frame cycle, looped: more samples per cycle |

How to read the result, comparing the presets on the same notes, C5 and up:
- **001 and 002 are cleaner than 000:** the loop seam is the cause.
- **002 is as fuzzy as 000:** the seam isn't the cause; the fuzz comes from how the E6400 pitches samples up.
- **003 is worse than 002:** few samples per cycle hurt, which is why the copies are worse.
- **005 is cleaner than 000:** more samples per cycle help.
