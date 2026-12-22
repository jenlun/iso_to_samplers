# Single-cycle waveforms (AKWF)

The AKWF Waveforms source is the Adventure Kid Waveforms (`AKWF_ORG/` beside the ISO library): 4,358 single-cycle WAVs in 65 category folders. Each WAV is one 600-frame cycle at 44.1 kHz (73.5 Hz, D2 + 2 cents), and 197 of them are stereo. The whole folder is one disc in `discs.toml`, and each category folder is a category of it. The code is `isosamp/akwf.py`; the catalogue is `isosamp/wavesheet.py`.

Each waveform becomes one preset (E-mu) or program (Akai), meant as a starting point for a new sound.

## Categories

The folder names become categories: `AKWF_bw_saw` becomes "Saw", `AKWF_eorgan` becomes "Organ", and the numbered folders `AKWF_0001`–`AKWF_0020` (AKWF's unsorted waves) become "Mixed 01"–"Mixed 20".
- **Order:** the basic waves (sine, triangle, saw, square, and their variants) first, then the rest alphabetically, then the mixed ones.
- **E-mu:** each category is a bank in the folder `AKWF`. An E-mu bank holds at most 999 samples, which is 124 waveforms at eight samples each, so Organ, Osc Chip, Stereo and the 111-wave Mixed 20 take two banks.
- **Akai:** each category is a folder in `Adventure Kid Waveforms/`.

## Across the keyboard

A single cycle played across the whole keyboard aliases at the top: its upper harmonics pass Nyquist and fold back down. It also asks the sampler to pitch the sample up by five octaves or more.

So each waveform is turned into eight band-limited copies, one per zone:

| Keys | Copy | Root |
|---|---|---|
| 0–38 | every harmonic, as drawn | D2 |
| 39–50 | harmonics up to 150 | D2 |
| 51–62 | up to 75, 2 cycles in the loop | D3 |
| 63–74 | up to 37, 4 cycles | D4 |
| 75–86 | up to 18, 8 cycles | D5 |
| 87–98 | up to 9, 16 cycles | D6 |
| 99–110 | up to 4, 32 cycles | D7 |
| 111–127 | the fundamental alone, 64 cycles | D8 |

How the copies are made:
- **Exact, by FFT:** harmonic *h* of the cycle goes to bin *h·c* of a 600-frame loop holding *c* cycles. A harmonic that would pass 22,050 Hz at the zone's top key is left out, and the DC offset is removed.
- **Same size:** every copy is a 600-frame loop. No zone is played more than an octave above its root, except the last, which is only a sine.
- **Padded:** each copy has 4 frames of its own end before the loop and 16 of its start after it, so the sample is 620 frames with the loop at 4–603. Without them, the E6400's interpolator reads past the end of the sample at every wrap, which is a burst of noise on every cycle: audible as distortion on most presets in the first build. EOS's own imports pad the same way. An E-mu-made AKWF bank on one of the E-mu CDs (`EIV/AKWF.dmg`) has 4 frames before the loop and 9 after.
- **One level:** the copies are scaled together, to a peak of 0.89, so the zones match in level.

## Loops on the E6400

Single cycles exposed two faults in how mpc2emu writes E4B samples. Both are fixed in isosamp for every converted bank (`isosamp/emu_out.py`), and found with the sine tests in `tests/hardware/AKWF_TEST.md`:
- **The loop end.** mpc2emu stores the frame before the loop's last frame. The E6400 plays to the stored frame, so every loop was one frame short: a buzz on every cycle, worse the more cycles a loop holds. `eos_loops` now stores the last frame itself.
- **"Mono End Zero!!"** EOS expects a mono sample's right-channel start, end and loop fields to repeat the left's, as an E-mu-made bank has them. mpc2emu leaves them zero. `fill_right_fields` fills them.

## Starting patches

Each category gets one of six patches (`PROFILE_OF`, `PROFILES`). All six have the same basic shape:
- a 4-pole low-pass filter, with its own envelope;
- an amp envelope;
- vibrato from LFO 1 (triangle, 5.2 Hz), on the mod wheel.

| Patch | Categories | Amp A/D/S/R | Filter | Filter env A/D/S/R, depth | Vel → filter | Key → filter |
|---|---|---|---|---|---|---|
| Synth | everything not below | 5 ms / 0.8 s / 80% / 0.3 s | 1500 Hz, res 15% | 5 ms / 0.7 s / 35% / 0.35 s, +3.5 oct | +1 oct | 0.5 |
| Plucked | guitars, pianos, clavinet, pluck algo | 2 ms / 1.8 s / 0% / 0.5 s | 900 Hz, 10% | 1 ms / 0.5 s / 15% / 0.4 s, +4 oct | +1.5 oct | 0.6 |
| Bass | DBass, electric bass | 2 ms / 0.6 s / 70% / 0.12 s | 300 Hz, 25% | 2 ms / 0.35 s / 20% / 0.15 s, +4 oct | +1.25 oct | 0.3 |
| Pad | strings, voices, granular, overtone, stereo | 350 ms / 1.5 s / 85% / 1.2 s | 1200 Hz, 10% | 0.6 s / 1.5 s / 60% / 1.2 s, +2 oct | +0.5 oct | 0.5 |
| Organ | organ, sine harmonics | 2 ms / 0.1 s / 100% / 60 ms | 8000 Hz, 0% | none | none | 0 |
| Wind | flute, oboe, clarinet, alto sax, theremin | 40 ms / 0.4 s / 90% / 0.2 s | 1800 Hz, 10% | 40 ms / 0.5 s / 60% / 0.25 s, +1.5 oct | +1.5 oct | 0.5 |

Vibrato:
- **Depth:** 25 cents at full mod wheel. EOS cords move pitch in steps of about 12.5 cents, so a smaller depth reads back as none.
- **Wind:** 50 cents, half of it on without the wheel, after a 0.35 s delay.

**The S6000** gets both envelopes, the filter and its envelope depth. It doesn't get the vibrato, velocity → filter or key tracking, because isosamp's AKP programs don't carry them yet.

## The catalogue

`out/AKWF Waveforms.pdf` has these pages:
1. **Cover:** a tile per category, drawn with its first waveform and coloured by its patch.
2. **Guide:** where the set is on the disks, the keyboard zones and the patch table.
3. **Categories:** a card per waveform, showing one cycle (left and right for stereo), its E-mu `bank·preset` and its name.

## Size

The audio is 37 MB. On the Akai side, 34,864 WAVs of 1.2 KB each take a whole FAT16 cluster apiece, so the image is 1.27 GB. That's still one disk.
