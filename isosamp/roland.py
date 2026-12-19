"""Roland S-750/760/770 discs, read patch by patch.

AUDIO. Each sample's audio is a chain of 9216-byte clusters. The sample
directory (32-byte entries from 0xCD800, one per sample record) gives the first
cluster (word 6) and the cluster count (word 7); the FAT (LE16 from 0x80800)
links the clusters, 0xFFF8 ending a chain. Cluster c sits at
0x2B5800 + (c - 2) * 9216 on every disc: on discs whose FAT marks clusters
2..115 reserved those clusters still take their space, so audio starts at
cluster 116 (checked by loop points: they join seamlessly at exactly this
offset and nowhere near it). mpc2emu takes the audio as the record sizes laid
end to end from 0x2B5800, which is wrong on those discs and on discs not
written in record order; either way a sample played the tail of one note, a
gap, and the start of the next.

KEYS. mpc2emu reads the samples and the partials (a partial is up to four
velocity or stereo zones of one sample each) but not which partial plays on
which key. That is in the PATCH record (512 bytes from 0x155800): at +256, 88
LE16 words, one per key from A0 (MIDI 21), each the 0-based index of the
partial that key plays, 0xFFFF for none.

PARAMETERS, worked out from the S-760 manual's parameter list and value
statistics over all 57,812 partials (no byte map has been published):

  partial +30 level, +44 pan (L32..R32), +45 coarse, +46 fine (in the zone
    sub-records' spare bytes); zone sub-record +2 pitch key follow (8 = normal,
    0 = off: drums), +3 level
  partial +75 filter mode (-1 off, 0 LPF, 1 BPF, 2 HPF: not carried, see
    FILTER_TYPE), +76 cutoff, +77 resonance
    +82 filter envelope L0, +83..85 L1..L3, +86..89 T1..T4, +90 depth (-63..63)
    +100..102 amp envelope L1..L3 (L0 = 0), +103..106 T1..T4
    +112 LFO wave, +113 rate, +115 delay, +118/119/120 pitch/filter/amp depth
  patch +17 level, +18 pan, +24 octave shift (-2..2: moves the incoming key
    before the key table, so it becomes a shift of the zones' key ranges),
    +25 coarse, +26 fine

Roland envelopes run L0 -T1-> L1 -T2-> L2 -T3-> L3 (sustain) -T4-> release.
They become an ADSR: attack to the highest level, decay to L3 over the
remaining times. The 0..127 time, cutoff and LFO scales have no published
law; the curves below (`env_seconds`, `cutoff_hz`, ...) are estimates to be
checked by ear against the S-760 itself."""
from __future__ import annotations

import math
import struct
from functools import lru_cache
from pathlib import Path

from . import env  # noqa: F401
from parsers.roland_s7xx_parser import (RolandImage,  # noqa: E402
                                        read_roland_partials, read_roland_samples)

PATCH_BASE = 0x155800
PATCH_STRIDE = 512
PARTIAL_BASE = 0x1D5800
PARTIAL_STRIDE = 128
SAMPLE_REC = 0x255800
SAMPLE_DIR = 0xCD800
FAT_BASE, FAT_END = 0x80800, 0xA1000
AUDIO_BASE = 0x2B5800
CLUSTER = 9216
KEY_TABLE = 256
KEYS = 88
LOWEST_KEY = 21
UNUSED = 0xFFFF

# sample record loop modes (+36)
LOOP_FWD, LOOP_FWD_REL, LOOP_ONESHOT, LOOP_FWD_ONE, LOOP_ALT = 0, 1, 2, 3, 4

# LPF/BPF -> the model's 2-pole low/band pass. HPF (2) is left off on purpose:
# 6,482 partials use it, all static (no envelope, velocity or resonance) at
# cutoff 56..80 on strings, brass, flutes, organs - a rumble filter. Static LPFs
# sit at 104..127, which `cutoff_hz` puts at gentle darkening, but the same law
# would put these HPFs at 0.5-1.6 kHz and thin a solo violin out. Until the
# HPF's scale is known, no filter is closer to the original than a wrong one.
FILTER_TYPE = {0: 2, 1: 11}
LFO_SHAPE = {0: "sine", 1: "triangle", 2: "sawtooth", 3: "sawtooth", 4: "square", 5: "random"}


def _s8(b: int) -> int:
    return b - 256 if b > 127 else b


def _le24(d: bytes, o: int) -> int:
    return d[o] | d[o + 1] << 8 | d[o + 2] << 16


