"""Akai S900/S950 samples and programs -> the common model.

Formats from akaiutil (akaiutil_file.h/.c, K. M. Indlekofer, GPL; the
layouts only):

Sample file: a 60-byte header, then 12-bit data. Header, little-endian:
  0x00 name[10]   0x10 u32 samples   0x14 u16 rate (Hz)
  0x16 u16 nominal pitch (1/16 semitone, 960 = C4)   0x18 s16 loudness
  0x1A play mode 'O' one-shot / 'L' loop / 'A' alternating
  0x1C u32 end   0x20 u32 start   0x24 u32 loop length
  0x2A type (0xFF velocity crossfade)   0x2B direction 'N' / 'R' (reversed)
Data, non-compressed: 3 * ceil(n/2) bytes in two halves (see _unpack12).
A compressed sample (directory osver != 0, S950) is delta-coded (_decompress).

Program file: a 38-byte header (keygroup count at 0x17), then 70-byte
keygroups: key high 0x00, key low 0x01, velocity switch 0x02 (0 = no soft
sample, 128 = no loud one), flags 0x12 (1 constant pitch, 2 velocity
crossfade, 8 one-shot), soft sample: name 0x18, tune 0x2A (s16, 1/16
semitone), loud sample: name 0x2E, tune 0x40, crossfade 50% point 0x26.
S900 programs carry no envelope or pan that is decoded."""
from __future__ import annotations

import re
import struct

import numpy as np

from .floppy import FloppyFile

KG_SIZE = 70
KG_START = 38
FIRST_KIT_KEY = 36          # C2: kits from programless disks start here
SINGLE_CYCLE_S = 0.05       # shorter than this and unlooped: a single-cycle waveform


def _name(raw: bytes) -> str:
    return raw.split(b"\0")[0].decode("latin-1").rstrip()


def _unpack12(buf: bytes, n: int) -> np.ndarray:
    """Non-compressed data: for the first half the high byte is byte 2i+1 and
    the low nibble the top of byte 2i; the second half takes its high byte
    from the last third and its low nibble from the bottom of byte 2i."""
    half = (n + 1) // 2
    s = np.frombuffer(buf[:3 * half].ljust(3 * half, b"\0"), dtype=np.uint8).astype(np.int32)
    lo = s[0:2 * half:2]
    a = (s[1:2 * half:2] << 4) | (lo >> 4)
    b = (s[2 * half:3 * half] << 4) | (lo & 0x0F)
    v = np.concatenate([a, b])[:n]
    return np.where(v >= 2048, v - 4096, v)


def _decompress(buf: bytes, n: int) -> np.ndarray:
    """Compressed data: 4-bit codes, MSB first. 0-3: repeat the increment 10
    (0) or code times; 4-15: ten samples, 10 sign bits then ten (16-code)-bit
    magnitudes added to the increment. Each sample adds the increment."""
    bits = np.unpackbits(np.frombuffer(buf, dtype=np.uint8))
    weights = 1 << np.arange(16)[::-1]

    def get(p: int, k: int) -> int:
        return int(bits[p:p + k] @ weights[16 - k:]) if k else 0

    out = np.zeros(n, dtype=np.int64)
    pos, w, val, inc = 0, 0, 0, 0
    while w < n and pos + 4 <= len(bits):
        code = get(pos, 4)
        pos += 4
        if code < 4:
            for _ in range(10 if code == 0 else code):
                if w >= n:
                    break
                val += inc
                out[w] = val
                w += 1
        else:
            k = 16 - code
            if pos + 10 * (1 + k) > len(bits):
                break
            for i in range(10):
                if w >= n:
                    break
                m = get(pos + 10 + i * k, k)
                inc += -m if bits[pos + i] else m
                val += inc
                out[w] = val
                w += 1
            pos += 10 * (1 + k)
    return ((out + 2048) % 4096) - 2048


