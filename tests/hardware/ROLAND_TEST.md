# Roland test images: what to check on the hardware

Built with:

```
isosamp --config tests/hardware/roland_test.toml --out out/roland_test \
        --images out/roland_test/images build both
```

| Sampler | Image | Size |
|---|---|---|
| E6400 Ultra | `out/roland_test/images/emu/HD1_ISO.hda` | 256 MB, folders `RT Drums`, `RT Keyboards`, `RT Strings` |
| S6000 | `out/roland_test/images/akai/HD1_ISO.hda` | 163 MB, one folder per disc, one per category inside |

On the ZuluSCSI card, rename each image to `HD<ID>_512.hda`. `out/roland_test/Sample CDs.pdf` lists every preset and program.

**Reference (E6400 only):** EOS can import Roland S-700 CDs itself. Put the original ISOs on the card as CD-ROMs, named `CD<ID>_<name>.iso`, then load the same patch through EOS's own import and compare. EOS's import does not carry envelopes or filters either, so it should sound like ours.

## Checks

Each check is the same on both samplers unless noted.

1. **Key splits, one sample per semitone.** Use `RT Strings › STR › STR:Vl mut vb 1a`.
   - Play upward from G4: each key should be its own muted-violin note, in tune, with no octave jumps.
   - Below G4 the lowest sample is stretched down. Roland's own patch does the same.
2. **Wider splits.** Use `RT Keyboards › FLT` (Tron flutes) and `ORG` (Optigan). Pitch should stay continuous across the split points.
3. **Velocity layers.** Use `RT Keyboards › PNO › PNO:Mark V / a` and `BS › BS :Rhodes Bs 1a`. Soft, medium and hard playing should switch samples.
4. **Drum maps.** Use `RT Drums › KIT › KIT:Brushes Kit` and `DRM › DRM:TR-808!`.
   - Every drum should play at its natural pitch. The kick must not be detuned.
   - Stereo hits (key 31 in Brushes Kit) should be panned left and right, with both sides sounding.
5. **Loops.** Hold strings and organ notes. Listen for clicks or gaps at the loop points.
6. **Known suspect.** `RT Strings › CMB › CMB:Ens.Violin 1` uses samples whose root on the disc is C4 for every note, so it will probably play out of tune. Does EOS's own import play it the same way?

## Not carried yet

The patches play with default envelopes and no filter. These aren't converted:
- envelopes, filters and LFOs;
- velocity crossfades;
- patch-level level and tuning.

That matches what EOS's own Roland import does. Other conversions of the same discs often fill these in by hand.

## Report back

- Which checks fail, on which sampler, and how: wrong pitch, wrong sample, a missing layer, or a missing stereo side.
- For check 6 and anything else odd, whether EOS's own import of the same patch sounds the same.
