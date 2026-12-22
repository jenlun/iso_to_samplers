"""Roland S-50, S-550, S-330 and W-30 sound data: 720 KB floppies (.out) and
the L-CD1 library CD, read volume by volume.

LAYOUT. A floppy is 737,280 bytes. Bytes 4-7 name the machine ("S550",
"S330", "S-50"). 0x0000-0xFBFF is the system program (empty on a data
disk), then the sound data, which is also what a volume on the CD holds:

  +0x0000  16 patches of 256 bytes
  +0x1000  function parameters (256; the disk label at +0x33, 60 bytes)
  +0x1100  MIDI parameters (256)
  +0x1200  32 tones of 128 bytes
  +0x2200  tone list, 32 x 16 bytes
  +0x2400  wave bank A, then wave bank B: 18 segments of 12,288 samples each

Samples are 12-bit two's complement. On a floppy two samples share three
bytes: the first byte is the high 8 bits of the even sample, the second byte's
high nibble its low 4 bits, the third byte the high 8 bits of the odd sample,
the second byte's low nibble its low 4 bits. On the CD each sample is a 16-bit
little-endian word with the 12 bits at the top.

THE CD (L-CD1, "for S-550/S-330/S-50/W-30"). Sector 0 is a header; the
directory from 0x200 has 64-byte entries: title (32), code ("RSB5501#3", 16),
first 512-byte sector (BE32 at +48), sector count (BE32 at +52) and the
instrument group (+57) into the 42 32-byte group names at sector 0xF0
("Keyboard        Acoustic Piano  "). A volume is the sound data above with
16-bit waves, 1,746 sectors.

TONE (128 bytes), the fields used: name 0-7, orig/sub 10 (a sub tone plays
another tone's wave with its own settings), sampling frequency 11 (0 = 30
kHz, 1 = 15 kHz), original key 12 (MIDI), wave bank 13 (0 A, 1 B), segment
top 14, segment count 15, start/end/loop point 16/19/22 (BE24, samples from
the segment top; the end is one past the last sample, the loop runs from the
loop point to the end), loop mode 25 (0 forward, 1 alternate, 2 one shot,
3 reverse), LFO rate 28, delay 30, pitch depth 33, transpose 36 and fine tune
37 (signed; about 1 cent a step), TVF cutoff 38, resonance 39, key follow 40,
LFO depth 42, EG depth 43, EG polarity 44, TVF on 49, TVA sustain/end point
51/52, TVA level/rate x 8 from 53, level 71, pitch follow 105, TVF sustain/end
point 107/108, TVF level/rate x 8 from 109; TVA LFO depth 26.

PATCH (256 bytes): name 0-11, bend range 12, key mode 15 (0 normal, 1
velocity switch, 2 velocity crossfade, 3 velocity mix, 4 unison), velocity
threshold 16, 1st tone per key 17-125 and 2nd tone per key 126-234 (109 keys,
C0-C9 = MIDI 12-120; tone index 0-31), octave shift 236 (signed), output level
237, unison detune 239.

The offsets come from the S-550 owner's manual (MIDI implementation) and from
s550util (Peter Heitzer), checked against the disks: the decoded waves are
smooth, a CD volume's waves equal its floppy's sample for sample, loops join.

What is still estimated (no law is published): envelope rate -> time,
cutoff -> Hz, the LFO scales. Octave shift is taken to move the keys a tone
plays on and not the pitch: on the S-330 "3 Pianos" disk (shift -1) the
samples' original keys only fall at the top of their key ranges that way."""
from __future__ import annotations

import hashlib
import math
from functools import lru_cache
from pathlib import Path

import numpy as np

FLOPPY = 737_280
SOUND = 0xFC00              # sound data on a floppy
PARAMS = 0x2400             # patches, function, MIDI, tones, tone list
SEGMENT = 12_288            # samples
BANK = 18 * SEGMENT         # samples per wave bank
CD_MAGIC = b"* ROLAND S-550 *"
KEY0 = 12                   # the patch's first key slot is C0, MIDI 12
KEYS = 109


def _s8(b: int) -> int:
    return b - 256 if b > 127 else b


def _be24(b: bytes) -> int:
    return b[0] << 16 | b[1] << 8 | b[2]


# ---- containers ---------------------------------------------------------------

def is_floppy(data: bytes) -> bool:
    return len(data) == FLOPPY and any(_tone_ok(_tone(data[SOUND:SOUND + PARAMS], i))
                                       for i in range(32))


def is_cd(path: Path) -> bool:
    if not (path.is_file() and path.suffix.lower() == ".iso"):
        return False
    with open(path, "rb") as f:
        return f.read(16) == CD_MAGIC


