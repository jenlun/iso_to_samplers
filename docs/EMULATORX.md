# Emulator X banks on the E6400 and S6000

The Emulator X is E-mu's EOS sampler engine in software. Its banks (`.exb`) store the EOS voice parameters in a newer container, nearly one for one. On the E6400, isosamp therefore writes each Emulator X voice back as a native EOS voice (`isosamp/exb_e4.py`). It does not go through the generic model that other sources use. The S6000 gets the model conversion (`isosamp/exb.py`), as every source does.

## How this was worked out

1. **The container** is documented in ConvertWithMoss's `EMULATORX_FORMAT.md`: the TOC, presets, voices, zones, envelopes, LFOs, cords and samples. Two corrections were needed for this library:
   - A sample file is numbered by the payload of its `E5SL` link, not by the link's index. Without this, Vintage X Pro lost 248 of 580 samples per bank, and Mo'Phatt 45.
   - Cord sources `0x14`–`0x23` are not 16 contiguous MIDI controllers A–P (see below).
2. **A survey** read all 353,784 voices of the 47 archives: which fields, cords, filters and modes are used.
3. **Proteus 2000**, E-mu's conversion of its hardware ROM, shows each field's encoding exactly, because its values are whole EOS bytes:

   | Field | Stored as | EOS byte |
   |---|---|---|
   | envelope time | rate / 254 | ×254 |
   | envelope level | byte / 127 × 100 % | ×1.27 |
   | cutoff | byte / 255 | ×255 |
   | resonance | byte / 127 | ×127 |
   | fine tune | 1/64 semitone in cents | ×0.64 |
   | sample start, chorus amount | % | ×1.27 |
   | chorus width | % | ×1.28 |
   | cord amount | whole % | ×1.27 |
   | volume | whole dB | as is |

   - LFO rates are values from the E4XT's own Hz table (eosed `e4xt_lfo_rate_table.json`).
   - Glide times are values from EOS's sec/oct table (eosed `_GLIDE_UNITS`): 0.002 s is byte 1, 0.052 s byte 26, 0.412 s byte 60.
   - Envelope times are positions on a 256-entry table whose first 128 entries are the EOS rate bytes. The slope matches the EOS 4.62 firmware's rate table to 0.2%.
4. **Old World Instruments** exists on two EOS CDs and as an Emulator X bank (1,576 presets match by name). E-mu re-authored it rather than converting it, so it confirms the shared fields, not every value:
   - tuning, windows, chorus width, glide, non-transpose and solo mode agree in 97–100% of voices;
   - the velocity window confirms EOS's order: low, low fade, high fade, high.

## Field by field (E6400)

| Emulator X | EOS | Status |
|---|---|---|
| Voice key / velocity / realtime window with fades | `vpar[14:26]` | native |
| Zone key, velocity, root, sample | zone entry | native. Zone crossfades are not carried (7,129 of 1,085,338 zones) |
| Transpose, coarse, fine | `vpar[34:37]` | native |
| Volume (dB), pan | `vpar[54]`, `vpar[55]` | native |
| Fixed pitch, solo mode, assign group, key delay, latch | `vpar[38]`, `[39]`, `[27]`, `[28:30]`, `[50]` | native |
| Glide rate and curve | `vpar[37]`, `[53]` | EOS table |
| Sample start offset | `vpar[33]` | native |
| Chorus amount, width, ITD | `vpar[42]`, `[41]`, `[44]` | native |
| Amp envelope depth (`E5Am` byte 9) | `vpar[57]` | agrees in all Old World voices, but those are all 0 |
| Filter type | `vpar[58]` | the same codes. 127 (no filter) becomes a wide-open low-pass |
| Filter cutoff, resonance, morph parameters 1–8 | `vpar[60]`, `[61]`, `[62:70]` | native |
| 12th-order filters 131–163 (6% of voices) | nearest EOS family | substitute, see below |
| Amp, filter and aux envelopes (6 stages) | `pzt[0:12]`, `[14:26]`, `[28:40]` | native. Tempo mode becomes times at 120 BPM |
| LFO 1/2 rate, shape, variation, key sync | `pzt[42:47]`, `[50:55]` | EOS table |
| LFO delay | `pzt[44]`, `[52]` | **estimated**: semitone steps up to about 21.7 s |
| LFO tempo sync | — | keeps the stored rate. The division table is not decoded |
| Lag 0/1 | `pzt[57]`, `[59]` | native |
| 36 cords | 20 cord slots | see below |
| Pitch bend range | a PitWl → Pitch cord, 32 semitones = 100% | the Emulator X moved the cord into the voice header; it goes back as a cord |
| Initial values of controllers A–D | preset header `[56:60]` | **inferred** from the header layout (FX block = parameters 6–21 at 60–75) and Old World's EOS values |
| Initial values of controllers E–P | — | DC cords |
| Function generators, loop override, effects | — | not carried |

### Cords

EOS and the Emulator X use the same source and destination numbers. The Emulator X adds:

- **MIDI controllers I–P** at `0x28`–`0x2F`. EOS has A/B at `0x14`/`0x15` and C–H at `0x20`–`0x25`, in banks of eight. `0x16`/`0x17` are the foot switches: FtSw1 → KeySust is in 338,000 voices.
- **Cord-amount destinations C18Amt and up**, and a few destinations EOS lacks (`0x3A`/`0x3B`, `0x45`–`0x47`).
- **A few sources EOS lacks** (`0x80`, `0x81`, `0xD0`–`0xDA`, probably the function generators).

The conversion to EOS's 20 slots works like this:

1. Cords that do nothing are dropped. These are amount 0 with no other cord modulating them.
2. A controller I–P cord becomes a DC cord at the controller's initial value. A controller E–H with a non-zero initial value gets a DC cord too, and the controller still works on top.
3. A DC cord into another cord's amount is folded into that amount, which is exact. DC cords into the same destination are merged.
4. Cord-amount destinations are renumbered to the new slots.
5. If more than 20 remain, the cords dropped are controllers C–H at an initial value of 0. These are knobs that do nothing until moved.

In Proteus 2000 that affects 1,069 of 9,342 voices, almost all of them LFO 2 rate or envelope times on controller H. What a voice sounds like at rest is kept in every voice.

### 12th-order filters

The Emulator X added 33 12th-order filters (the Proteus 2000 family's), and EOS doesn't have them. The Proteus X manual lists them in order but prints no numbers. Codes 131–163 are taken as that order, which is an assumption: there are exactly 33 of each, and the most common codes come out as low-pass sweeps. Each gets the EOS filter of its family:

| 12th-order type | EOS stand-in |
|---|---|
| LPF | 6-pole low-pass |
| VOW | Vocal |
| PHA | Phaser |
| FLG | Flanger Lite |
| EQ | Swept EQ |
| REZ, DST, WAH, SFX | 4-pole low-pass |

## To confirm on hardware

1. **Controller initial values A–D in header bytes 56–59.** Check a Proteus 2000 preset that sets controller A, such as `kb1:DynamicGrand` (A = 75): its filter should start part open.
2. **LFO delay** byte against time.
3. **The 12th-order filter substitutes**, by ear.
4. **Chorus width sign:** byte = −width × 1.28.

## Presets larger than the sampler's RAM

The Emulator X streams samples from disk. The samplers load a whole preset into RAM, so anything larger than the RAM can't play at all. The limits used are 120 MB per preset on the E6400 (128 MB fitted) and 240 MB per program on the S6000 (256 MB). Sizes are those of the 16-bit samples the sampler gets: a 32-bit float sample counts half its file size.

About 3% of the library is larger (714 of 21,956 presets): mostly Modern Symphonic Orchestra, Vintage X Pro and the multi-gigabyte pianos. Each is trimmed in this order, stopping as soon as it fits (`exb.fit`):

1. **Fewer velocity layers.** Zones on the same keys form a stack. Every stack keeps the loudest layer and an even spread below it, one layer fewer per round. A dropped layer's velocities go to the nearest kept layer, split halfway between their centres.
2. **Mono**, if one layer per stack is still too large. A stereo sample becomes the average of its sides, which keeps the full frequency range.
3. **Half the sample rate**, at most twice, with a windowed-sinc low-pass. Only Platinum 88 and Studio Grand get here: they are 1.4–7 GB per preset.
4. **Left out**, if even that doesn't fit. Nothing in the library comes to this.

| Product | E6400 | S6000 |
|---|---|---|
| Modern Symphonic Orchestra | 340 fewer layers, 16 also mono | 22 fewer layers |
| Vintage X Pro | 67 fewer layers, 44 mono, 6 half rate | 19 fewer layers, 3 mono |
| Platinum 88 | 16 fewer layers, 3 mono, 18 half rate, 16 quarter rate | 7 fewer layers, 18 mono, 16 half rate |
| Studio Grand | 2 mono, 24 half rate | 2 fewer layers, 24 mono |
| Beat Shop One/Two, EW PS18, Schimmel Grand | 19 fewer layers | — |

Each trimmed preset has a line in the bank's log, and the catalogue marks it.

**Banks.** Presets that share samples go into one bank wherever they fit, not only when they are adjacent, so a shared sample is stored once per bank. Modern Symphonic Orchestra went from 976 banks (127 GB) to 323 (32 GB). Its 10 GB of samples still take three times that, because an E4 bank carries its own samples and MSO's presets draw on pools of 150–450 MB.

## S6000

The model conversion carries:
- key and velocity ranges, root, tuning, volume, pan and loops;
- the amp envelope;
- low-, high- and band-pass filters at the cutoff the preset starts at, including the initial values of every controller that drives cutoff or resonance;
- the filter envelope, key tracking, velocity, and LFO depth to pitch and cutoff.

Envelopes become ADSR, and E-mu-only filters and most cords have no Akai counterpart.