def read_sample(f: FloppyFile) -> dict:
    """{'name', 'pcm' (int16), 'rate', 'root', 'cents', 'loop', 'oneshot'}."""
    h = f.data
    n, rate, pitch = struct.unpack_from("<IHH", h, 0x10)
    mode = chr(h[0x1A])
    end, start, llen = struct.unpack_from("<III", h, 0x1C)
    v = _decompress(h[60:], n) if f.osver else _unpack12(h[60:], n)
    if h[0x2B] == ord("R"):
        v = v[::-1]
    end = min(end or n, n)
    start = min(start, max(0, end - 1))
    v = v[start:end]
    loop = None
    if mode in "LA" and 0 < llen <= len(v):
        loop = (len(v) - llen, len(v) - 1)
    elif 0 < len(v) < SINGLE_CYCLE_S * (rate or 30000):
        # a few milliseconds without a loop is a single-cycle waveform
        # (the SQ-80, K1 and Prophet VS wave disks): it plays looped
        loop, mode = (0, len(v) - 1), "L"
    root = int(round(pitch / 16))
    return {"name": _name(h[:10]) or f.name, "pcm": (v.astype(np.int32) << 4).astype("<i2"),
            "rate": rate or 30000, "root": max(0, min(127, root)),
            # the sample sounds (pitch/16 - root) semitones sharp of its root
            "cents": int(round(-(pitch / 16 - root) * 100)),
            "loop": loop, "alternate": mode == "A", "oneshot": mode == "O",
            "dur": len(v) / (rate or 30000)}


def read_program(f: FloppyFile) -> dict:
    h = f.data
    kgs = []
    for i in range(h[0x17]):
        o = KG_START + i * KG_SIZE
        if o + KG_SIZE > len(h):
            break
        k = h[o:o + KG_SIZE]
        kgs.append({"hi": k[0], "lo": k[1], "vsw": k[2], "flags": k[0x12],
                    "xf50": k[0x26],
                    "soft": (_name(k[0x18:0x22]), struct.unpack_from("<h", k, 0x2A)[0]),
                    "loud": (_name(k[0x2E:0x38]), struct.unpack_from("<h", k, 0x40)[0])})
    return {"name": _name(h[:10]) or f.name, "keygroups": kgs}


# ---- to the model -------------------------------------------------------------

def _sample_data(s: dict, name: str):
    from models.common import LoopType, SampleData
    lp = s["loop"]
    return SampleData(
        name=name, data=s["pcm"].tobytes(), sample_rate=s["rate"], channels=1, bit_depth=16,
        loop_type=(LoopType.ALTERNATING if s["alternate"] else LoopType.FORWARD) if lp
        else LoopType.NO_LOOP,
        loop_start=lp[0] if lp else 0, loop_end=lp[1] if lp else 0,
        root_note=s["root"], fine_tune=max(-100, min(100, s["cents"])))


def _layer(oneshot_s: float | None):
    """The S900 plays at full level; a one-shot plays to its end."""
    from models.common import Envelope, VoiceLayer
    ly = VoiceLayer(zones=[])
    ly.amp_env = Envelope(0.0, 0.0, 1.0, min(20.0, max(0.05, oneshot_s)) if oneshot_s else 0.05)
    return ly


def s900_sample(f: FloppyFile, name: str):
    """(SampleData, info) of an S900 sample file."""
    s = read_sample(f)
    return _sample_data(s, name), s


def s1000_sample(f: FloppyFile, name: str):
    """(SampleData, info) of an S1000/S3000 sample file, read by mpc2emu."""
    from models.common import LoopType
    from parsers.akai_s3000_parser import parse_sample_bytes
    sd = parse_sample_bytes(f.data, fallback_name=f.name, s3000=f.type >= 0xF0)
    if sd is None:
        raise ValueError("unreadable sample")
    sd.name = name
    frames = len(sd.data) // (2 * sd.channels)
    pcm = np.frombuffer(sd.data, dtype="<i2")[::sd.channels]
    lp = (sd.loop_start, sd.loop_end) if sd.loop_type != LoopType.NO_LOOP else None
    return sd, {"root": sd.root_note, "cents": sd.fine_tune, "loop": lp, "oneshot": False,
                "dur": frames / max(1, sd.sample_rate), "pcm": pcm, "rate": sd.sample_rate}


