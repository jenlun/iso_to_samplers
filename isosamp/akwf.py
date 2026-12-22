"""Single-cycle waveforms (the Adventure Kid Waveforms, AKWF) as playable
presets: one preset per waveform, a starting point for a new sound.

A collection is a folder of category folders of WAVs, each WAV one cycle
(AKWF: 600 frames at 44.1 kHz, 73.5 Hz, D2 + 2 cents). Each folder is a
category: an E-mu bank (two when it is large) and an Akai folder.

**Across the keyboard.** One cycle played over the whole keyboard aliases at
the top and asks the sampler for more upward pitch than it may have. So each
waveform becomes eight band-limited copies, one per octave zone, each played
at most an octave above its root (the last, up to key 127, a little more):

  keys 0-38     the full waveform (every harmonic), root D2
  keys 39-50    harmonics up to 150, root D2
  keys 51-62    up to 75, 2 cycles in the loop, root D3
  ...           each octave: half the harmonics, twice the cycles
  keys 99-110   up to 4 harmonics, 32 cycles, root D7
  keys 111-127  the fundamental alone, 64 cycles, root D8

A copy is made exactly with the FFT: harmonic h of the cycle goes to bin h*c
of a 600-frame loop holding c cycles, and harmonics that would pass the
Nyquist frequency at the zone's top key are left out. Every copy is a
600-frame loop with a few frames of itself on either side (PRE, POST), and
all are scaled together so the zones match in level.

**The starting patch** depends on the category (PROFILE): plucked, bass,
pad, organ, wind or synth. Each has an amp envelope, a 4-pole low-pass filter
with its own envelope, and on the E6400 also velocity and key tracking to the
filter and vibrato on the mod wheel. The S6000 gets the envelopes and filter
(its program has no LFO or velocity-to-filter here)."""
from __future__ import annotations

import re
import wave
from functools import lru_cache
from pathlib import Path

import numpy as np

CYCLE = 600            # frames in every copy
BASE_KEY = 38          # D2: one 600-frame cycle at 44.1 kHz is 73.5 Hz
TUNE = -2              # cents: 73.5 Hz is D2 + 1.98 cents
LEVELS = 8             # full band, then seven octave zones (the last runs to key 127)
PEAK = 0.89
# Frames around the loop. A sample that ends at its loop end makes the E6400's
# interpolator read past it at every wrap (the bytes after the sample), which
# is a burst of noise on every cycle. A bank not made by mpc2emu pads too: an AKWF
# bank has 4 frames before the loop and 9 after. Here they are the cycle
# itself, so whatever the interpolator reads around the loop is the waveform.
PRE, POST = 4, 16

# Category folder (after "AKWF_") -> display name; the numbered folders are
# AKWF's unsorted waves, "Mixed 01" ... "Mixed 20".
NAMES = {
    "aguitar": "Acoustic Guitar", "altosax": "Alto Sax", "birds": "Birds",
    "bitreduced": "Bit Reduced", "bw_blended": "Blended", "bw_perfectwaves": "Perfect Waves",
    "bw_saw": "Saw", "bw_sawbright": "Saw Bright", "bw_sawgap": "Saw Gap",
    "bw_sawrounded": "Saw Rounded", "bw_sin": "Sine", "bw_squ": "Square",
    "bw_squrounded": "Square Rounded", "bw_tri": "Triangle", "c604": "C604", "cello": "Cello",
    "clarinett": "Clarinet", "clavinet": "Clavinet", "dbass": "DBass", "distorted": "Distorted",
    "ebass": "Electric Bass", "eguitar": "Electric Guitar", "eorgan": "Organ",
    "epiano": "Electric Piano", "flute": "Flute", "fmsynth": "FM Synth", "granular": "Granular",
    "hdrawn": "Hand Drawn", "hvoice": "Human Voice", "linear": "Linear", "oboe": "Oboe",
    "oscchip": "Osc Chip", "overtone": "Overtone", "piano": "Piano", "pluckalgo": "Pluck Algo",
    "raw": "Raw", "sinharm": "Sine Harmonics", "snippets": "Snippets", "stereo": "Stereo",
    "stringbox": "String Box", "symetric": "Symmetric", "theremin": "Theremin",
    "vgame": "Video Game", "vgamebasic": "Video Game Basic", "violin": "Violin",
}