# ---- scales (estimates; see the module docstring) ---------------------------

def env_seconds(b: int) -> float:
    """Envelope time 0..127 -> seconds: 4 -> 12 ms, 10 -> 40 ms, 64 -> 2.7 s, 127 -> 20 s."""
    b = max(0, b)
    return 20.0 * (b / 127.0) ** 3 + 0.003 * b


def cutoff_hz(b: float) -> float:
    """Cutoff 0..127 -> Hz, 20 Hz..20 kHz on a log scale."""
    return 20.0 * 1000.0 ** (max(0.0, min(127.0, b)) / 127.0)


CENTS_PER_CUTOFF_STEP = 1200 * math.log2(1000.0) / 127.0


def lfo_hz(b: int) -> float:
    """LFO rate 0..127 -> Hz: the default 102 is 6.5 Hz."""
    return 0.1 + 9.9 * (b / 127.0) ** 2


def level_db(*levels: int) -> float:
    db = 0.0
    for lv in levels:
        if lv <= 0:
            return -96.0
        db += 20.0 * math.log10(lv / 127.0)
    return max(-96.0, db)


# ---- disc -------------------------------------------------------------------

def is_roland(path: Path) -> bool:
    """The `S770 MR25A` magic at offset 4. All 34 readable Roland discs carry
    it. mpc2emu's fallback heuristic (is_roland_image) also accepted an Akai
    disc (Kickin' Lunatic Beats 1), so it is not used."""
    if not path.is_file():
        return False
    with open(path, "rb") as f:
        f.seek(4)
        return f.read(10) == b"S770 MR25A"


def _audio_runs(fat, c0: int, start: int, count: int) -> list[tuple[int, int]]:
    """(byte offset, byte length) runs of a sample's clusters."""
    chain = [start]
    c = start
    while len(chain) < count and c < len(fat) and fat[c] < 0xFFF0:
        c = fat[c]
        chain.append(c)
    while len(chain) < count:            # chain cut short (16-bit cluster numbers
        chain.append(chain[-1] + 1)      # wrap at the end of a full disc): contiguous
    runs: list[list[int]] = []
    for c in chain:
        off = AUDIO_BASE + (c - c0) * CLUSTER
        if runs and runs[-1][0] + runs[-1][1] == off:
            runs[-1][1] += CLUSTER
        else:
            runs.append([off, CLUSTER])
    return [tuple(r) for r in runs]


def _partial_params(r: bytes) -> dict:
    return {
        "level": r[30], "pan": _s8(r[44]), "coarse": _s8(r[45]), "fine": _s8(r[46]),
        "filter": _s8(r[75]), "cutoff": r[76], "reso": r[77],
        "fl": [r[82], r[83], r[84], r[85]], "ft": list(r[86:90]), "fdepth": _s8(r[90]),
        "al": [0, r[100], r[101], r[102]], "at": list(r[103:107]),
        "lfo_wave": r[112], "lfo_rate": r[113], "lfo_delay": r[115],
        "lfo_pitch": _s8(r[118]), "lfo_filter": _s8(r[119]), "lfo_amp": _s8(r[120]),
        "sig": bytes(r[75:128]),
    }


@lru_cache(maxsize=4)
def read_disc(path: str) -> dict:
    """Samples (with their audio runs), partials (with parameters) and patches."""
    samples = read_roland_samples(path)
    partials = read_roland_partials(path)
    with open(path, "rb") as f:
        head = f.read(AUDIO_BASE)
    fat = struct.unpack(f"<{(FAT_END - FAT_BASE) // 2}H", head[FAT_BASE:FAT_END])
    c0 = 2       # cluster numbering starts at 2 on every disc, reserved or not
    for s in samples:
        i = s["index"]
        e = head[SAMPLE_DIR + 32 * i:SAMPLE_DIR + 32 * i + 32]
        start, count = struct.unpack("<2H", e[28:32])
        rec = head[SAMPLE_REC + 48 * i:SAMPLE_REC + 48 * i + 48]
        s["runs"] = _audio_runs(fat, c0, start, count or s["size"])
        s["end"] = max(_le24(rec, 25), _le24(rec, 33))
    for p in partials:
        o = PARTIAL_BASE + PARTIAL_STRIDE * p["index"]
        p["params"] = _partial_params(head[o:o + PARTIAL_STRIDE])
    n_patch = struct.unpack("<H", head[0x118:0x11A])[0]
    patches = []
    for i in range(n_patch):
        r = head[PATCH_BASE + PATCH_STRIDE * i:PATCH_BASE + PATCH_STRIDE * (i + 1)]
        if len(r) < PATCH_STRIDE:
            break
        name = r[:16].decode("latin1").rstrip("\x00 ").rstrip()
        table = struct.unpack(f"<{KEYS}H", r[KEY_TABLE:KEY_TABLE + 2 * KEYS])
        runs = []                      # (lo_key, hi_key, partial)
        for k, p in enumerate(table):
            if p == UNUSED or p >= len(partials):
                continue
            key = LOWEST_KEY + k
            if runs and runs[-1][2] == p and runs[-1][1] == key - 1:
                runs[-1] = (runs[-1][0], key, p)
            else:
                runs.append((key, key, p))
        patches.append({"index": i, "name": name, "runs": runs,
                        "level": r[17], "pan": _s8(r[18]),
                        "octave": _s8(r[24]), "transpose": _s8(r[25]), "fine": _s8(r[26])})
    return {"samples": samples, "partials": partials, "patches": patches}