class Loader:
    """Samples of a disk (and of the other disks of its set, for programs
    that span them) loaded into one bank once each. get(name) gives the
    bank's name for it and its info: root, cents, loop, oneshot, dur."""

    def __init__(self, bank, samples: dict[str, FloppyFile], taken: set[str], log: list[str],
                 reader=s900_sample):
        self.bank, self.samples, self.taken, self.log = bank, samples, taken, log
        self.reader = reader
        self.done: dict[str, tuple[str, dict] | None] = {}

    def get(self, name: str):
        key = name.strip().upper()
        if key not in self.done:
            f = self.samples.get(key)
            if f is None:
                self.done[key] = None
            else:
                from .extract import _unique
                n = _unique(f.name.strip() or "SAMPLE", self.taken)
                try:
                    sd, info = self.reader(f, n)
                except (ValueError, struct.error, IndexError) as ex:
                    self.taken.discard(n)
                    self.log.append(f"{f.name}: {ex}")
                    self.done[key] = None
                    return None
                self.bank.samples.append(sd)
                self.done[key] = (n, info)
        return self.done[key]


def program_preset(prog: dict, load: Loader, log: list[str]):
    """An S900 program: each keygroup's soft and loud sample split at the
    velocity switch (or the crossfade's 50% point)."""
    from models.common import Preset, ZoneMapping
    voices = {}
    missing = set()
    for kg in prog["keygroups"]:
        lo, hi = min(kg["lo"], kg["hi"]), max(kg["lo"], kg["hi"])
        split = kg["xf50"] if kg["flags"] & 2 and 0 < kg["xf50"] < 128 else kg["vsw"]
        parts = []
        if split > 0:
            parts.append(("soft", 0, min(127, split - 1)))
        if split < 128:
            parts.append(("loud", min(127, split), 127))
        for which, vlo, vhi in parts:
            name, tune = kg[which]
            if not name:
                continue
            got = load.get(name)
            if got is None:
                missing.add(name)
                continue
            sname, s = got
            one = kg["flags"] & 8 or s["oneshot"]
            dur = s["dur"] if one else None
            key = ("one" if one else "loop", round(dur or 0, 1))
            ly = voices.setdefault(key, _layer(dur))
            semis = int(round(tune / 16))
            fine = int(round((tune / 16 - semis) * 100))
            if kg["flags"] & 1:              # constant pitch: every key plays the sample as is
                spans = [(k, k, k) for k in range(lo, hi + 1)]
            else:
                spans = [(lo, hi, s["root"])]
            for a, b, r in spans:
                ly.zones.append(ZoneMapping(sample_name=sname, lo_key=a, hi_key=b, lo_vel=vlo,
                                            hi_vel=vhi, root_key=r, coarse_tune=semis,
                                            fine_tune=fine))
    if missing:
        log.append(f"{prog['name']}: {len(missing)} sample(s) not on the disk set: "
                   + ", ".join(sorted(missing)[:5]))
    layers = [ly for ly in voices.values() if ly.zones]
    return Preset(name=prog["name"][:16], voices=layers) if layers else None


PITCHED = 0.75           # YIN confidence of a clearly pitched sample (pitch.detect)
DRUM_WORDS = re.compile(r"kick|snare|hat|hh|cym|crash|ride|clap|tom|bd|sd|rim|perc|drum|conga|"
                        r"bongo|shaker|tamb|cowbell|loop|break|beat|fx|noise|hit", re.I)


def _pitch(s: dict) -> tuple[float, float]:
    if "pitch" not in s:
        from .pitch import detect
        s["pitch"] = detect(s["pcm"], s["rate"], s["loop"]) if "pcm" in s else (0.0, 0.0)
    return s["pitch"]


