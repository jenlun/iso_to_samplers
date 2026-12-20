"""E-mu Emulator II banks (.eii: one floppy's bank, 485,887 bytes).

No published layout; worked out from the library itself against EMXP's WAV
exports of the same banks and an S900 copy (docs/EMULATORII.md):

Samples: 8-bit differential codes at 27,778 Hz. Each byte is a step in
mu-law form (sign bit 7, segment bits 4-6, step bits 0-3: ((2q+33) << seg)
- 33), summed by a slightly leaky integrator (x = 0.98 x + step), as EMXP
decodes it. Addresses are in the Emulator II's memory: file offset = address
- 38,398.

Voices: 256-byte blocks from 0x500, each starting 04 03; the voice ID at
+0x23 (0x9B, 0x9C, ...), the name at +0xBA (12 characters), a flag byte at
+0xC6 (bit 2: loop on), then 3-byte little-endian start, length, loop start
and loop length at +0xC7.

Presets: after the voice blocks, records of [length] 00 01 04 ... name at
+11, key map from +37: runs of
  [0x80 if layer A | 0x40 if layer B | key count (6 bits)] [octave: 8 or 0]
  then [voice no.] [pitch index] [level] for each layer present,
until 61 keys are covered. A bank without records has its one preset in
the edit buffer at the start: voice IDs, pitch indexes and octave bytes per
key at 73, 134 and 500. Key 0 is MIDI 24 (C1). A key sounds
index - 16 semitones from the sample's own pitch, an octave lower when the
octave byte is 0."""
from __future__ import annotations

import struct
from functools import lru_cache
from pathlib import Path

import numpy as np

ADDR_BASE = 38398
RATE = 27778
VOICE_AT = 0x500
FIRST_KEY = 24
KEYS = 61
LEAK = 0.98
GAIN = 1.75


def _u24(b: bytes, o: int) -> int:
    return b[o] | b[o + 1] << 8 | b[o + 2] << 16


def _text(raw: bytes) -> str:
    return raw.decode("latin-1").replace("\0", " ").strip()


VOICE_TABLE = 718      # voice number n -> voice ID at data[VOICE_TABLE + n]


def _voice_list(data: bytes, voices: dict) -> list[int]:
    """Voice number -> voice ID (index n - 1). The edit buffer's preset header
    holds the bank's voice table after '50 04 01' at 716: number n is the ID
    at byte 718 + n. Numbers need not start at 1 (Hand Bells: 4 and 5) nor
    follow ID order (Barking Dogs: 9B 9C 9D A0 9E ...)."""
    table = list(data[VOICE_TABLE + 1:VOICE_TABLE + 256])
    return [v if v in voices else 0 for v in table]


def _run(order: list, k: int, count: int, octave: int, layers: list):
    """(lo key, hi key, [(voice id, root key)]) of `count` keys from key k."""
    down = 0 if octave else 12
    sounding = []
    for vno, index in layers:
        if 0 < vno <= len(order) and order[vno - 1]:
            # the key that plays the sample at its own pitch
            sounding.append((order[vno - 1], FIRST_KEY + k - (index - 16 - down)))
    return (FIRST_KEY + k, FIRST_KEY + k + count - 1, sounding)


@lru_cache(maxsize=4)
def read_bank(data: bytes) -> dict:
    """{'voices': {id: {...}}, 'presets': [{'name', 'runs': [(lo, hi, [(voice id, root)])]}]}."""
    voices, p = {}, VOICE_AT
    while data[p:p + 2] == b"\x04\x03" and p + 256 <= len(data):
        b = data[p:p + 256]
        voices[b[0x23]] = {"name": _text(b[0xBA:0xC6]), "flags": b[0xC6],
                           "start": _u24(b, 0xC7) - ADDR_BASE, "length": _u24(b, 0xCA),
                           "loop_start": _u24(b, 0xCD) - ADDR_BASE, "loop_length": _u24(b, 0xD0)}
        p += 256
    order = _voice_list(data, voices)
    presets = []
    while p < len(data) and data[p] and data[p + 2:p + 4] == b"\x01\x04":
        rec = data[p:p + data[p]]
        runs, k, q = [], 0, 37
        while k < KEYS and q + 2 <= len(rec):
            head, octave = rec[q], rec[q + 1]
            count = head & 0x3F
            q += 2
            layers = []
            for bit in (0x80, 0x40):            # layer A, layer B
                if head & bit:
                    if q + 3 > len(rec):
                        break
                    layers.append((rec[q], rec[q + 1]))
                    q += 3
            if not count:
                break
            runs.append(_run(order, k, count, octave, layers))
            k += count
        presets.append({"name": _text(rec[11:23]), "runs": runs})
        p += data[p]
    if not presets and len(data) > 0x300:
        # no preset records: the preset in the edit buffer at the start,
        # a voice ID, pitch index and octave byte per key
        vids, index, octave = data[73:134], data[134:195], data[500:561]
        runs = []
        for k in range(KEYS):
            vno = order.index(vids[k]) + 1 if vids[k] and vids[k] in order else 0
            runs.append(_run(order, k, 1, octave[k], [(vno, index[k])]))
        presets.append({"name": _text(data[692:704]) or "PRESET", "runs": runs})
    return {"voices": voices, "presets": presets}


