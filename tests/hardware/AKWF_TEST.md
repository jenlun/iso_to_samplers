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

## Result 2 (2026-12-22)

| Preset | Heard |
|---|---|
| Loop8x | slightly better than Loop600 |
| Long600 | broken: glitches, and the pitch goes wrong after a while |
| Long75 | good |
| Loop75 | sounds more like a saw |
| Loop2400 | wrong pitch across the keyboard |

What this means:
- **Interpolation isn't the cause.** Long75 is clean with only 75 samples per cycle.
- **The loop is the cause.** The same 75-frame sine turns saw-like once it's looped: the loop the E6400 plays is not the loop stored. The error is fixed per loop, so it gets worse as a loop holds more cycles per frame, which is what the band-limited copies did.
- **Long600 and Loop2400 hit the E4 pitch ceiling.** Their roots are D2 and D0, and above ×16 (+46 semitones from the root) the playback ratio wraps (mpc2emu §E4BBANDS).
- **"Mono End Zero!!" in EDIT, on every image so far.** A bank not made with mpc2emu (`EIV/AKWF.dmg`) fills a mono sample's right-channel start/end/loop fields with the left's. mpc2emu leaves them zero. The integrity tool fixes it, with no audible change.

## Test 3: where does the loop end?

Built with `.venv/bin/python tests/hardware/akwf_ab3.py`. It writes `/Volumes/Media/Sounds/Hardware/AKWF Test 3/emu/HD1_ISO.hda`, with one bank, `AKWF LOOP TEST`. The right-channel fields are filled as in `EIV/AKWF.dmg`.

Every preset is the 75-frame sine loop (root D5, filter open). The stored loop end is moved −2 to +2 frames from what mpc2emu writes:

| # | Preset | Stored loop end |
|---|---|---|
| 000 | Loop end −2 | 2 frames earlier |
| 001 | Loop end −1 | 1 frame earlier |
| 002 | Loop end +0 | as mpc2emu writes it (Loop75 in test 2) |
| 003 | Loop end +1 | 1 frame later |
| 004 | Loop end +2 | 2 frames later |

The preset that sounds like a pure sine has the right loop end. Also check whether EDIT still reports "Mono End Zero!!".

## Result 3 (2026-12-22): the loop end

**Loop end +1 sounds like a pure sine.** On the E6400 the stored loop end is the loop's last frame itself, not the frame before it, as mpc2emu writes it. So every loop mpc2emu writes plays one frame short. That's inaudible on a long loop and a buzz on a single cycle.

Fixed in isosamp, for every converted bank: `emu_out.eos_loops` moves each looped sample's loop end one frame later before `write_e4b`. `emu_out.fill_right_fields` fills the mono right-channel fields afterwards. E-mu banks that are copied or merged are not touched.