# The basic waves first, then the rest alphabetically, the unsorted last.
FIRST = ["bw_perfectwaves", "bw_sin", "bw_tri", "bw_saw", "bw_sawbright", "bw_sawgap",
         "bw_sawrounded", "bw_squ", "bw_squrounded", "bw_blended"]

PROFILE_OF = {
    **dict.fromkeys(["aguitar", "eguitar", "piano", "epiano", "clavinet", "pluckalgo"], "pluck"),
    **dict.fromkeys(["dbass", "ebass"], "bass"),
    **dict.fromkeys(["stringbox", "violin", "cello", "hvoice", "granular", "stereo", "overtone"],
                    "pad"),
    **dict.fromkeys(["eorgan", "sinharm"], "organ"),
    **dict.fromkeys(["flute", "oboe", "clarinett", "altosax", "theremin"], "wind"),
}

# amp (A, D, S, R), filter cutoff Hz, resonance 0-1, filter env (A, D, S, R),
# filter env depth (cents), velocity -> filter (cents), key tracking (oct/oct),
# vibrato depth (cents at full mod wheel; "auto": half of it without the wheel,
# after a delay). EOS cords move pitch in steps of about 12.5 cents, so less
# than 25 is lost.
PROFILES = {
    "synth": dict(amp=(0.005, 0.8, 0.8, 0.3), cutoff=1500, res=0.15,
                  fenv=(0.005, 0.7, 0.35, 0.35), depth=4200, vel=1200, key=0.5, vib=25),
    "pluck": dict(amp=(0.002, 1.8, 0.0, 0.5), cutoff=900, res=0.1,
                  fenv=(0.001, 0.5, 0.15, 0.4), depth=4800, vel=1800, key=0.6, vib=25),
    "bass": dict(amp=(0.002, 0.6, 0.7, 0.12), cutoff=300, res=0.25,
                 fenv=(0.002, 0.35, 0.2, 0.15), depth=4800, vel=1500, key=0.3, vib=25),
    "pad": dict(amp=(0.35, 1.5, 0.85, 1.2), cutoff=1200, res=0.1,
                fenv=(0.6, 1.5, 0.6, 1.2), depth=2400, vel=600, key=0.5, vib=25),
    "organ": dict(amp=(0.002, 0.1, 1.0, 0.06), cutoff=8000, res=0.0,
                  fenv=(0.0, 0.3, 1.0, 0.0), depth=0, vel=0, key=0.0, vib=25),
    "wind": dict(amp=(0.04, 0.4, 0.9, 0.2), cutoff=1800, res=0.1,
                 fenv=(0.04, 0.5, 0.6, 0.25), depth=1800, vel=1800, key=0.5, vib=50,
                 auto=True),
}

PROFILE_TEXT = {
    "synth": "Synth: quick attack, filter envelope sweeps down to a medium sustain",
    "pluck": "Plucked: no sustain, the filter closes as the note decays",
    "bass": "Bass: short and punchy, a low filter opened by a fast envelope",
    "pad": "Pad: slow attack and release, the filter opens slowly",
    "organ": "Organ: on/off envelope, filter open, no filter envelope",
    "wind": "Wind: soft attack, breath-like filter, some vibrato without the wheel",
}


def _folder_key(folder: str) -> str:
    return re.sub(r"^AKWF_", "", folder, flags=re.I).lower()


def category(folder: str) -> str:
    k = _folder_key(folder)
    if k.isdigit():
        return f"Mixed {int(k):02d}"
    return NAMES.get(k, k.replace("_", " ").title())


def profile(folder: str) -> str:
    return PROFILE_OF.get(_folder_key(folder), "synth")


def _order(folder: str) -> tuple:
    k = _folder_key(folder)
    if k in FIRST:
        return (0, FIRST.index(k), "")
    return (2, 0, k) if k.isdigit() else (1, 0, category(folder).casefold())


