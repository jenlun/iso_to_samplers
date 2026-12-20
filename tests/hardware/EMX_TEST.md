# Emulator X test images: what to check on the hardware

Built with:

```
isosamp --config tests/hardware/emx_test.toml --out out/emx_test \
        --images out/emx_test/images build both
```

| Sampler | Image | Size |
|---|---|---|
| E6400 Ultra | `out/emx_test/images/Emulator X CDs/emu/HD1_ISO.hda` | 384 MB, folders `Proteus 1`, `Vintage Keys`, `Virtuoso` |
| S6000 | `out/emx_test/images/Emulator X CDs/akai/HD1_ISO.hda` | 648 MB, one folder per product, one per category inside |

On the ZuluSCSI card, rename each image to `HD<ID>_512.hda`. `out/emx_test/Emulator X CDs.pdf` lists every preset and program.

The three products are built differently:
- **Proteus 1** is the E-mu ROM in one bank, with one sample file per sample.
- **Vintage Keys** is read from its zip. The unpacked copy in `EmulatorX/` has only 163 of its 727 samples.
- **Virtuoso** keeps all its samples in one pool file, has velocity layers and stereo samples, and its presets are grouped by their own categories.

## What is converted

- Key and velocity ranges, root key and tuning.
- Fixed pitch: drums and drones play at their own pitch on every key.
- Volume, pan and loops.
- The amp envelope, using Emulator X's own time table.
- Low-, high- and band-pass filters, at the cutoff and resonance a preset starts at. Many presets park the cutoff at the bottom and open it with controller A, which the preset gives a starting value.
- The filter envelope with its depth, cutoff key tracking, and velocity to volume and to cutoff.
- LFO 1 and 2 to pitch and cutoff.

The Emulator X runs the E4's engine. The depths therefore go through the same E4 laws mpc2emu uses for E4B banks, so the E6400 should sound closest to the original.

## Checks

1. **Multisamples and decay.** Use `Proteus 1 › Stereo Piano` and `Hall Strings`.
   - Play up and down the keyboard: no wrong pitches or gaps between splits.
   - The piano should decay naturally.
2. **Filter and velocity.** Use `Vintage Keys › APO › apo:PlusDXep` and `EPO › epo:Mod fm`.
   - Play soft and hard: the level should follow velocity.
   - Is the tone too dull, too bright, or about right?
   - On the S6000, velocity to volume is not carried yet.
3. **Velocity layers and stereo.** Use `Virtuoso › Orchestra › Symphony` and `Violins`.
   - Soft and hard playing should switch samples.
   - Stereo samples should be wide.
4. **Fixed-pitch sounds.** Use `Vintage Keys › DRM` and `SFX`.
   - Each key should play its sound at the sound's own pitch.
   - On the S6000, keys below A0 are dropped, as for every source.
5. **Envelopes.** Hold and release strings and pads. Is the release too short, too long, or about right?
6. **Level.** The E-mu factory banks set every voice to +10 dB, the Emulator X maximum, and this is carried as is. Is anything too loud or clipping next to the E-mu CDs?

## Not carried yet

- Crossfades between key and velocity zones.
- The sample start offset.
- The pitch (aux) envelope.
- LFO to volume and pan.
- Effects.
- E-mu-only filters: phasers, formants and morph filters.

## Report back

- Which checks fail, on which sampler, and how: wrong pitch, wrong sample, a missing layer, or a missing stereo side.
- For checks 2, 5 and 6, whether things sound too dull or too bright, too short or too long, and too loud or too quiet.
