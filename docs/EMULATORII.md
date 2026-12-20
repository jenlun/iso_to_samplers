# Emulator II banks

The Emulator II Disks source is the `.eii` bank archive (`EII sound disks/EII Archive EII Files`), one folder per category. An `.eii` file is one floppy's bank, always 485,887 bytes.

E-mu never published the format, and no decoder could be found. The layout below was worked out from the library itself (`isosamp/eii.py`), against three references:
- **EMXP's WAV exports** of the same banks (`Sample CDs WAV/EII_Library_*`). They locate every sample, by correlation, and give the decoding to compare against.
- **An S900 copy** of an Emulator II disk (`12 String Guitar #2`). It decides between the possible sample codings: its spectrum matches the differential decoding, not absolute samples.
- **Pitch detection.** The 12-string's six string samples sit exactly at E2 A2 D3 G3 B3 E4. Across 461 voices of brass, strings, flutes, reeds and keyboards, the detected pitch most often agrees with the decoded root key. Octave misses are evenly split up and down, as pitch detectors' are.

## Samples

- 8 bits per sample at 27,778 Hz, **differential**: each byte is a step, not a level.
- A step is µ-law coded: bit 7 is the sign, bits 4–6 the segment, bits 0–3 the step, and the size is ((2q + 33) << segment) − 33.
- The steps are summed by a slightly leaky integrator: x = 0.98 x + 1.75 step. That reproduces EMXP's exports to about −28 dB above 100 Hz.
- A one-pole filter below 5 Hz removes the integrator's DC drift.
- Addresses are in the Emulator II's memory: file offset = address − 38,398.

## Voices

Voices are 256-byte blocks from 0x500, each starting `04 03`:

| Offset | |
|---|---|
| +0x23 | voice ID (0x9B, 0x9C, …) |
| +0xBA | name, 12 characters |
| +0xC6 | flags: bit 2 = loop on |
| +0xC7, +0xCA | sample start (address) and length, 3-byte little-endian |
| +0xCD, +0xD0 | loop start (address) and loop length |

## Presets

Presets are records after the voice blocks: `[length] 00 01 04 …`, the name at +11 and the key map from +37. The key map is runs, until the 61 keys are covered:

`[0x80 if layer A | 0x40 if layer B | key count] [octave] ([voice number] [pitch index] [level]) for each layer present`

- **Voice numbers** index the bank's voice table: number *n* is the voice ID at byte 718 + *n*. Numbers needn't start at 1 nor follow ID order.
- **Pitch:** key 0 is MIDI 24 (C1). A key sounds *index − 16* semitones from the sample's own pitch, an octave lower when the octave byte is 0. Where a voice runs past the top of its range, the Emulator II folds the keys an octave down, and the conversion keeps that.
- **Two layers** sound together, as in a chorus preset that doubles each voice with a detuned copy.
- **Placeholders:** records with no voices are credits ("*SerafineFX*", phone numbers) and are skipped.
- **Edit buffer:** the first 0x500 bytes hold the preset being edited, as voice ID, pitch index and octave byte per key (at 73, 134 and 500). A bank without preset records gets that one.

## Not carried

- The filter, envelopes, velocity and the per-voice fine tune (byte +0x1A, units unknown).
- Voices play at full level with a short release.

## The library

- 1,414 banks and 6,894 presets, about 2.9 GB as 16-bit samples.
- **Groups:** banks are grouped by the 46 categories of the HxC copy (`EII_HXC_Backup/!Libraries`), which holds the same banks.
- **Left out:** "Non Synth Keys" is a copy of "Keys Non-Synths". Other identical banks are kept once.
- **Unreadable:** nine banks have no playable preset.