def category(name: str) -> str:
    """'STR:Vl mut vb 1a' -> 'STR'; names without a prefix -> 'Misc'."""
    head, sep, _ = name.partition(":")
    return head.strip() if sep and 1 <= len(head.strip()) <= 4 else "Misc"


def playable(disc: dict, patch: dict) -> bool:
    """False for divider patches ('===:Keys Vol.I==') and empty ones."""
    if patch["name"].startswith("=") or not patch["runs"]:
        return False
    return any(disc["partials"][p]["zones"] for _lo, _hi, p in patch["runs"])


def patch_samples(disc: dict, patch: dict) -> set[int]:
    return {z["sample"] for _lo, _hi, p in patch["runs"]
            for z in disc["partials"][p]["zones"] if z["sample"] < len(disc["samples"])}


# ---- conversion -------------------------------------------------------------

def _adsr(levels: list[float], times: list[int], base: float):
    """Roland L0 -T1-> L1 -T2-> L2 -T3-> L3 as (peak, attack, decay, sustain)."""
    peak_i = max(range(4), key=lambda i: (levels[i], -i))
    peak = levels[peak_i]
    secs = [env_seconds(t) for t in times[:3]]
    attack, decay = sum(secs[:peak_i]), sum(secs[peak_i:3])
    sustain = (levels[3] - base) / (peak - base) if peak > base else 1.0
    return peak, attack, decay, max(0.0, min(1.0, sustain))


def _voice(pp: dict):
    """A VoiceLayer carrying one partial's envelopes, filter and LFO."""
    from models.common import Envelope, VoiceLayer
    v = VoiceLayer(zones=[])
    peak, a, d, s = _adsr(pp["al"], pp["at"], 0.0)
    v.amp_env = Envelope(attack=max(0.001, a), decay=max(0.001, d), sustain=s,
                         release=max(0.005, env_seconds(pp["at"][3])))
    v._amp_peak = peak
    if pp["filter"] in FILTER_TYPE:
        k = pp["fdepth"] / 63.0
        c = [max(0.0, min(127.0, pp["cutoff"] + k * lv)) for lv in pp["fl"]]
        base = min(c)
        top, fa, fd, fs = _adsr(c, pp["ft"], base)
        v.filter_type = FILTER_TYPE[pp["filter"]]
        v.filter_cutoff = cutoff_hz(base)
        v.filter_resonance = pp["reso"] / 127.0
        if top > base:
            v.filter_env = Envelope(attack=max(0.001, fa), decay=max(0.001, fd), sustain=fs,
                                    release=max(0.005, env_seconds(pp["ft"][3])))
            v.filter_env_cents = (top - base) * CENTS_PER_CUTOFF_STEP
    if pp["lfo_wave"] in LFO_SHAPE and (pp["lfo_pitch"] or pp["lfo_filter"] or pp["lfo_amp"]):
        v.lfo1_shape = LFO_SHAPE[pp["lfo_wave"]]
        v.lfo1_rate = lfo_hz(pp["lfo_rate"])
        v.lfo1_delay = min(20.0, 22.0 * (pp["lfo_delay"] / 127.0) ** 3)
        v.lfo1_to_pitch = min(1.0, 1200.0 * (pp["lfo_pitch"] / 63.0) ** 2 / 1593.0)
        v.lfo1_to_filter_cents = math.copysign(4800.0 * (pp["lfo_filter"] / 63.0) ** 2,
                                               pp["lfo_filter"] or 1)
        v.lfo1_to_volume = min(1.0, (pp["lfo_amp"] / 63.0) ** 2)
    return v


