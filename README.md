# isosamp

Reorganises sample CDs (ISO images) into hard-disk images for two samplers:

- **E-mu E6400 Ultra** (any EOS): E4B banks on EMU-fs SCSI disk images, or one FAT disk for EOS 4.7+.
- **Akai S6000** (and S5000): `.AKP` programs and WAVs on FAT16 SCSI disk images.

The images are for ZuluSCSI / SCSI2SD. Both samplers get every disc. Akai CDs are converted to E-mu banks, and E-mu CDs are converted to Akai programs.

It reads:

| Source | Example | Read by |
|---|---|---|
| Akai S1000/S3000 CD-ROMs | Akai Sound Library, Advance Orchestra, Housemaster | VinSamLib (disc) + mpc2emu (programs) |
| E-mu EOS CDs (E4B banks on EMU3) | Producer Series | VinSamLib |
| Emulator III CDs (EIII banks on EMU3) | Emulator Standards, E-mu Classics | VinSamLib (disc) + mpc2emu (banks) |
| Roland S-750/760/770 CDs | Roland L-CDP series, Gigapack | mpc2emu (sample and partial records) + `isosamp/roland.py`: audio through the disc's sample directory and FAT, key splits from the patch, envelopes, filter, LFO, levels and tuning. Tested on hardware: both samplers sound right. |
| E-mu Emulator X banks (.exb + SamplePool, as folders, .zip or .7z) | Proteus 2000, Vintage Keys, Virtuoso | `isosamp/exb.py`, read in place from archives. The E6400 gets native EOS voices (`isosamp/exb_e4.py`: 6-stage envelopes, filter types, cords, fades), the S6000 the model conversion. Presets larger than the sampler's RAM (3%) are trimmed to fit: fewer velocity layers, then mono, then a lower sample rate. See `docs/EMULATORX.md`. **Being tested on hardware**, see `tests/hardware/EMX_TEST.md` |
| Akai floppy images: S900/S950 and S1000/S3000 (raw `.img`/`.akai`, HFE, Teledisk `.td0`; folders or a .zip of them) | PSL9000 and SL5000 factory libraries, home-made S900 disks | `isosamp/floppy.py` (containers and the floppy filesystem), `isosamp/s900.py` (S900 samples and programs), mpc2emu (S1000/S3000 programs). Disks without programs get programs made from their samples. See `docs/FLOPPIES.md` |
| E-mu Emulator II banks (.eii) | The Emulator II library, 1,414 banks | `isosamp/eii.py`: a reverse-engineered reader (µ-law differential samples, voices, layered presets). See `docs/EMULATORII.md` |
| Roland S-50/S-550/S-330/W-30 disks (720 KB `.out` floppy images, folders or .zip) and the L-CD1 library CD | Roland RSB and L-series libraries, user collections | `isosamp/s550.py`: 12-bit waves, tones and sub tones, the patch key map with its key modes, envelopes, filter and LFO. Disks repeating another disk's waves are left out. See `docs/ROLAND_S550.md` |
| Single-cycle waveforms (folders of short WAVs) | Adventure Kid Waveforms, 4,358 waves | `isosamp/akwf.py`: each wave becomes a preset with a starting patch chosen by category (envelopes, filter, vibrato), played from eight band-limited copies across the keyboard. The catalogue draws every waveform (`isosamp/wavesheet.py`). See `docs/AKWF.md` |
| Sample CDs ripped to WAV (folders of WAVs, programs gone) | Mellotron Archive, Optigan, Fairlight CMI, Wizoo Powered series, Xsample, Synthworx | `isosamp/wavcd.py`: presets rebuilt from the WAVs' `smpl` roots and loops and their names: multisamples split between roots, kits of one-shots, velocity layers from P/M/F names, L/R pairs joined into stereo, pitch measured where nothing else tells. See `docs/WAVCD.md` |

> This is an unofficial tool. No audio is included, so you need your own discs. Back up your media before using images on hardware.

## Why

An Akai library CD is hundreds of floppy-sized volumes with 12-character names, spread over partitions A–M. On the sampler you pick a partition, then a volume, then a program. isosamp groups each disc **by category**, so you browse folders like these:

```
Akai S6000:  Akai Library 1/Strings/<program>.AKP
E-mu:        folder "Akai Lib 1", bank "Strings"   (all the string volumes' programs as presets)
```

## Install