def auto_kind(samples: list[dict], names: list[str] | None = None) -> str:
    """How a disk without programs is played (the user's choice: automatic):
    'multi'    - the samples are a multisample: distinct root pitches in their
                 headers, spread across the keyboard by pitch;
    'chromatic'- mostly looped sounds, e.g. waveforms, on one pitch: one
                 chromatic program each;
    'multi-detected', 'chromatic-detected' - the headers carry no pitch (all
                 at the default) but the audio is clearly pitched: the same,
                 with each sample's pitch measured (pitch.detect);
    'kit'      - anything else (drums, effects, speech): one sample per key."""
    roots = [s["root"] * 100 - s["cents"] for s in samples]
    if len(samples) >= 2 and len(set(roots)) >= max(2, 0.6 * len(samples)):
        return "multi"
    if samples and sum(bool(s["loop"]) for s in samples) > 0.5 * len(samples):
        return "chromatic"
    drummy = names and sum(bool(DRUM_WORDS.search(n)) for n in names) > 0.5 * len(names)
    pitched = [s for s in samples if _pitch(s)[1] >= PITCHED]
    if samples and not drummy and len(pitched) >= 0.7 * len(samples):
        notes = {round(_pitch(s)[0]) for s in pitched}
        if len(samples) >= 2 and len(notes) >= max(2, 0.6 * len(samples)):
            return "multi-detected"
        return "chromatic-detected"
    return "kit"


def _detected_root(s: dict) -> tuple[int, int]:
    """(root key, cents to tune it by) from the measured pitch."""
    note = _pitch(s)[0]
    root = max(0, min(127, round(note)))
    return root, max(-50, min(50, int(round((root - note) * 100))))


def auto_presets(disk: str, files: list[FloppyFile], load: Loader) -> list:
    """Programs for a disk that has none."""
    from models.common import Preset, ZoneMapping
    got = [g for g in (load.get(f.name) for f in files) if g]
    if not got:
        return []
    kind = auto_kind([s for _n, s in got], [n for n, _s in got])
    title = re.sub(r"\s+", " ", disk).strip()[:16]
    detected = kind.endswith("-detected")
    tune = {n: _detected_root(s) if detected else (s["root"], 0) for n, s in got}
    if kind.startswith("multi"):
        by_root: dict[int, tuple[str, dict]] = {}
        for n, s in got:
            if detected and _pitch(s)[1] < PITCHED:
                continue
            by_root.setdefault(tune[n][0], (n, s))   # one sample per pitch; the first by disk order
        roots = sorted(by_root)
        ly = _layer(None if all(s["loop"] for _n, s in by_root.values()) else
                    max(s["dur"] for _n, s in by_root.values()))
        for i, r in enumerate(roots):
            lo = 0 if i == 0 else (roots[i - 1] + r) // 2 + 1
            hi = 127 if i == len(roots) - 1 else (r + roots[i + 1]) // 2
            n, s = by_root[r]
            ly.zones.append(ZoneMapping(sample_name=n, lo_key=lo, hi_key=hi, root_key=r,
                                        fine_tune=tune[n][1]))
        out = [Preset(name=title, voices=[ly])]
        rest = [(n, s) for n, s in got if (n, s) not in by_root.values()]
        if rest:
            out += _kit(f"{title[:12]} kit", rest)
        return out
    if kind.startswith("chromatic"):
        out = []
        for n, s in got:
            ly = _layer(None if s["loop"] else s["dur"])
            ly.zones.append(ZoneMapping(sample_name=n, lo_key=0, hi_key=127, root_key=tune[n][0],
                                        fine_tune=tune[n][1]))
            out.append(Preset(name=n[:16], voices=[ly]))
        return out
    return _kit(title, got)


def _kit(title: str, got: list) -> list:
    """One sample per key from C2 up, each at its own pitch."""
    from models.common import Preset, ZoneMapping
    ly_one, ly_loop = None, None
    for i, (n, s) in enumerate(got):
        key = FIRST_KIT_KEY + i
        if key > 127:
            break
        if s["loop"]:
            ly_loop = ly_loop or _layer(None)
            ly = ly_loop
        else:
            ly_one = ly_one or _layer(max(x["dur"] for _m, x in got))
            ly = ly_one
        # rooted on its own key, so it plays as recorded
        ly.zones.append(ZoneMapping(sample_name=n, lo_key=key, hi_key=key, root_key=key))
    return [Preset(name=title[:16], voices=[x for x in (ly_one, ly_loop) if x])]