class Volume:
    """One volume's sound data: parameters and two wave banks of 12-bit samples."""

    def __init__(self, params: bytes, waves: np.ndarray, machine: str = ""):
        self.params, self.machine = params, machine
        self.waves = waves          # int16, 2 * BANK samples, 12-bit values

    @classmethod
    def from_floppy(cls, data: bytes) -> "Volume":
        b = np.frombuffer(data[SOUND + PARAMS:], np.uint8).reshape(-1, 3).astype(np.int16)
        s = np.empty(2 * len(b), np.int16)
        s[0::2] = (b[:, 0] << 4) | (b[:, 1] >> 4)
        s[1::2] = (b[:, 2] << 4) | (b[:, 1] & 15)
        s = np.where(s >= 2048, s - 4096, s).astype(np.int16)
        return cls(data[SOUND:SOUND + PARAMS], s, data[4:8].decode("latin-1").strip("\0 "))

    @classmethod
    def from_cd(cls, path: str, sector: int, count: int) -> "Volume":
        with open(path, "rb") as f:
            f.seek(sector * 512)
            v = f.read(count * 512)
        w = np.frombuffer(v[PARAMS:PARAMS + 4 * BANK], "<i2") >> 4
        return cls(v[:PARAMS], w.astype(np.int16), "CD")

    def tone(self, i: int) -> bytes:
        return _tone(self.params, i)

    def wave(self, t: bytes) -> np.ndarray:
        """The tone's segments, as 12-bit values."""
        o = t[13] * BANK + t[14] * SEGMENT
        return self.waves[o:o + t[15] * SEGMENT]

    @property
    def label(self) -> str:
        return _name(self.params[0x1033:0x103F])


def _name(b: bytes) -> str:
    """A patch or tone name; S-50 disks pad and space names with NUL."""
    return " ".join(b.replace(b"\0", b" ").decode("latin-1").split())


def _tone(params: bytes, i: int) -> bytes:
    return params[0x1200 + 128 * i:0x1200 + 128 * (i + 1)]


def _tone_ok(t: bytes) -> bool:
    return t[13] in (0, 1) and t[15] > 0 and t[14] + t[15] <= 18


@lru_cache(maxsize=4)
def cd_directory(path: str) -> tuple[dict, ...]:
    """The CD's volumes: title, code, sector, count, group."""
    with open(path, "rb") as f:
        head = f.read(0xF0 * 512 + 42 * 32)
    groups = []
    for i in range(42):
        g = head[0xF0 * 512 + 32 * i:0xF0 * 512 + 32 * (i + 1)].decode("latin-1")
        a, b = g[:16].strip(), g[16:].strip()
        groups.append(b if b else a)
    out = []
    for o in range(0x200, 0xF0 * 512, 0x40):
        e = head[o:o + 0x40]
        if e[:4] == b"\xff\xff\xff\xff":
            break
        sector, count = int.from_bytes(e[48:52], "big"), int.from_bytes(e[52:56], "big")
        if not count:
            continue
        out.append({"title": " ".join(e[:32].decode("latin-1").split()),
                    "code": e[32:48].decode("latin-1").strip(), "sector": sector, "count": count,
                    "group": groups[e[57]] if e[57] < len(groups) else ""})
    return tuple(out)


# ---- what a volume holds --------------------------------------------------------

def playable_tones(v: Volume) -> list[int]:
    """Tones with a wave that is not silence."""
    out = []
    for i in range(32):
        t = v.tone(i)
        if not _tone_ok(t):
            continue
        s, e = _be24(t[16:19]), _be24(t[19:22])
        w = v.wave(t)
        e = min(e, len(w))
        if e - s > 8 and np.abs(w[s:e]).max() > 4:
            out.append(i)
    return out


def patches(v: Volume) -> list[dict]:
    """Patches that play at least one playable tone."""
    ok = set(playable_tones(v))
    out, seen = [], set()
    for p in range(16):
        r = v.params[256 * p:256 * (p + 1)]
        k1, k2 = list(r[0x11:0x11 + KEYS]), list(r[0x7E:0x7E + KEYS])
        if not ok & set(k1 + k2) or not all(32 <= c < 127 or c == 0 for c in r[:12]):
            continue                    # no tone, or not a patch (unwritten memory)
        if not any(r[:12]) and not any(k1 + k2):
            continue                    # an empty record
        maps = (bytes(k1), bytes(k2), r[15])
        if not _name(r[:12]) and maps in seen:
            continue                    # an unnamed default patch repeating another
        seen.add(maps)
        out.append({"name": _name(r[:12]) or f"Patch {p + 1}",
                    "bend": r[12], "mode": r[15], "threshold": r[16], "k1": k1, "k2": k2,
                    "octave": _s8(r[0xEC]), "level": r[0xED], "detune": _s8(r[0xEF])})
    return out


