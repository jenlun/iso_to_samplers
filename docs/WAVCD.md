# Sample CDs as WAVs

`Sample CDs WAV/` beside the library holds sample CDs that have been ripped to WAV files, mostly Akai CDs ("Partition A/BRASS 1/TRP C3.wav"). The programs are gone: there are no key ranges, velocity splits, envelopes or filters. What is left is each WAV's `smpl` chunk (root key and loop) and its name. `isosamp/wavcd.py` rebuilds playable presets from that.

Most of the folder repeats CDs that are already built from their ISOs (the Roland L-CDP series, the Akai Sound Library, X-Static Goldmine, Spectrasonics, East West, the Gigapacks…). Only discs that add something are configured, as four sources:

| Source | Discs |
|---|---|
| Vintage Instruments | ARP Solina, Ensoniq Mirage, Fairlight CMI, Fairlight II Famous Disks, First Call Vintage Keyboards, Propeller Islands Cathedral Organ, Propeller Island Legendary M400, Keith Emerson C3 Invasion, Mellotron Archive, Optigan Official Orchestron, Wurlitzer EP200 |
| Wizoo | Platinum 24 Electronic, Powered DX, Powered Nord, Powered Wave |
| Xsample | Vol. 1–9 |
| Synth | Back In Time Big Bang, Korg Universe 1, CMP Analogon, Masterbits Vintage Voltage, Roland JV-2080, World of Synthesizers 1, Synclav FM, Synthworx Access Virus B and Korg MS-2000 |

They all sit in one library folder, so each disc names its source in `discs.toml` (`source = "Wizoo"`).

Left out as copies:
- Mike Pinder - Mellotron is the same set of files as Mellotron Archive CD.
- InVision's Keith Emerson - The Most Dangerous Synth and Organ is the same as Keith Emerson C3 Invasion.
- The `zips/` folder's archives are empty (0 bytes).

## From folders to presets

One folder is one Akai volume or one category of the CD. In each folder:

1. **Sounds.** A sample's *family* is its name without the note, a left/right marker or a trailing number. For example, "TRP C3" belongs to "TRP", "ADHYPA24" to "ADHYPA" and "U085  C2  -L" to "U085". One family is one sound. Akai's 12-character names cut some names short ("R  F#1  DANC" beside "F#1  DANCE-L"), so a family whose name starts another's joins it.
2. **Roots.** A root comes from `smpl` when it tells something: a root other than 60, or roots that differ within the family. Most converters write 60 when they know nothing. Otherwise the root comes from a note in the name. Discs differ on octaves (C1 is key 36 on the Virus disc, key 24 on the JV-2080), so each disc's offset is taken from the samples that have both a note and a telling `smpl`. Failing both, the pitch is measured with YIN (`isosamp/pitch.py`, as for S900 disks) when it is clear.
3. **Key map.**
   - Roots that differ make a multisample, split half-way between roots.
   - A family whose samples share one root, or have none, is a kit: one sample per key from C2, each at its own pitch (Optigan discs, hits, loops).
   - Several samples on one root, beside other roots, are takes. The first take of each root makes the preset, the second "… 2", and so on (Synclav FM's sounds, Analogon's "PSYKO3"/"PSYKO4").
4. **Velocity.** Families that differ only in a final P, M or F are velocity layers of one preset, soft to loud (Xsample's "TROP"/"TROM"/"TROF", First Call's "CLAV2P"/"CLAV2F").
5. **Stereo.** Left and right samples with the same root and length are joined into one stereo sample; otherwise they are panned hard left and right.

Folders that the rules above would break into crumbs are taken as a whole:
- A folder where every sample has its own `smpl` root, with no two alike, is one instrument, however its names run. Mellotron folders name samples "A#18VOICE CH", "C#38VOICE CH"; "300 STRINGS" has cellos below violas.
- A folder of drum one-shots is one kit. These are folders with a drum word in the name, or with no loops, no roots, no notes and hardly any clear pitch (Wizoo Platinum 24's "808 SOFT P1").
- A folder that still comes out mostly as single samples or tiny kits is planned again with coarser families. The coarse family is the letters of the name alone: "48-BOLERO WE" belongs to "BOLEROWE", "51501C#" to "".
- A folder left with four kits or more gets one kit of them all.
- A kit holds at most 92 keys; a larger one continues in "Kit 2".

`discs.toml` can override the families: `wav = { family = '<regex>', kit = true }`. The regex's group 1 names the sound a file belongs to, and `kit` lays each sound out as a kit. The Ensoniq Mirage uses both. Its files are "SYNTH_34-2L-5" (disk, sound, wavesample), and nothing says which keys a wavesample had, so each disk is one kit.

## Envelopes

Nothing of the programs' settings survives, so the presets play the samples as they are:

| Preset | Amp envelope |
|---|---|
| Looped | attack 2 ms, full sustain, release 0.3 s |
| One-shot multisample | full sustain, release 0.25 s |
| Kit | full sustain, release 1.5 s (hits play out) |

There is no filter, LFO or velocity to volume.

## Counts

Built and read back with 0 problems (2026-12-28); not yet heard on the samplers.

| Set | Discs | Presets / programs | E6400 | S6000 |
|---|---|---|---|---|
| Vintage Instruments CDs | 11 | 972 | HD1, 41 banks, 3.2 GB | HD1–HD2 |
| Wizoo CDs | 4 | 395 | HD1, 19 banks, 1.5 GB | HD1 |
| Xsample CDs | 9 | 505 | HD1, 48 banks, 3.8 GB | HD1–HD3 |
| Synth CDs | 9 | 1,891 | HD1, 43 banks, 3.6 GB | HD1–HD3 |

Measured pitches are cached in `out/wavcd-pitch.json`, as measuring takes most of the time of planning a disc.
