# Akai floppies

The Akai Floppies source is folders of disk images (`Akai sound disks/` beside the ISO library). Each folder, or a .zip of disk images, is one collection in `discs.toml`, and each floppy in it is one unit.

## Reading a disk

**Containers** (`isosamp/floppy.py`), each turned into the raw sector image (800 KB or 1.6 MB):
- **Raw images** (`.img`, `.akai`, `.ima`). A dump a few blocks short is padded.
- **HFE v1**, from the HxC floppy emulator: MFM bitstreams per track. These are decoded to sectors by finding the A1 sync marks, the ID fields and the data fields.
- **Teledisk** (`.td0`), raw, repeated-pattern and run-length sectors. Teledisk also records sectors that aren't part of the disk: one numbered 110 on every track (flag 0x40), and a stray long sector on an extra track. Only the 1 KB sectors numbered 1–n on the first 80 tracks are kept. Advanced compression (LZHUF, files starting `td`) is not read: that is one disk, `Bubbhiss.td0`.

**The floppy filesystem** is the same on the S900/S950 and the S1000/S3000 (akaiutil):
- 1 KB blocks;
- a 64-entry directory of 24-byte entries at the start;
- a block map at 0x600, with one 16-bit next-block entry per block.

There are a few exceptions:
- An **S3000 floppy** flags the first directory slot with type 0xFF. Its real directory has 512 entries after the header. It is at block 5, and the 800 KB disks here have it at block 5 too, where VinSamLib expects block 4.
- The directory is **packed**: the first entry with neither name nor type ends it, and the bytes after it can be stale. An S900 disk may have a named entry with type 0 ("TONE PRGRM"), which is skipped.
- **Names** are ASCII on the S900 and the Akai character set on the S1000.

## S900/S950 (`isosamp/s900.py`)

The layouts are from akaiutil.

- **Samples:** a 60-byte header, then 12-bit data packed in two halves. Compressed samples (S950) are delta-coded; none of the disks here use them. The header gives the rate, the pitch in 1/16 semitone, the start and end points, the loop length, the play mode (one-shot, loop or alternating) and the direction.
- **Programs:** 70-byte keygroups, each with a key range, a soft and a loud sample split at the velocity switch (or at the crossfade's 50% point), tuning per sample, constant pitch and one-shot flags.
- **Not carried:** no envelope or pan is decoded from an S900 program. Voices play at full level. A one-shot plays to its end, as on the S900.

## S1000/S3000 programs

These go through mpc2emu's S3000 program reader, with the samples looked up on the disk and then on the rest of its set. mpc2emu's reader marks every keygroup as constant pitch, which made the S1000 disks play one note on the E6400; isosamp reads the CP bytes from the raw program itself and clears the flag where the program doesn't set it (see the README, "Working around mpc2emu").

## Disks without programs

Most home-made S900 disks hold samples only: 26,529 samples on 2,813 disks, and no programs. Each such disk gets programs made from its samples (`s900.auto_presets`). This works for S1000 sample disks too:

| The disk's samples | Programs |
|---|---|
| Different root pitches (a multisample) | One program, the samples spread across the keyboard by pitch, plus a kit of any left over |
| Mostly looped, e.g. single-cycle waveforms | One chromatic program per sample |
| No pitch in the headers, but the audio is clearly pitched: at least 70% of the samples score 0.75 or more with the YIN detector (`isosamp/pitch.py`), and the names don't mostly read as drums | The same as the two rows above, with each sample's pitch measured: a multisample if the measured notes differ, else one chromatic program per sample, each tuned by the measured cents |
| Anything else: drums, effects, speech | A kit: one sample per key from C2 up, each at its own pitch |

Most home-made disks lost their pitch on the way to the S900: every sample sits at the default C4. Measuring the pitch is what makes the Emax, Emulator II, Korg M1 and similar disks playable; on the Emulator II 12-string disk it finds the six strings at exactly E2 A2 D3 G3 B3 E4.

A sample shorter than 50 ms with no loop is taken as a single-cycle waveform and looped end to end. That covers the SQ-80, K1 and Prophet VS wave disks.

## Sets and duplicates

- **Sets:** a factory set can put its programs on one disk and samples on the others, as the S1000 Grand Piano disks do. Disks whose names differ only in a trailing number ("GrandPiano1", "Lofi bass - disk 2") form a set. A program finds its samples on its own disk first, then on the rest of the set. A sample-only disk in a set that has programs only lends its samples.
- **Duplicates:** identical disks (the same image bytes) are kept once per source: the first in disc order, then in order within the collection. The S3000XL soundbank, for example, is almost all copies of the S3000 disks.

## What is left out

- The incomplete v1 copies of the PSL9xxx and SL5xx libraries; the complete libraries are the zips in `Extra`.
- The S01 disks, which are a different format.
- Three disks that don't read: `Bubbhiss.td0` (advanced compression), `S2000 Demo Sequence.img` (a 1.44 MB sequence disk) and `XUNA-SYN.TD0` (no files).