def wave_hashes(v: Volume) -> frozenset[str]:
    """The original tones' waves, for finding volumes another one repeats."""
    out = set()
    for i in playable_tones(v):
        t = v.tone(i)
        if t[10] == 0:
            w = v.wave(t)
            out.add(hashlib.md5(w[_be24(t[16:19]):_be24(t[19:22])].tobytes()).hexdigest())
    return frozenset(out)


def summary(v: Volume) -> dict:
    tones = playable_tones(v)
    pats = patches(v)
    used = {v.tone(i)[13:16] for i in tones}
    return {"programs": len(pats), "samples": len(tones),
            "size": sum(t[2] * SEGMENT * 2 for t in used), "waves": wave_hashes(v),
            "label": v.label, "machine": v.machine}


# ---- scales (estimates) ---------------------------------------------------------

def rate_seconds(rate: int, span: int = 127) -> float:
    """Envelope rate 1..127 over `span` levels -> seconds: 127 is 2 ms for the
    full range, 63 about 0.17 s, 1 about 12 s."""
    full = 0.002 * 2.0 ** ((127 - max(1, min(127, rate))) / 10.0)
    return full * abs(span) / 127.0


def cutoff_hz(b: float) -> float:
    """TVF cutoff 0..127 -> Hz, 20 Hz..20 kHz on a log scale."""
    return 20.0 * 1000.0 ** (max(0.0, min(127.0, b)) / 127.0)


CENTS_PER_CUTOFF_STEP = 1200 * math.log2(1000.0) / 127.0


def lfo_hz(b: int) -> float:
    return 0.1 + 9.9 * (b / 127.0) ** 2


def level_db(*levels: int) -> float:
    db = 0.0
    for lv in levels:
        if lv <= 0:
            return -96.0
        db += 20.0 * math.log10(lv / 127.0)
    return max(-96.0, db)


def _env(t: bytes, at: int, sus: int, end: int):
    """8-point level/rate envelope from byte `at` (level, rate pairs), sustain
    point and end point (1-based) -> (peak 0..1, attack, decay, sustain, release)."""
    pts = [(t[at + 2 * k], t[at + 2 * k + 1]) for k in range(8)]
    sus = max(1, min(8, sus or 1))
    end = max(sus, min(8, end or sus + 1))
    level, times, levels = 0, [], []
    for lv, rt in pts[:sus]:
        times.append(rate_seconds(rt, lv - level))
        levels.append(lv)
        level = lv
    peak_i = max(range(len(levels)), key=lambda i: (levels[i], -i))
    peak = levels[peak_i]
    attack, decay = sum(times[:peak_i + 1]), sum(times[peak_i + 1:])
    sustain = levels[-1] / peak if peak else 0.0
    release, lv0 = 0.0, levels[-1]
    for lv, rt in pts[sus:end]:
        release += rate_seconds(rt, lv - lv0)
        lv0 = lv
    if end == sus:
        release = rate_seconds(64, lv0)
    return peak / 127.0, attack, decay, sustain, release


def _voice(t: bytes):
    from models.common import Envelope, VoiceLayer
    v = VoiceLayer(zones=[])
    peak, a, d, s, r = _env(t, 0x35, t[0x33], t[0x34])
    v.amp_env = Envelope(attack=max(0.001, a), decay=max(0.001, d), sustain=s,
                         release=max(0.005, r))
    v._peak = peak
    if t[0x31]:                                      # TVF on
        v.filter_type = 3                            # 4-pole low-pass
        v.filter_cutoff = cutoff_hz(t[0x26])
        v.filter_resonance = t[0x27] / 127.0
        v.filter_keytrack = t[0x28] / 127.0
        fpeak, fa, fd, fs, fr = _env(t, 0x6D, t[0x6B], t[0x6C])
        top = min(127.0, t[0x26] + t[0x2B] * fpeak)
        if top > t[0x26] and t[0x2B]:
            v.filter_env = Envelope(attack=max(0.001, fa), decay=max(0.001, fd), sustain=fs,
                                    release=max(0.005, fr))
            v.filter_env_cents = (top - t[0x26]) * CENTS_PER_CUTOFF_STEP * \
                (-1 if t[0x2C] else 1)
    if t[0x21] or t[0x2A] or t[0x1A]:
        v.lfo1_shape = "sine"
        v.lfo1_rate = lfo_hz(t[0x1C])
        v.lfo1_delay = min(20.0, 10.0 * (t[0x1E] / 127.0) ** 3)
        v.lfo1_to_pitch = min(1.0, 200.0 * (t[0x21] / 127.0) ** 2 / 1593.0)
        v.lfo1_to_filter_cents = 4800.0 * (t[0x2A] / 127.0) ** 2
        v.lfo1_to_volume = min(1.0, (t[0x1A] / 127.0) ** 2)
    return v