```
python3 -m venv .venv && .venv/bin/pip install -e ../sfm_to_samplers -e '.[dev,sheet]'
```

It needs these checkouts next to this folder:
- [mpc2emu](https://github.com/lentferj/mpc2emu) and [VinSamLib](https://github.com/lentferj/VinSamLib) (or set `ISOSAMP_MPC2EMU` / `ISOSAMP_VINSAMLIB`);
- `../sfm_to_samplers`, whose AKP writer, WAV writer and image builders are reused.

## Use

```
isosamp scan                  # how each disc will be grouped (-v lists every volume)
isosamp build                 # E-mu banks + Akai programs + images -> out/
isosamp --images /Volumes/Media/Sounds/Hardware build emu --resume
                              # images on another disk; --resume skips finished images (emu or akai)
isosamp verify                # read everything back and check it
isosamp sheet                 # out/<source> CDs.pdf: one printable catalogue per source
isosamp --source AKWF export DEST   # copy the banks, programs and WAVs off the images
                              # into DEST/<set>/{emu,akai}, e.g. to publish a set
isosamp --disc "Library 1" build akai   # just one disc
isosamp --source "Akai CDs" build emu   # just one source's set (its source or set name;
                              # an exact name wins over a part of one, so "Akai" is not "Akai Floppies")
```

Discs are read from `/Volumes/Media/Sounds/ISO` when that folder exists, otherwise from `references/`; change it with `--library`.

The library folder can contain:
- disc images (`.iso`, or `.dmg` for an E-mu disc), loose or in subfolders such as `AKAI/`, `EIII/` and `EIV/`;
- extracted S5000/S6000 CDs, i.e. folders of `.AKP` and `.WAV` files. Their programs go through an AKP reader to become E-mu banks.

### One set of images per source

Each source (the CD's original format) gets its own set of images and its own catalogue, so you can load the Akai CDs, E-mu CDs, Roland CDs, Emulator X CDs, Akai Floppies, Emulator II Disks, Roland Floppies, AKWF Waveforms and the WAV sample CDs (Vintage Instruments, Wizoo, Xsample and Synth CDs) as separate sets of disks.
- The `[sources]` table in `discs.toml` maps library folders to sources: `AKAI/` to Akai, `EIII/` and `EIV/` to E-mu, and `Roland/` to Roland.
- A source can sit beside the library: Emulator X banks are in `EmulatorX/` next to `ISO/`, so their `iso` paths start `../EmulatorX/`. Archives (`.zip`, `.7z`) are read in place, member by member; the library is only read.
- A folder that the table does not list becomes a source of its own, named after the folder. A new format then needs only its own folder and a reader.

`build` writes, for each source:

```
out/images/<source> CDs/emu/HDn_ISO.hda    EMU-fs, about 4 GB each (--emu-disk-mb)
out/images/<source> CDs/emu/HDn_ISO.json   which discs and banks each image holds
out/images/<source> CDs/akai/HDn_ISO.hda   FAT16, up to 2 GB each; <disc>/<group>/*.AKP *.WAV
out/images/<source> CDs/akai/HDn_ISO.json  which folders and programs each image holds
out/<source> CDs/                          manifest.json, emu_report.csv, akai_report.csv
out/<source> CDs/akai/<disc>/<group>/      only with --no-images: the Akai tree as plain folders
```

Each set numbers its images from HD1.

On the ZuluSCSI card, rename an image to `HD<ID>_512.hda`.

### Images are built in batches

The whole library does not fit on one disk twice over, so `build` works through it one batch at a time, for both samplers:
1. Banks (E-mu, one disc at a time) or folders (Akai, one category at a time) are written to a `.work` folder beside the images, so the work files land on the same disk as the images, not the one holding the code.
2. Once the next one would overflow the current image (E-mu: `--emu-disk-mb`, default 4096; Akai: 2 GB, the FAT16 limit), the batch becomes `HDn_ISO.hda` in the image folder. An Akai CD can therefore span two disks; the catalogue says which disk each category is on.
3. Every file is read back from the image and compared byte for byte (Akai images also go through `fsck_msdos`), and only then are the work files deleted.
4. `HDn_ISO.json` beside the image records what it holds. `--resume` uses these files to skip finished discs after an interruption, and `sheet` builds the catalogue from them.

## The catalogue

`isosamp sheet` makes one catalogue per source, `out/Akai CDs.pdf`, `out/E-mu CDs.pdf`, `out/Roland CDs.pdf`, `out/Emulator X CDs.pdf`, `out/Akai Floppies.pdf`, `out/Emulator II Disks.pdf`, `out/Roland Floppies.pdf`, `out/Vintage Instruments CDs.pdf`, `out/Wizoo CDs.pdf`, `out/Xsample CDs.pdf`, `out/Synth CDs.pdf` and `out/AKWF Waveforms.pdf` (with every waveform drawn; published with its banks at [akwf-samplers](https://github.com/jenlun/akwf-samplers)), which you can print and keep next to the samplers. Run it after `build`.
- The first page is a cover with every CD's artwork, followed by a page showing which disk image holds which CD. In the PDF, each cover and disk-map entry links to that CD's page, and the artwork at the top of a CD's page links back.
- Each CD then gets its own pages. Every category says which E-mu bank and Akai folder it is in.
- Under each category is every original volume or bank, with its E-mu preset numbers and the names of the programs it became.

Printing needs Pillow and Google Chrome or Chromium; the HTML is saved next to the PDF.

Cover art is not in the repo. Put images in `art/` and name each one with `art = "art/<file>.jpg"` in the disc's entry in `discs.toml`. A CD without art gets a coloured tile. `art/SOURCES.txt` records where each downloaded cover came from.

## Adding discs: `discs.toml`

Each disc is one `[[disc]]` entry with these fields:
- a long name (the Akai folder);
- a short name (the E-mu folder, 16 characters at most);
- `groups`: `[name, regex]` rules matched against each unit's key, which is `A/3001 G.PF 2` for an Akai volume and `Folder/Bank` for an E-mu bank.

A unit that matches no rule is grouped by its partition or folder. `scan` warns about ISOs in the library that are not in the file yet. A new disc works with just `iso`, `name` and `short`, grouped by partition, and rules can be added later.

- `merge = false` keeps a disc's E-mu banks one for one. Use it for discs whose banks are already sensible units.
- `skip` leaves units out, such as info banks.

Akai discs without rules are grouped by partition. Each group is named after the word most of its volumes share ("Kick", "Snare"), or else after its first volume ("A Conga"). An E-mu disc keeps its folders as groups; a disc with a single folder uses the disc's short name. With the default `merge = "auto"`, an E-mu source bank of 8 MB or more stays a bank of its own, and smaller ones are merged.

Group names become E-mu bank names. A group that would go over `--bank-mb` (default 96 MiB), 1000 presets or 999 samples is split into "Strings 1", "Strings 2" and so on, in disc order.

## How it converts

**E-mu output**
- **Akai and EIII sources** go through mpc2emu's common model and `write_e4b`. The Akai and EIII parameter mappings are mpc2emu's, measured on an E4XT and an S3000XL.
- **E4B sources are never re-encoded.** A bank that stays whole is copied byte for byte. Merged banks are put together by VinSamLib's assembler, which copies preset and sample chunks verbatim.

**Akai output** (S5000/S6000 CDs are copied unchanged; every other source goes through the common model)
- Each preset becomes one program. A voice's zones are grouped by key range into keygroups of up to 4 velocity zones.
- Each keygroup carries the voice's amp envelope, its low-pass cutoff and resonance, and the zones' tuning, pan and level.
- The root and loop go in each WAV's `smpl` chunk. A WAV is rooted at the key most of its zones use. A zone more than 36 semitones from that gets its own copy, which only happens in drum maps.
- A program with more than 99 keygroups is split.
- Keys below 21 are dropped (that is the S6000's range).
- Sample names are unique across the whole Akai output, so programs from different folders can be in memory together.

**Working around mpc2emu: constant pitch.** mpc2emu's S1000/S3000 program reader marks every keygroup as constant pitch (`non_transpose`). It tests the CP1–CP4 bytes at offsets 132–135 on the parsed keygroup dict rather than the raw block, so every offset is filtered out and `all()` of nothing is true. The E6400 then plays every key at the sample's own pitch; the S6000 side never reads the flag. isosamp checks the raw program bytes itself (`extract.fix_constant_pitch`) and clears the flag unless a keygroup really has all four CP bytes set. This applies to the Akai CDs and the S1000/S3000 floppies. mpc2emu itself is left as it is.

**Working around mpc2emu: loop ends.** mpc2emu stores an E4B loop end as the frame before the loop's last frame. The E6400 plays to the stored frame, so loops came out one frame short, which is audible as a buzz on short loops and single cycles. It also leaves a mono sample's right-channel fields zero, which EOS reports as "Mono End Zero!!". `emu_out.eos_loops` and `fill_right_fields` correct both for every converted bank (found with sine tests on the E6400, `tests/hardware/AKWF_TEST.md`). EOS also reports "Mono Start Zero!!" when a sample's loop points sit too close to its start or end. Isolated on the E6400 with one-preset banks and the integrity tool (`tests/hardware/mono_test.py`, 2026-12-30):
- A loop starting before frame 6 is reported. The integrity tool adds silence in front and repeats the loop's start after its end. `emu_out.eos_edges` does the same: silence before such a loop, the loop's continuation after a loop that ends within 8 frames of the sample end, and two silent frames at any end that isn't silent.
- An unlooped sample is reported too. mpc2emu stores its unused loop points at the first and last frame, and the integrity tool moves them to 6 frames in and 5 back from the end. `emu_out.unlooped_points` sets them the same way.
- A loop ending at the sample's end is not reported on the E6400.

Banks copied from E-mu CDs are written by EOS and already have these points.

What the Akai side does **not** carry yet:
- LFOs, modulation routings, velocity→filter and key→envelope. The program velocity sensitivity is a fixed default.
- E-mu filter types other than low-pass.

The E-mu side carries most of these through mpc2emu.

## Hardware status

What has been played on the samplers so far, by ear:

| Set | E6400 Ultra | S6000 |
|---|---|---|
| Roland CDs | Sounded right; rebuilt with the loop-end and mono-field workarounds, to be re-tested | Sounds right |
| Emulator X | Loaded and played; rebuilt with the loop-end and mono-field workarounds, to be re-tested | Being tested |
| Akai Floppies | S900/S950 disks play right. S1000/S3000 programs played at one pitch until the constant-pitch workaround above; rebuilt, to be re-tested | Being tested |
| Akai CDs | Rebuilt with the constant-pitch and loop-end workarounds, to be tested | Not yet |
| Emulator II Disks | Being tested | Not yet |
| AKWF Waveforms | Not yet | Not yet |
| Roland Floppies | Not yet | Not yet |
| Vintage Instruments, Wizoo, Xsample, Synth CDs | Not yet | Not yet |
| E-mu CDs | Not yet | Not yet |

By format:

| | |
|---|---|
| E4B from Akai/EIII | mpc2emu's writer, hardware-verified on an E4XT |
| E4B copied/merged | Source bytes unchanged / VinSamLib assembler |
| EMU-fs image | mpc2emu's builder (≤ 4 GB is verified on an E4XT). `verify` reads every bank back byte-identical |
| AKP programs | sfm2samp's writer, **untested on an S6000**. Try `--gen 3` if programs are rejected |
| Akai FAT16 image | sfm2samp's builder. `fsck_msdos` is clean and `verify` reads every file back byte-identical |

## Layout

```
discs.toml          per-disc names and grouping rules
isosamp/catalog.py  discs.toml + units on each ISO (VinSamLib)
isosamp/plan.py     groups -> E-mu banks / Akai folders
isosamp/extract.py  units -> mpc2emu common model
isosamp/emu_out.py  E4B banks
isosamp/akai_out.py AKP programs + WAVs
isosamp/verify.py   read-back checks
isosamp/sheet.py    PDF catalogue
isosamp/exb.py      Emulator X banks; RAM trimming (exb_e4.py: native EOS voices)
isosamp/roland.py   Roland S-7xx discs
isosamp/floppy.py   floppy containers (raw, HFE, Teledisk) and the Akai floppy filesystem
isosamp/floppies.py a collection of floppies as one disc: sets, duplicates, units
isosamp/s900.py     S900/S950 samples and programs; programs made from sample-only disks
isosamp/pitch.py    YIN pitch detection for samples with no pitch in their headers
isosamp/eii.py      Emulator II banks
isosamp/s550.py     Roland S-50/S-550/S-330 disks and the L-CD1 CD
isosamp/akwf.py     single-cycle waveforms: band-limited zones, starting patches
isosamp/wavesheet.py the waveform set's catalogue
isosamp/wavcd.py    sample CDs as WAVs: sounds, roots and key maps from smpl chunks and names
```

## Licence

GPL-2.0-or-later (it imports mpc2emu and VinSamLib, both GPL-2.0-or-later).