def preset_name(stem: str) -> str:
    """'AKWF_saw_0001' -> 'Saw 0001'; 'AKWF_0001' -> 'Wave 0001'."""
    s = re.sub(r"^AKWF_", "", stem, flags=re.I).replace("_", " ").strip()
    s = "Wave " + s if s[:1].isdigit() else s[:1].upper() + s[1:]
    return s[:16]


def _frames(path: Path) -> int:
    try:
        with wave.open(str(path)) as w:
            return w.getnframes()
    except (wave.Error, EOFError, OSError):
        return 0


def is_collection(path: Path) -> bool:
    """A folder of single-cycle WAVs: no programs or banks, and its WAVs a
    few thousand frames at most."""
    if not path.is_dir():
        return False
    wavs = []
    for p in path.rglob("*"):
        s = p.suffix.lower()
        if s in (".akp", ".exb", ".e4b"):
            return False
        if s == ".wav" and not p.name.startswith("."):
            wavs.append(p)
            if len(wavs) >= 8:
                break
    return bool(wavs) and all(0 < _frames(p) <= 4096 for p in wavs)


@lru_cache(maxsize=4)
def index(path: str) -> tuple[tuple[str, str], ...]:
    """(category folder, path of the WAV inside the collection), in category order."""
    root = Path(path)
    out = []
    for p in root.rglob("*.wav"):
        if p.name.startswith("."):
            continue
        rel = p.relative_to(root).as_posix()
        out.append((rel.split("/")[0] if "/" in rel else "", rel))
    return tuple(sorted(out, key=lambda t: (_order(t[0]), t[1].casefold())))


def units(disc) -> list:
    from .catalog import Unit
    out = []
    for folder, rel in index(str(disc.path)):
        stem = rel.rsplit("/", 1)[-1].rsplit(".", 1)[0]
        group = category(folder) if folder else disc.short
        ch = channels(disc.path / rel)
        out.append(Unit(f"{group}/{stem}", preset_name(stem), "wave",
                        LEVELS * CYCLE * 2 * ch, (str(disc.path), rel, folder), group=group,
                        n_presets=1, n_samples=LEVELS))
    return out


def channels(path: Path) -> int:
    with wave.open(str(path)) as w:
        return w.getnchannels()


def read_cycle(path: Path) -> tuple[np.ndarray, int]:
    """(float array frames x channels, sample rate)."""
    with wave.open(str(path)) as w:
        ch, width, rate, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        raw = w.readframes(n)
    if width == 2:
        x = np.frombuffer(raw, "<i2").astype(np.float64) / 32768
    elif width == 1:
        x = (np.frombuffer(raw, np.uint8).astype(np.float64) - 128) / 128
    elif width == 3:
        b = np.frombuffer(raw, np.uint8).reshape(-1, 3).astype(np.int32)
        v = b[:, 0] | b[:, 1] << 8 | b[:, 2] << 16
        x = np.where(v & 0x800000, v - (1 << 24), v).astype(np.float64) / 2**23
    else:
        x = np.frombuffer(raw, "<i4").astype(np.float64) / 2**31
    return x.reshape(-1, ch), rate