def _load(img, s: dict, sid: int, bank, taken: set[str]):
    from models.common import LoopType, SampleData
    from .extract import _unique
    pcm = b"".join(img.at(off, n) for off, n in s["runs"])
    frames = len(pcm) // 2
    start = s["start"] if 0 < s["start"] < frames else 0
    end = s["end"] + 1 if start < s["end"] < frames else frames
    pcm = pcm[2 * start:2 * end]
    frames = end - start
    ls, le = s["loop_start"] - start, s["loop_end"] - start
    mode = s["loop_mode"]
    looped = mode in (LOOP_FWD, LOOP_FWD_REL, LOOP_FWD_ONE, LOOP_ALT) and 0 <= ls < le < frames
    loop_type = (LoopType.NO_LOOP if not looped
                 else LoopType.ALTERNATING if mode == LOOP_ALT else LoopType.FORWARD)
    name = _unique(s["name"] or f"SMP {sid}", taken)
    root = s["root"] if 0 < s["root"] < 128 else 60
    bank.samples.append(SampleData(
        name=name, data=pcm, sample_rate=s["rate"], channels=1, bit_depth=16,
        loop_type=loop_type, loop_start=ls if looped else 0, loop_end=le if looped else 0,
        root_note=root))
    return name, root


def add_patches(path: Path, patches: list[dict], bank, taken: set[str], source: str,
                log: list[str]) -> int:
    """Append `patches` to `bank` as presets, loading the samples they use."""
    from models.common import Preset, ZoneMapping
    disc = read_disc(str(path))
    S, P = disc["samples"], disc["partials"]
    loaded: dict[tuple, tuple[str, int]] = getattr(bank, "_roland_loaded", {})
    bank._roland_loaded = loaded
    n = 0
    with RolandImage(str(path)) as img:
        for pt in patches:
            voices: dict[tuple, object] = {}       # (zone slot, partial parameters) -> voice
            for lo, hi, p in pt["runs"]:
                pp = P[p]["params"]
                for slot, z in enumerate(P[p]["zones"]):
                    sid = z["sample"]
                    if sid >= len(S):
                        log.append(f"{pt['name']}: partial {P[p]['name']} names sample {sid}, "
                                   f"not on the disc")
                        continue
                    if (str(path), sid) not in loaded:
                        loaded[(str(path), sid)] = _load(img, S[sid], sid, bank, taken)
                    name, root = loaded[(str(path), sid)]
                    v = voices.get((slot, pp["sig"]))
                    if v is None:
                        v = voices[(slot, pp["sig"])] = _voice(pp)
                    lo_v, hi_v = sorted((z["lo_vel"], z["hi_vel"]))
                    # Pitch key follow 0 (drums): the sample plays at its own pitch
                    # on every key, so each key is rooted on itself.
                    spans = ([(lo, hi, root)] if z["gate"]
                             else [(k, k, k) for k in range(lo, hi + 1)])
                    sh = 12 * pt["octave"]          # key K plays the table at K + sh
                    spans = [(max(0, a - sh), min(127, b - sh), r - sh) for a, b, r in spans
                             if b - sh >= 0 and a - sh <= 127]
                    cents = (z["fine"] * 100 / 64.0) + pp["fine"] + pt["fine"]
                    semis = z["coarse"] + pp["coarse"] + pt["transpose"]
                    pan = z["pan"] / 64.0 + pp["pan"] / 32.0 + pt["pan"] / 32.0
                    vol = level_db(z["level"], pp["level"], pt["level"], v._amp_peak)
                    for a, b, r in spans:
                        v.zones.append(ZoneMapping(
                            sample_name=name, lo_key=a, hi_key=b, lo_vel=lo_v, hi_vel=hi_v,
                            root_key=r, coarse_tune=semis + int(round(cents / 100)),
                            fine_tune=int(round(cents - 100 * round(cents / 100))),
                            pan=max(-1.0, min(1.0, pan)), volume=vol))
            if not voices:
                log.append(f"{pt['name']}: no zone has a sample, skipped")
                continue
            preset = Preset(name=pt["name"][:16], voices=list(voices.values()))
            preset.source = source
            bank.presets.append(preset)
            n += 1
    return n