def decode(data: bytes, start: int, length: int) -> np.ndarray:
    """A voice's sample as int16."""
    b = np.frombuffer(data, dtype=np.uint8, count=max(0, min(length, len(data) - start)),
                      offset=start).astype(np.int64)
    m = b & 0x7F
    step = ((2 * (m & 15) + 33) << (m >> 4)) - 33
    step = np.where(b & 0x80, -step, step).astype(np.float64)
    y = _one_pole(GAIN * step, LEAK)
    y = _one_pole(np.diff(y, prepend=0.0), 0.999)    # the integrator's DC drift, below 5 Hz
    return np.clip(np.round(y), -32768, 32767).astype("<i2")


def _one_pole(x: np.ndarray, a: float, block: int = 1024) -> np.ndarray:
    """y[n] = a y[n-1] + x[n], in closed form a block at a time."""
    y = np.empty_like(x)
    pw = a ** np.arange(block)
    inv = 1.0 / pw
    carry = 0.0
    for i in range(0, len(x), block):
        seg = x[i:i + block]
        n = len(seg)
        out = pw[:n] * np.cumsum(seg * inv[:n]) + carry * a * pw[:n]
        y[i:i + n] = out
        carry = out[-1]
    return y


def sample_bytes(data: bytes) -> int:
    """16-bit size of the samples the bank's presets use."""
    bank = read_bank(data)
    used = {v for pr in bank["presets"] for _lo, _hi, s in pr["runs"] for v, _r in s}
    return sum(bank["voices"][v]["length"] * 2 for v in used)


def add_bank(data: bytes, name: str, out_bank, log: list[str], source: str) -> int:
    """Append the bank's presets; each voice's sample is loaded once."""
    from models.common import Envelope, LoopType, Preset, SampleData, VoiceLayer, ZoneMapping
    from .extract import _unique
    bank = read_bank(data)
    taken = {s.name for s in out_bank.samples}
    loaded: dict[int, str | None] = {}

    def sample(vid: int):
        if vid not in loaded:
            v = bank["voices"][vid]
            if v["start"] < 0 or v["start"] + v["length"] > len(data) or v["length"] <= 0:
                log.append(f"{name}: voice {v['name']} lies outside the bank, left out")
                loaded[vid] = None
                return None
            pcm = decode(data, v["start"], v["length"])
            n = _unique(v["name"] or f"VOICE {vid:02X}", taken)
            lp = None
            ls = v["loop_start"] - v["start"]
            if v["flags"] & 0x04 and 0 <= ls < len(pcm) and v["loop_length"] > 1:
                lp = (ls, min(len(pcm) - 1, ls + v["loop_length"] - 1))
            out_bank.samples.append(SampleData(
                name=n, data=pcm.tobytes(), sample_rate=RATE, channels=1, bit_depth=16,
                loop_type=LoopType.FORWARD if lp else LoopType.NO_LOOP,
                loop_start=lp[0] if lp else 0, loop_end=lp[1] if lp else 0, root_note=60))
            loaded[vid] = n
        return loaded[vid]

    n = 0
    for pr in bank["presets"]:
        layers: list = [VoiceLayer(zones=[]), VoiceLayer(zones=[])]
        for lo, hi, sounding in pr["runs"]:
            for i, (vid, root) in enumerate(sounding):
                s = sample(vid)
                if s is None:
                    continue
                layers[i].zones.append(ZoneMapping(sample_name=s, lo_key=lo, hi_key=hi,
                                                   root_key=max(0, min(127, root))))
        layers = [ly for ly in layers if ly.zones]
        if not layers:
            continue
        for ly in layers:
            ly.amp_env = Envelope(0.0, 0.0, 1.0, 0.3)
        p = Preset(name=(pr["name"] or name)[:16], voices=layers)
        p.source = source
        out_bank.presets.append(p)
        n += 1
    if not n:
        log.append(f"{name}: no preset with a sample")
    return n


# The HxC copy of the library (EII_HXC_Backup/!Libraries/<category>/<bank>.hfe)
# sorts the same banks into 46 categories, finer than the archive's 18 folders.
CATEGORY_ROOT = "EII_HXC_Backup/!Libraries"


@lru_cache(maxsize=4)
def _categories(root: str) -> dict[str, str]:
    out = {}
    for f in Path(root).rglob("*"):
        if f.suffix.lower() == ".hfe" and f.parent != Path(root):
            out[f.stem.casefold()] = f.parent.name.replace("_", " ").title()
    return out


def category(stem: str, near: str) -> str | None:
    """The bank's category in the HxC copy, found in a folder above `near`."""
    for up in Path(near).parents:
        root = up / CATEGORY_ROOT
        if root.is_dir():
            return _categories(str(root)).get(stem.casefold())
    return None