def levels(cycle: np.ndarray) -> list[np.ndarray]:
    """The LEVELS band-limited copies, CYCLE frames each (frames x channels),
    scaled together to PEAK. The input is resampled to CYCLE frames first
    (exact for one period) and its DC removed."""
    X = np.fft.rfft(cycle, axis=0)
    n = len(cycle)
    half = CYCLE // 2
    H = np.zeros((half + 1, cycle.shape[1]), dtype=complex)
    m = min(half, n // 2 + 1)
    H[:m] = X[:m] * (CYCLE / n)
    H[0] = 0
    H[half] = 0
    out = []
    for j, (_lo, hi, root) in enumerate(zones()):
        c = 1 if j == 0 else 2 ** (j - 1)
        # the highest harmonic still under Nyquist at the zone's top key
        hmax = half - 1 if j == 0 else max(1, int(half / (c * 2 ** ((hi - root) / 12)) + 1e-9))
        Y = np.zeros_like(H)
        Y[np.arange(1, hmax + 1) * c] = H[1:hmax + 1]
        out.append(np.fft.irfft(Y, CYCLE, axis=0))
    peak = max(float(np.abs(y).max()) for y in out) or 1.0
    return [y * (PEAK / peak) for y in out]


def padded(y: np.ndarray) -> np.ndarray:
    """The loop with PRE frames of its end before it and POST of its start after."""
    return np.concatenate([y[-PRE:], y, y[:POST]])


def zones() -> list[tuple[int, int, int]]:
    """(lo key, hi key, root key) of each level."""
    z = [(0, BASE_KEY, BASE_KEY)]
    for j in range(1, LEVELS):
        root = BASE_KEY + 12 * (j - 1)
        z.append((root + 1 if j > 1 else BASE_KEY + 1,
                  127 if j == LEVELS - 1 else root + 12, root))
    return z


def voice_for(prof: str, zone_list):
    from models.common import Envelope, LFO_PITCH_FULL_CENTS, VoiceLayer
    p = PROFILES[prof]
    v = VoiceLayer(zones=zone_list)
    v.amp_env = Envelope(*p["amp"])
    v.filter_type = 3                     # 4-pole low-pass
    v.filter_cutoff = float(p["cutoff"])
    v.filter_resonance = p["res"]
    v.filter_env = Envelope(*p["fenv"])
    v.filter_env_cents = float(p["depth"])
    v.velocity_to_filter_cents = float(p["vel"])
    v.filter_keytrack = p["key"]
    v.lfo1_shape, v.lfo1_rate = "triangle", 5.2
    v.lfo1_to_pitch = p["vib"] / LFO_PITCH_FULL_CENTS
    v.wheel_to_lfo = 0.5 if p.get("auto") else 1.0
    if p.get("auto"):
        v.lfo1_delay = 0.35
    return v


def add_wave(ref: tuple[str, str, str], bank, log: list[str], source: str) -> int:
    from models.common import LoopType, Preset, SampleData, ZoneMapping
    from .extract import _unique
    path, rel, folder = ref
    try:
        cycle, _rate = read_cycle(Path(path) / rel)
    except (wave.Error, EOFError, OSError, ValueError) as ex:
        log.append(f"{rel}: unreadable WAV ({ex})")
        return 0
    if len(cycle) < 8:
        log.append(f"{rel}: too short for a cycle")
        return 0
    stem = rel.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    name = preset_name(stem)
    taken = {s.name for s in bank.samples}
    zl = []
    for k, (y, (lo, hi, root)) in enumerate(zip(levels(cycle), zones())):
        pcm = np.clip(np.round(padded(y) * 32767), -32768, 32767).astype("<i2")
        sn = _unique(f"{name[:13]} {k}", taken)
        bank.samples.append(SampleData(
            name=sn, data=pcm.tobytes(), sample_rate=44100, channels=pcm.shape[1], bit_depth=16,
            loop_type=LoopType.FORWARD, loop_start=PRE, loop_end=PRE + CYCLE - 1, root_note=root))
        zl.append(ZoneMapping(sample_name=sn, lo_key=lo, hi_key=hi, root_key=root, fine_tune=TUNE))
    p = Preset(name=name, voices=[voice_for(profile(folder), zl)])
    p.source = source
    bank.presets.append(p)
    return 1


def thumbnail(path: Path, width: int = 120, height: int = 40, points: int = 120) -> list[str]:
    """SVG polyline points of the cycle: one line, two for a stereo wave."""
    x, _ = read_cycle(path)
    peak = float(np.abs(x).max()) or 1.0
    idx = np.linspace(0, len(x) - 1, points).astype(int)
    lines = []
    for ch in range(min(2, x.shape[1])):
        y = x[idx, ch] / peak
        pts = " ".join(f"{i * width / (points - 1):.1f},{height / 2 - v * (height / 2 - 2):.1f}"
                       for i, v in enumerate(y))
        lines.append(pts)
    return lines
