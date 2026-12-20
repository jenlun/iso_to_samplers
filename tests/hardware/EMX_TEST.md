# Emulator X test images: what to check on the hardware

Built with:

```
isosamp --config tests/hardware/emx_test.toml --out out/emx_test \
        --images out/emx_test/images build both
```

| Sampler | Image | Size |
|---|---|---|
| E6400 Ultra | `out/emx_test/images/Emulator X CDs/emu/HD1_ISO.hda` | 512 MB, 98 banks |
| S6000 | `out/emx_test/images/Emulator X CDs/akai/HD1_ISO.hda` | 1.2 GB, 2,521 programs |

On the ZuluSCSI card, rename each image to `HD<ID>_512.hda`. `out/emx_test/Emulator X CDs.pdf` lists every preset and program.

All five products are read straight from their archives in `EmulatorX/ZIPs`:
- **Proteus 1;**
- **Proteus 2000:** E-mu's conversion of the hardware ROM, the reference for how close this gets;
- **Vintage Keys;**
- **Virtuoso:** velocity layers and stereo;
- **Xtreme Lead-1:** synth leads using the Emulator X-only filters.

## What changed since the first test

**The E6400 now gets native EOS voices.** The Emulator X stores the EOS parameters nearly one for one, so each voice is written back as an EOS voice:
- all three 6-stage envelopes;
- the filter type, including swept EQ, phasers, vocal and morph filters;
- the cords, with mod wheel, controllers and velocity;
- key and velocity fades, glide, chorus and bend range.

`docs/EMULATORX.md` has the field-by-field map and how it was worked out. If a sound differs from the Emulator X, it is now a bug, not an approximation.

The S6000 keeps the model conversion (ADSR, one filter). It now reads controller start values with the right numbering, which opens the filter correctly on more presets.

## Checks on the E6400

1. **The reference.** Play `Proteus 2000` presets you know from a Proteus 2000 or the Emulator X, for example in `kb1` and `orc`. Do they sound like the original?
2. **Controller start values.** Use `kb1:DynamicGrand`. It sets controller A to 75, which should leave its filter part open. Turn the knob assigned to MIDI controller A:
   - the brightness should change;
   - if the preset starts dull or closed, the A–D start values did not load.
3. **Envelopes.** Hold and release pads and strings. The attack and release times should match the original.
4. **Mod wheel and bend.** Vibrato on the mod wheel, and a bend range of 2 or 12 semitones as each preset sets it.
5. **Emulator X-only filters.** Use `Xtreme Lead-1` leads. They use 12th-order filters, which the E6400 doesn't have, so each gets the closest EOS filter. Report any that are far off.
6. **LFO delay.** Find a preset whose vibrato fades in. Is the delay about right? Its scale is estimated.
7. **Level.** Is anything clipping or much louder than the E-mu CDs?

## Checks on the S6000

8. The same presets: right samples, pitches and velocity layers, and a filter that is open where it should be.

## Report back

Which checks fail, on which sampler, and how, and for 3, 5 and 6, which direction it is off.
