# Roland test images: what to check on the hardware

Built with:

```
isosamp --config tests/hardware/roland_test.toml --out out/roland_test \
        --images out/roland_test/images build both
```

| Sampler | Image | Size |
|---|---|---|
| E6400 Ultra | `out/roland_test/images/emu/HD1_ISO.hda` | 256 MB, folders `RT Drums`, `RT Keyboards`, `RT Strings` |
| S6000 | `out/roland_test/images/akai/HD1_ISO.hda` | 162 MB, one folder per disc, one per category inside |

On the ZuluSCSI card, rename each image to `HD<ID>_512.hda`. `out/roland_test/Sample CDs.pdf` lists every preset and program.

## Round 3

Round 2 still had gaps and pitch changes inside samples, for example in `FLT:MtrnFltB` in Keyboard Instruments. Twelve discs reserve clusters 2–115 for the system, and on those the audio started 114 clusters (about 1 MB) later than it was read. Every disc is now read the same way. The loop points join cleanly at that offset on all 34 discs, which they did not before.

## Round 2: what changed since the first test

1. **Samples read from the right place.** Round 1 heard several notes one after another inside one sound. The cause was that the audio was taken as the samples laid end to end on the disc. On Solo Strings, 716 of its 890 samples are not stored in that order. Each sample is now read through the disc's sample directory and cluster chain (FAT). The start point is trimmed, and ping-pong loops are carried.
2. **Patch and partial settings are now converted:**
   - amp envelope;
   - low-pass and band-pass filters, with cutoff, resonance and filter envelope;
   - LFO: vibrato, filter and amp modulation;
   - zone, partial and patch level, pan and tuning;
   - the patch's octave shift.

   The byte layout came from the S-760 manual's parameter list and statistics over all 57,812 partials. Roland never published the scales, so the conversion to seconds and Hz is estimated:
   - envelope times run from 12 ms at value 4 to 2.7 s at 64 and 20 s at 127;
   - cutoff runs from 20 Hz to 20 kHz on a log scale;
   - the default LFO rate (102) is 6.5 Hz.

   EOS's own Roland import carries none of these settings, so the two will now differ.

## Checks

Each check is the same on both samplers unless noted.

1. **One note per key, no note changes inside a sound.** Use `RT Strings › STR › STR:Vl mut vb 1a`.
   - Hold a key: one steady muted-violin note. Round 1 changed pitch mid-note.
   - The patch has octave shift +1. Each key plays the sample for the key an octave up, so G4 sounds G5, as on the S-760 itself.
2. **Wider splits.** Use `RT Keyboards › FLT` (Tron flutes) and `ORG` (Optigan). Pitch should stay continuous across the split points.
3. **Velocity layers and envelope.** Use `RT Keyboards › PNO › PNO:Mark V / a` and `BS › BS :Rhodes Bs 1a`.
   - Soft, medium and hard playing should switch samples.
   - The Rhodes bass now has the octave shift −1 its patch sets. It decays over several seconds, as its envelope says.
4. **Drum maps and filters.** Use `RT Drums › KIT › KIT:Brushes Kit` and `DRM › DRM:TR-808!`.
   - Every drum should play at its natural pitch.
   - Stereo hits (key 31 in Brushes Kit) should be panned left and right.
   - Some Brushes Kit hits have a low-pass filter that closes after the hit: is that too dull, too bright, or about right?
5. **Envelope times.** These are the main thing to judge by ear:
   - Release: let go of strings and organ notes. Is the tail too short, with a click, or too long?
   - Attack: listen for slow-attack patches in `STR`. Is the attack too slow or too fast?
6. **Loops.** Hold strings and organ notes. Listen for clicks or gaps at the loop points.
7. **Known suspect.** `RT Strings › CMB › CMB:Ens.Violin 1` uses samples whose root on the disc is C4 for every note. Is it in tune now? Round 1's wrong audio may have been the cause.

## Not carried yet

- **High-pass filters.** 6,482 partials have a static high-pass, almost all on strings, brass, winds and organs. Its scale is unknown, and on the low-pass scale it would cut at 0.5–1.6 kHz and thin a violin out. It is left off rather than guessed.
- Velocity curves: how strongly velocity drives level and cutoff. Velocity crossfades. Key follow of cutoff and envelope times.
- **On the S6000, vibrato (the LFO).** The E6400 carries it.

## Report back

- Which checks fail, on which sampler, and how: wrong pitch, wrong sample, a missing layer, or a missing stereo side.
- For checks 4 and 5, whether things sound too short or too long, and too dull or too bright. That calibrates the time and cutoff scales.
