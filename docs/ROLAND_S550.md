# Roland S-50, S-550 and S-330 disks

The Roland Floppies source holds the disks of Roland's 12-bit samplers, the S-50, S-550, S-330 and W-30, which share one disk format:

- 720 KB floppy images (`.out`) in `Roland sound disks/`, as folders or zips;
- the Roland Sound Library CD **L-CD1** (`ISO/Roland/L-CD1 S-50 Factory Library.iso`), which `discs.toml` moves into this set with `source = "Roland Floppies"`. `Roland LCD1.iso` is the same disc and is left out.

The reader is `isosamp/s550.py`. `isosamp/floppies.py` treats each disk, and each volume of the CD, as one unit, just like the Akai floppies.

## The format

The module docstring has the byte map. In short:
- **Floppy layout:** the system program comes first (empty on a data disk). The sound data starts at 0xFC00: 16 patches, the function and MIDI parameters, 32 tones, and two wave banks of 18 segments of 12,288 samples each.
- **Floppy samples:** 12-bit two's complement, two samples in three bytes.
- **CD volumes:** the same sound data, with each sample in a 16-bit word. They are listed in a directory at 0x200 and sorted into 42 instrument groups ("Acoustic Piano", "Brass Section", ...). Those groups become the CD's categories.
- **Tones:** a tone is one sample with its own envelope, filter and LFO. A *sub tone* plays another tone's wave with its own settings and its own start, end and loop points.
- **Patches:** a patch maps each of 109 keys (C0–C9) to a tone, with a second map for the key modes that use two tones.

Where the field offsets come from:
- the S-550 owner's manual (MIDI implementation);
- s550util by Peter Heitzer (the layout only; its sample and point decoding have bugs).

Checking against the disks:
- the decoded waves are smooth;
- loops join;
- a CD volume's waves equal its floppy copy's, sample for sample.

## Conversion

| S-550 | Becomes |
|---|---|
| Patch | Preset (E-mu) / program (Akai), named as on the disk |
| Key map | Zones; a run of keys on one tone is one zone, rooted on the tone's original key |
| Key mode normal | The 1st tone |
| Velocity switch | 1st tone below the threshold, 2nd tone from it |
| Velocity crossfade, velocity mix | Both tones layered at every velocity (the crossfade itself is not carried) |
| Unison | The 1st tone twice, detuned by the patch's detune |
| Octave shift | Moves the keys a tone plays on, not its pitch (see below) |
| Pitch follow off | Each key is rooted on itself: the tone plays at its own pitch everywhere |
| Loop modes | Forward and alternate loops; one shot plays once; reverse is written reversed |
| 30 / 15 kHz | Kept as the sample rate |
| TVA envelope (8 points) | ADSR: attack to the highest point, decay to the sustain point, release through the points after it |
| TVF | 4-pole low-pass, cutoff, resonance, key follow, its envelope as for the TVA, scaled by EG depth and polarity |
| LFO | LFO 1, sine, to pitch, filter and volume |
| Tone level, patch level | Zone volume |

**Estimates.** No law is published for these, so each is a curve to be checked by ear:
- envelope rate → time: 127 is 2 ms for the full range, 63 about 0.17 s, 1 about 12 s;
- cutoff → Hz: 20 Hz to 20 kHz on a log scale;
- LFO rate, delay and depths.

**Octave shift.** The S-330 "3 Pianos" disk has an octave shift of −1. Its samples' original keys sit at the top of their key ranges only if the shift moves the key map and leaves the pitch alone, so that is how it is converted. The S-760 reader (`roland.py`) shifts both; whether the S-550 does the same should be checked by ear.

## Which disks are kept

The source has 627 disk images, but many repeat each other:
- `S-330_Collection.zip` and `S-550_RSB_Library.zip` are the folders beside them, byte for byte;
- the same library volumes were saved again by different people, with and without the system program, with patches edited or not;
- the RSB floppies are the CD's volumes.

A disk or CD volume is left out when its exact sound data was seen before, or when at most one in eight of its waves is new. A wave is compared over the part its tone plays. The one-in-eight allowance exists because a CD volume and its floppy copy can differ in a single sample. The disc names in `discs.toml` set the order: Roland's own library first (the CD, then the L-Series and RSB disks), then the user collections.

| Disc | Disks or volumes | Kept |
|---|---|---|
| Roland L-CD1 Sound Library | 165 volumes | 156 |
| Roland L-Series Disks | 45 | 11 |
| Roland RSB Library S-50 | 80 | 35 |
| Roland RSB Library S-550 | 60 | 29 |
| S-330 Collection | 32 | 30 |
| S-330 Collection 2 | 230 | 130 |
| S-550 Collection 2 | 68 | 57 |
| S-550 Samples | 20 | 18 |

That is 466 disks and volumes and about 370 MB of 16-bit audio.

Most patch records on these disks are the sampler's unnamed default patches. An unnamed patch whose key maps repeat another patch on the same disk is left out; one with key maps of its own is kept as "Patch N". The result is 2,534 E-mu presets in 42 banks (384 MB, one image) and 2,687 Akai programs (952 MB, one image). The Akai side has more because a program over 99 keygroups is split; patches with pitch follow off have one keygroup per key.

## Categories

- **CD volumes:** the CD's instrument groups.
- **S-330 Collection 2:** its four subfolders (Andreas Sandberg, Classic & World, Peter Forbes Studio, Samuel Lidstrom).
- **Every other disc:** its own name.

A floppy is named after its file and the disk label, e.g. "5501_1 Club E.Piano". A CD volume is named after its code and title, e.g. "RSB5501#1 Club E.Piano - Bass & Wave Synth".