# ---- conversion -----------------------------------------------------------------

RATES = (30_000, 15_000)


def add_volume(v: Volume, name: str, bank, log: list[str], source: str) -> int:
    """Append the volume's patches as presets, each tone's sample loaded once."""
    from models.common import LoopType, Preset, SampleData, ZoneMapping
    from .extract import _unique
    taken = {s.name for s in bank.samples}
    loaded: dict[bytes, tuple[str, int] | None] = {}
    ok = set(playable_tones(v))

    def sample(i: int):
        t = v.tone(i)
        key = t[11:26] + bytes([t[13]])
        if key in loaded:
            return loaded[key]
        w = v.wave(t)
        s, e, lp = _be24(t[16:19]), min(_be24(t[19:22]), len(w)), _be24(t[22:25])
        if not 0 <= s < e:
            log.append(f"{name}: tone {_name(t[:8])} has no wave, left out")
            loaded[key] = None
            return None
        pcm = (w[s:e].astype(np.int32) << 4).astype("<i2")
        mode = t[0x19]
        looped = mode in (0, 1) and s <= lp < e - 1
        if mode == 3:
            pcm = pcm[::-1].copy()
        sname = _unique(_name(t[:8]) or f"TONE {i}", taken)
        bank.samples.append(SampleData(
            name=sname, data=pcm.tobytes(), sample_rate=RATES[t[11] & 1], channels=1,
            bit_depth=16,
            loop_type=(LoopType.NO_LOOP if not looped else
                       LoopType.ALTERNATING if mode == 1 else LoopType.FORWARD),
            loop_start=lp - s if looped else 0, loop_end=e - 1 - s if looped else 0,
            root_note=t[12] if 0 < t[12] < 128 else 60))
        loaded[key] = (sname, t[12] if 0 < t[12] < 128 else 60)
        return loaded[key]

    n = 0
    for pt in patches(v):
        tables = [pt["k1"]]
        vel = [(0, 127)]
        if pt["mode"] == 1:                          # velocity switch
            th = max(1, min(127, pt["threshold"]))
            tables, vel = [pt["k1"], pt["k2"]], [(0, th - 1), (th, 127)]
        elif pt["mode"] in (2, 3):                   # crossfade / mix: both tones
            tables, vel = [pt["k1"], pt["k2"]], [(0, 127), (0, 127)]
        elif pt["mode"] == 4:                        # unison: the 1st tone twice
            tables, vel = [pt["k1"], pt["k1"]], [(0, 127), (0, 127)]
        voices: dict[tuple, object] = {}
        for layer, (table, (lo_v, hi_v)) in enumerate(zip(tables, vel)):
            runs: list[list[int]] = []
            for slot, tn in enumerate(table):
                if tn in ok and runs and runs[-1][2] == tn and runs[-1][1] == slot - 1:
                    runs[-1][1] = slot
                elif tn in ok:
                    runs.append([slot, slot, tn])
            for a, b, tn in runs:
                got = sample(tn)
                if got is None:
                    continue
                sname, root = got
                t = v.tone(tn)
                vk = (layer, t[0x19:0x80])
                vo = voices.get(vk)
                if vo is None:
                    vo = voices[vk] = _voice(t)
                # key K plays the table at K + 12 * octave: the zone moves, the
                # pitch stays with the key played
                lo = KEY0 + a - 12 * pt["octave"]
                hi = KEY0 + b - 12 * pt["octave"]
                if hi < 0 or lo > 127:
                    continue
                lo, hi = max(0, lo), min(127, hi)
                cents = _s8(t[0x25])
                if pt["mode"] == 4:
                    cents += pt["detune"] / 2 * (1 if layer else -1)
                semis = _s8(t[0x24])
                vol = level_db(t[0x47], pt["level"]) + 20 * math.log10(max(vo._peak, 1e-3))
                spans = ([(lo, hi, root)] if t[0x69]
                         else [(k, k, k) for k in range(lo, hi + 1)])   # pitch follow off
                for za, zb, zr in spans:
                    vo.zones.append(ZoneMapping(
                        sample_name=sname, lo_key=za, hi_key=zb, lo_vel=lo_v, hi_vel=hi_v,
                        root_key=zr, coarse_tune=semis + int(round(cents / 100)),
                        fine_tune=int(round(cents - 100 * round(cents / 100))),
                        volume=max(-96.0, vol)))
        layers = [vo for vo in voices.values() if vo.zones]
        if not layers:
            log.append(f"{name}: patch {pt['name']} plays no tone, skipped")
            continue
        p = Preset(name=pt["name"][:16], voices=layers)
        p.source = source
        bank.presets.append(p)
        n += 1
    if not n:
        log.append(f"{name}: no playable patch")
    return n
