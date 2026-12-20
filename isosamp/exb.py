"""E-mu Emulator X banks (.exb with a SamplePool folder of .ebl samples).

The layout is from ConvertWithMoss (documentation/design/EMULATORX_FORMAT.md
and format/emu/emulatorx/, LGPL): an IFF-like FORM E5B0 whose TOC2 lists the
presets (E5P1) and the samples (E5SL: a sample file SamplePool/<bank>SL<nnn>.ebl;
EXSL: a sample in one pool file SamplePool/<bank>.ebl). A preset is a list of
voices (E5V1), each with a key and velocity window, oscillator, amplifier,
filter, three envelopes, two LFOs, 36 modulation cords and a zone list.

The Emulator X is the E4's engine in software: the same filter types, the
same 57 Hz..20 kHz cutoff scale, the same cord sources and destinations. So
the depths go through mpc2emu's E4 laws (cord amount -> cents through the
voice's own corner, velocity -> volume in dB), as its E4B reader does.

This module reads the banks and converts for the S6000 (the model's ADSR,
one filter, LFO depths); exb_e4 writes native EOS voices for the E6400.
See docs/EMULATORX.md."""
from __future__ import annotations

import struct
from functools import lru_cache
from pathlib import Path

import numpy as np

from . import env  # noqa: F401

TOC_ENTRY = 78
CHUNK_OVERHEAD = 10          # tag, size, 2-byte index in front of a TOC'd chunk
NAME_LEN = 64

# E5Fl filter type -> MPC filter enum of the model
FILTER_TYPE = {0: 3, 1: 2, 2: 4,          # low-pass 4/2/6-pole
               8: 7, 9: 8,                # high-pass 2/4-pole
               16: 11, 17: 12}            # band-pass 2/4-pole
CUTOFF_MIN_HZ, CUTOFF_MAX_HZ = 57.0, 20000.0
MIN_STATIC_CUTOFF = 0.05     # below this with an unconvertible cord: leave the filter out

# cord sources and destinations (the EOS numbering)
SRC_KEY, SRC_KEY_C = 0x08, 0x09
SRC_VEL = {0x0A: "Vel+", 0x0B: "Vel~", 0x0C: "Vel<"}
SRC_MIDI_A = 0x14
# Controllers A..P in E5IC order, as EOS numbers its sources (in banks of
# eight: A B at 0x14, C..H at 0x20, I..P at 0x28, which EOS does not have).
# ConvertWithMoss reads 0x14..0x23 as A..P; 0x16/0x17 are the foot switches
# (0x16 -> 0x08 FtSw1 -> KeySust is in 338,000 voices).
CTRL_SRC = [0x14, 0x15, 0x20, 0x21, 0x22, 0x23, 0x24, 0x25] + list(range(0x28, 0x30))
SRC_FENV = (0x50, 0x51)
SRC_LFO1, SRC_LFO2 = (0x60, 0x61), (0x68, 0x69)
DST_PITCH, DST_CUTOFF, DST_RES, DST_VOL = 0x30, 0x38, 0x39, 0x40
KEY_TRACK_FULL = 0.713       # octaves of cutoff per octave of key at +100% from key +

LFO_SHAPE = {0x00: "triangle", 0x01: "sine", 0x02: "sawtooth", 0x03: "square",
             0x0F: "hemiquaver", 0xFF: "random"}

# Envelope times: a 0..1 position on a 256-entry table (ConvertWithMoss,
# EmulatorXEnvelopeTime, from EmulatorX.exe): 128 E-mu times, then semitone steps.
_TIMES = [
    0.000, 0.012, 0.024, 0.036, 0.048, 0.054, 0.060, 0.066, 0.072, 0.078, 0.084, 0.090,
    0.108, 0.114, 0.126, 0.132, 0.138, 0.150, 0.168, 0.174, 0.192, 0.198, 0.216, 0.228,
    0.246, 0.258, 0.282, 0.294, 0.318, 0.336, 0.360, 0.384, 0.408, 0.432, 0.456, 0.486,
    0.516, 0.552, 0.582, 0.618, 0.654, 0.696, 0.738, 0.786, 0.834, 0.876, 0.930, 0.984,
    1.044, 1.104, 1.170, 1.236, 1.314, 1.392, 1.470, 1.560, 1.650, 1.740, 1.842, 1.950,
    2.064, 2.184, 2.310, 2.442, 2.586, 2.730, 2.892, 3.060, 3.234, 3.420, 3.618, 3.822,
    4.044, 4.278, 4.518, 4.776, 5.052, 5.340, 5.646, 5.970, 6.318, 6.672, 7.056, 7.464,
    7.896, 8.346, 8.826, 9.336, 9.870, 10.446, 11.058, 11.700, 12.384, 13.110, 13.878,
    14.694, 15.564, 16.494, 17.484, 18.534, 19.656, 20.856, 22.134, 23.508, 24.972,
    26.544, 28.242, 30.060, 32.022, 34.146, 36.438, 38.934, 41.646, 44.604, 47.844,
    51.408, 55.344, 59.700, 64.566, 70.032, 76.224, 83.280, 91.404, 100.872, 112.092,
    125.652, 142.362, 163.600]
_TABLE = _TIMES + [_TIMES[-1] * 2 ** ((i - 127) / 12) for i in range(128, 256)]
_LOW_RATES = (2 / 3, 0.7, 0.75, 0.8, 5 / 6, 0.9)
_RATE_RATIOS = (1.0, 25 / 24, 1.125, 1.2, 1.25, 4 / 3, 1.4, 1.5, 1.6, 5 / 3, 1.8, 1.875)


def env_seconds(pos: float, level_change: float) -> float:
    p = max(0.0, min(1.0, pos)) * 255
    i = min(int(p), 254)
    return (_TABLE[i] + (p - i) * (_TABLE[i + 1] - _TABLE[i])) * level_change


def _beats(rate: int) -> float:
    if rate < 7:
        return _LOW_RATES[rate - 1] / 16
    s = rate - 7
    return _RATE_RATIOS[s % 12] * 2 ** (s // 12) / 16


def tempo_seconds(pos: float, bpm: float = 120.0) -> float:
    p = max(0.0, min(1.0, pos)) * 127
    r = min(int(p), 126)
    f = p - r
    b = f * _beats(1) if r == 0 else 1 / (1 / _beats(r) + f * (1 / _beats(r + 1) - 1 / _beats(r)))
    return b * 60 / bpm


# ---- chunks -----------------------------------------------------------------

class Chunk:
    __slots__ = ("tag", "data", "off", "size")

    def __init__(self, tag: bytes, data: bytes, off: int, size: int):
        self.tag, self.data, self.off, self.size = tag, data, off, size

    def children(self) -> list["Chunk"]:
        skip = 4 if self.tag == b"LIST" else 0
        return parse(self.data, self.off + skip, self.size - skip)

    def child(self, tag: bytes) -> "Chunk | None":
        return next((c for c in self.children() if c.tag == tag), None)

    def list(self, kind: bytes) -> "Chunk | None":
        return next((c for c in self.children() if c.tag == b"LIST" and c.size >= 4
                     and self.data[c.off:c.off + 4] == kind), None)

    def u8(self, p: int) -> int:
        return self.data[self.off + p] if 0 <= p < self.size else 0

    def s8(self, p: int) -> int:
        v = self.u8(p)
        return v - 256 if v > 127 else v

    def u16(self, p: int) -> int:
        return struct.unpack_from(">H", self.data, self.off + p)[0] if p + 2 <= self.size else 0

    def f32(self, p: int) -> float:
        return struct.unpack_from(">f", self.data, self.off + p)[0] if p + 4 <= self.size else 0.0


def parse(data: bytes, off: int, length: int) -> list[Chunk]:
    """Nested chunks: tag(4) size(4) payload. One that runs past its parent is
    cut there (the ZERO-G banks' voice lists claim 92 bytes too many)."""
    out, end, p = [], min(off + length, len(data)), off
    while p + 8 <= end:
        size = struct.unpack_from(">I", data, p + 4)[0]
        avail = min(size, end - p - 8)
        out.append(Chunk(data[p:p + 4], data, p + 8, avail))
        p += 8 + avail
    return out


def _name(data: bytes, off: int) -> str:
    raw = data[off:off + NAME_LEN]
    s = raw[:len(raw) // 2 * 2].decode("utf-16-le", "replace")
    return s.split("\0", 1)[0].strip()


def _toc(data: bytes, partial: bool = False) -> list[tuple[bytes, int, int, int, str]]:
    """(tag, payload size, payload offset, index, name) per table entry.
    partial: data is only the start of the file; keep entries that run past it."""
    if data[:4] != b"FORM" or data[8:12] != b"E5B0":
        raise ValueError("not an Emulator X file")
    p = 12
    while p + 8 <= len(data):
        size = struct.unpack_from(">I", data, p + 4)[0]
        if data[p:p + 4] == b"TOC2":
            out = []
            for q in range(p + 8, p + 8 + size - TOC_ENTRY + 1, TOC_ENTRY):
                tag = data[q:q + 4]
                sz, off = struct.unpack_from(">II", data, q + 4)
                idx = struct.unpack_from(">H", data, q + 12)[0]
                if partial or off + CHUNK_OVERHEAD + sz <= len(data):
                    out.append((tag, sz, off + CHUNK_OVERHEAD, idx, _name(data, q + 14)))
            return out
        p += 8 + size
    raise ValueError("no TOC2")


# ---- banks ------------------------------------------------------------------

def bank_files(path: str) -> list[str]:
    """The .exb banks of a product (a folder, .zip or .7z), as paths inside it."""
    from .store import open_store
    return sorted((n for n in open_store(path).names if n.lower().endswith(".exb")),
                  key=str.casefold)


def is_exb(path: Path) -> bool:
    """A product folder or archive holding Emulator X banks."""
    from .store import ARCHIVES
    if path.is_file() and path.suffix.lower() not in ARCHIVES:
        return False
    if path.is_dir() and not any(path.rglob("*.exb")):
        return False
    return bool(bank_files(str(path))) if path.exists() else False


def bank_folders(files: list[str]) -> dict[str, str | None]:
    """A product whose banks sit in category folders (Emax: 'Emax Brass &
    Winds/...', MSO: 'Brass/Large Brass/...') is grouped by those folders;
    None for every bank when there are fewer than two (a flat product)."""
    out = {}
    for f in files:
        parts = f.split("/")[:-1]
        bank = f.rsplit("/", 1)[-1][:-4]
        if parts and parts[-1].casefold() in (bank.casefold(), (bank + ".exb").casefold()):
            parts = parts[:-1]                     # the bank's own folder
        out[f] = parts[-1] if len(parts) > 1 else None    # parts[0] is the product
    return out if len(set(out.values()) - {None}) >= 2 else dict.fromkeys(files)


def preset_groups(bank: dict, several: bool, folder: str | None = None) -> list[str]:
    """A group per preset. A product with category folders: the folder. Several
    banks: the bank. One bank: its preset categories when most presets have
    one, else the E-mu name prefix ('str:Chambrln' -> 'STR') when most
    presets carry one, else the bank."""
    import re
    ps = bank["presets"]
    if folder:
        return [folder] * len(ps)
    if several or not ps:
        return [bank["name"]] * len(ps)
    if sum(1 for p in ps if p["category"]) >= 0.8 * len(ps):
        return [(p["category"].strip().title() if p["category"].islower()
                 else p["category"].strip()) or "Misc" for p in ps]
    pre = [re.match(r"^([A-Za-z]{2,4})\s*:", p["name"]) for p in ps]
    if sum(1 for m in pre if m) >= 0.8 * len(ps):
        return [m.group(1).upper() if m else "Misc" for m in pre]
    return [bank["name"]] * len(ps)


@lru_cache(maxsize=8)
def read_bank(path: str, rel: str) -> dict:
    """Bank `rel` of the product at `path`:
    {'name', 'presets': [{'name', 'category', 'chunk', 'sids'}], 'samples': {idx: ref}}.
    A sample ref is (file in the product, payload offset or None, size), or
    None when the sample is not there."""
    from .store import open_store
    st = open_store(path)
    data = st.read(rel)
    folder = rel.rsplit("/", 1)[0] + "/" if "/" in rel else ""
    bank = rel.rsplit("/", 1)[-1][:-4]
    presets, samples = [], {}
    pool = None
    for tag, size, off, idx, name in _toc(data):
        if tag == b"E5P1":
            ch = Chunk(b"E5P1", data, off, size)
            hdr = ch.child(b"Phdr")
            if hdr is None:
                continue
            pname = _name(data, hdr.off + 4) or name
            cat = _name(data, hdr.off + 68)
            presets.append({"name": pname, "category": cat, "chunk": ch,
                            "sids": sorted(_preset_sids(ch))})
        elif tag == b"E5SL":
            # The file is numbered by the link's payload, which is not always
            # its index (Vintage X Pro, Mo'Phatt: link 1 is SL042.ebl).
            num = struct.unpack_from(">I", data, off)[0] if size >= 4 else idx
            f = (st.find(f"{folder}SamplePool/{bank}SL{num:03d}.ebl")
                 or st.find(f"{folder}SamplePool/{bank}SL{idx:03d}.ebl"))
            samples[idx] = (f, None, st.size(f)) if f else None
        elif tag == b"EXSL":
            if pool is None:
                f = st.find(f"{folder}SamplePool/{bank}.ebl")
                pool = {i: (f, o, n) for t, n, o, i, _ in _toc(_file(path, f))
                        if t == b"E5S1"} if f else {}
            num = struct.unpack_from(">I", data, off)[0] if size >= 4 else 0
            samples[idx] = pool.get(num)
    info = {i: _bytes16(path, ref) for i, ref in samples.items() if ref is not None}
    _save_sizes()
    return {"name": bank, "path": path, "presets": presets, "samples": samples,
            "bytes16": {i: v[0] for i, v in info.items()},
            "channels": {i: v[1] for i, v in info.items()}}


# 16-bit PCM size of each sample, from its header. Reading a header out of a
# 7z means unpacking the file, so the sizes are kept between runs.
_SIZES_FILE = Path.home() / ".cache" / "isosamp" / "exb_sizes.json"
_sizes: dict | None = None
_sizes_dirty = False


def _size_cache(path: str) -> dict:
    global _sizes
    if _sizes is None:
        import json
        try:
            _sizes = json.loads(_SIZES_FILE.read_text())
        except (OSError, ValueError):
            _sizes = {}
    st = Path(path).stat()
    return _sizes.setdefault(f"{path}|{st.st_size}|{int(st.st_mtime)}", {})


def _save_sizes() -> None:
    global _sizes_dirty
    if _sizes_dirty:
        import json
        _SIZES_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = _SIZES_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(_sizes))
        tmp.replace(_SIZES_FILE)
        _sizes_dirty = False


def _layout(data: bytes, off: int) -> tuple[int, int, int, bool]:
    """(left start, frames, bytes per stored sample, stereo) of the sample at off."""
    u32 = lambda p: struct.unpack_from("<I", data, off + p)[0]   # noqa: E731
    bps = 4 if data[off + 115] == 4 else 2
    ls, rs, le, re_ = u32(72), u32(76), u32(80), u32(84)
    n_l, n_r = le - ls, re_ - rs
    return ls, max(0, n_l) // bps, bps, rs != ls and n_r > 0 and n_r == n_l


def _bytes16(path: str, ref) -> list[int]:
    """[bytes as 16-bit PCM, channels]."""
    global _sizes_dirty
    f, off, size = ref
    cache = _size_cache(path)
    key = f"{f}|{off}"
    if not isinstance(cache.get(key), list):
        try:
            if off is None:
                from .store import open_store
                head = open_store(path).head(f, 4096)
                data, o = head, _toc(head, partial=True)[0][2]
            else:
                data, o = _file(path, f), off
            _, frames, _, stereo = _layout(data, o)
            cache[key] = [frames * 2 * (2 if stereo else 1), 2 if stereo else 1]
        except (ValueError, IndexError, struct.error, OSError):
            cache[key] = [size, 1]
        _sizes_dirty = True
    return cache[key]


@lru_cache(maxsize=2)
def _file(path: str, rel: str) -> bytes:
    """A sample pool file, kept while its samples are read one by one."""
    from .store import open_store
    return open_store(path).read(rel)


def _preset_sids(preset: Chunk) -> set[int]:
    out = set()
    vl = preset.list(b"E5VL")
    for v in (vl.children() if vl else []):
        zl = v.list(b"E5ZL") if v.tag == b"E5V1" else None
        for z in (zl.children() if zl else []):
            if z.tag == b"Zhdr" and z.u16(4):
                out.add(z.u16(4))
    return out


def sample_bytes(bank: dict, sid: int) -> int:
    """Bytes the sample takes as 16-bit PCM on the sampler."""
    return bank["bytes16"].get(sid, 0)


def read_sample(path: str, ref) -> dict:
    """{'name', 'rate', 'pcm' (int16 interleaved), 'channels', 'loop'} of one sample."""
    from .store import open_store
    f, off, size = ref
    if off is None:                           # one sample per file
        data = open_store(path).read(f)
        off = _toc(data)[0][2]
        size = len(data) - off
    else:                                     # one of many in a pool file
        data = _file(path, f)
    end = off + size
    u32 = lambda p: struct.unpack_from("<I", data, off + p)[0]   # noqa: E731
    rate = u32(104)
    is_float = data[off + 115] == 4
    bps = 4 if is_float else 2
    ls, rs, le, re_ = u32(72), u32(76), u32(80), u32(84)
    n_l, n_r = le - ls, re_ - rs
    stereo = rs != ls and n_r > 0 and n_r == n_l
    if rate <= 0 or n_l <= 0 or off + ls + n_l > end:
        raise ValueError(f"malformed sample in {f}")
    frames = n_l // bps

    def chan(start):
        raw = data[off + start:off + start + frames * bps]
        if is_float:
            x = np.frombuffer(raw, dtype="<f4")
            return np.clip(np.round(x * 32767.0), -32768, 32767).astype("<i2")
        return np.frombuffer(raw, dtype="<i2")

    pcm = np.stack([chan(ls), chan(rs)], axis=1).reshape(-1) if stereo else chan(ls)
    loop = None
    if struct.unpack_from("<H", data, off + 110)[0]:
        a = (u32(88) - ls) // bps
        b = min((u32(96) - ls) // bps, frames - 1)
        if 0 <= a < b:
            loop = (a, b)
    return {"name": _name(data, off + 4), "rate": rate, "pcm": pcm.astype("<i2").tobytes(),
            "channels": 2 if stereo else 1, "loop": loop}


# ---- fitting presets into sampler RAM ----------------------------------------

# The Emulator X streams from disk; the samplers load a preset into RAM. A
# preset (E6400) or program (S6000) larger than this is trimmed to fit.
LIMIT = {"emu": 120 * 2**20, "akai": 240 * 2**20}


def _zones(pr: dict):
    """(voice index, zone index, sample, key lo, key hi, vel lo, vel hi) of every
    zone, its ranges cut to the voice's windows."""
    vl = pr["chunk"].list(b"E5VL")
    for vi, v in enumerate(vl.children() if vl else []):
        if v.tag != b"E5V1":
            continue
        kw = _windows(v.list(b"TWL "))
        vk, vv = (kw + [(0, 127)] * 2)[:2]
        zl = v.list(b"E5ZL")
        hdr, zi = None, 0
        for z in (zl.children() if zl else []):
            if z.tag == b"Zhdr":
                hdr = z
                continue
            if hdr is None or z.tag != b"LIST":
                continue
            sid = hdr.u16(4)
            hdr = None
            zk, zv = (_windows(z) + [(0, 127)] * 2)[:2]
            yield (vi, zi, sid, max(vk[0], zk[0]), min(vk[1], zk[1]),
                   max(vv[0], zv[0]), min(vv[1], zv[1]))
            zi += 1


def _thin(zones: list, n: int) -> dict:
    """Keep at most n velocity layers in each stack of zones on the same keys:
    the loudest and an even spread below it. The velocities of a dropped layer
    go to the nearest kept one, split halfway between their centres.
    {(voice, zone): (lo, hi) or None}."""
    stacks: dict = {}
    for z in zones:
        stacks.setdefault((z[3], z[4]), []).append(z)
    out = {}
    for zs in stacks.values():
        bands = sorted({(z[5], z[6]) for z in zs}, key=lambda b: (b[1], b[0]))
        k = len(bands)
        if k <= n:
            continue
        keep = [bands[j] for j in
                sorted({k - 1} if n == 1 else {round(j * (k - 1) / (n - 1)) for j in range(n)})]
        cuts = [(a[0] + a[1] + b[0] + b[1]) // 4 for a, b in zip(keep, keep[1:])]
        los = [min(b[0] for b in bands)] + [c + 1 for c in cuts]
        his = cuts + [max(b[1] for b in bands)]
        new = dict(zip(keep, zip(los, his)))
        for z in zs:
            out[(z[0], z[1])] = new.get((z[5], z[6]))
    return out


def fit(bank: dict, pr: dict, limit: int) -> dict:
    """How preset pr fits in `limit` bytes of RAM:
    {'vel': {(voice, zone): (lo, hi) or None} or None, 'mono': stereo samples
     mixed to mono, 'div': sample-rate divisor, 'sids': samples used, 'bytes',
     'note', 'skip'}.
    Velocity layers go first, one at a time. If one layer per stack is still
    too large, stereo samples become mono (no loss of top end), and then the
    sample rate is halved, at most twice."""
    memo = pr.setdefault("_fit", {})
    if limit in memo:
        return memo[limit]
    zones = [z for z in _zones(pr) if z[2] and z[3] <= z[4] and z[5] <= z[6]
             and bank["samples"].get(z[2]) is not None]

    def used(vel):
        return {z[2] for z in zones if vel is None or vel.get((z[0], z[1]), (0, 0)) is not None}

    def size(ids, div=1, mono=False):
        return sum(sample_bytes(bank, i) // div // (bank["channels"].get(i, 1) if mono else 1)
                   for i in ids)

    ids = used(None)
    r = {"vel": None, "mono": False, "div": 1, "sids": ids, "bytes": size(ids), "note": "",
         "skip": False}
    if r["bytes"] > limit:
        full = r["bytes"]
        layers = max((len({(z[5], z[6]) for z in zones if (z[3], z[4]) == key})
                      for key in {(z[3], z[4]) for z in zones}), default=1)
        vel = None
        for n in range(layers - 1, 0, -1):
            vel = _thin(zones, n)
            ids = used(vel)
            if size(ids) <= limit:
                break
        div, mono = 1, False
        if size(ids) > limit and any(bank["channels"].get(i, 1) == 2 for i in ids):
            mono = True
        while size(ids, div, mono) > limit and div < 4:
            div *= 2
        what = []
        if vel:
            what.append(f"velocity layers {layers} -> {n}")
        if mono:
            what.append("mono")
        if div > 1:
            what.append(f"sample rate 1/{div}")
        b = size(ids, div, mono)
        r = {"vel": vel, "mono": mono, "div": div, "sids": ids, "bytes": b,
             "note": f"{full / 2**20:.0f} MB, trimmed to fit: " + ", ".join(what),
             "skip": b > limit}
        if r["skip"]:
            r["note"] = f"{full / 2**20:.0f} MB, too large even trimmed ({r['bytes'] / 2**20:.0f} MB), left out"
    memo[limit] = r
    return r


def _halve(pcm: np.ndarray, channels: int) -> np.ndarray:
    """Half the sample rate: a windowed-sinc low-pass at the new Nyquist, then
    every second frame."""
    t = np.arange(-15, 16)
    h = np.sinc(t / 2) * np.blackman(len(t))
    h /= h.sum()
    x = pcm.reshape(-1, channels).astype(np.float64)
    y = np.stack([np.convolve(x[:, c], h, mode="same") for c in range(channels)], axis=1)[::2]
    return np.clip(np.round(y), -32768, 32767).astype("<i2").reshape(-1)


# ---- presets -> model -------------------------------------------------------

def _windows(lst: Chunk | None) -> list[tuple[int, int]]:
    out = []
    for w in (lst.children() if lst else []):
        if w.tag == b"ETW ":
            out.append((w.u8(4), w.u8(7)))
    return out


def _cords(v: Chunk) -> list[tuple[int, int, float]]:
    cl = v.list(b"CrdL")
    return [(c.u8(4), c.u8(5), c.f32(6) / 100.0)
            for c in (cl.children() if cl else []) if c.tag == b"E5Cd"]


def _envelope(v: Chunk, index: int):
    """E5Ev -> (attack, decay, sustain level 0..1, release) in seconds."""
    el = v.list(b"EvL ")
    evs = [c for c in (el.children() if el else []) if c.tag == b"E5Ev"]
    if index >= len(evs):
        return None
    e = evs[index]
    v1 = e.u16(2) < 2
    tempo = e.u8(8) == 2
    vals = [max(0.0, e.f32(10 + 9 * i)) for i in range(6)]
    lv = [max(-1.0, min(1.0, e.f32(14 + 9 * i) / 100.0)) for i in range(6)]
    times = []
    for i, x in enumerate(vals):
        x = x / 2 if v1 else x
        if tempo:
            times.append(tempo_seconds(x))
        else:
            ch = 1.0 if i == 4 else abs(lv[i] - (lv[i - 1] if i else 0.0)) or 1.0
            times.append(env_seconds(x, ch))
    return (times[0] + times[1], times[2] + times[3], max(0.0, min(1.0, lv[3])),
            times[4] + times[5])


def _controller_offset(cords, init, dst) -> float:
    off = 0.0
    for s, d, a in cords:
        if d == dst and s in CTRL_SRC and init[CTRL_SRC.index(s)] >= 0:
            off += init[CTRL_SRC.index(s)] / 127.0 * a
    return off


def _voice_params(v: Chunk, init: list[int]) -> dict:
    """The voice's synthesis settings (everything a VoiceLayer holds; the
    per-zone values - tuning, volume, pan - are read in add_presets)."""
    from models.common import (E4XT_VEL_AMPVOL_DB_PER_PERCENT, E4XT_VEL_PIVOT,
                               e4xt_cord_amount_to_cents, e4xt_cutoff_hz_to_byte)
    cords = _cords(v)
    P: dict = {"amp": _envelope(v, 0) or (0.0, 0.0, 1.0, 0.5)}
    for s, d, a in cords:
        if s in SRC_VEL and d == DST_VOL and a:
            P["vel_db"] = abs(a) * 100 * E4XT_VEL_AMPVOL_DB_PER_PERCENT
            P["vel_pivot"] = E4XT_VEL_PIVOT[SRC_VEL[s]]
            break
    fl = v.child(b"E5Fl")
    ftype = FILTER_TYPE.get(fl.u8(4)) if fl else None
    if ftype:
        static = fl.f32(5)
        start = max(0.0, min(1.0, static + _controller_offset(cords, init, DST_CUTOFF)))
        fenv = next((a for s, d, a in cords if s in SRC_FENV and d == DST_CUTOFF), 0.0)
        modulated = any(d == DST_CUTOFF and a for s, d, a in cords)
        if not ((start < MIN_STATIC_CUTOFF and not fenv and modulated)
                or (ftype in (2, 3, 4) and start >= 1.0)):
            hz = CUTOFF_MIN_HZ * (CUTOFF_MAX_HZ / CUTOFF_MIN_HZ) ** start
            base = e4xt_cutoff_hz_to_byte(hz)
            P["filter"] = (ftype, hz, max(0.0, min(1.0, fl.f32(9) + _controller_offset(
                cords, init, DST_RES))))
            if fenv:
                P["fenv"] = (_envelope(v, 1), e4xt_cord_amount_to_cents(base, fenv * 100))
            kt = sum(a * KEY_TRACK_FULL * (2 if s == SRC_KEY_C else 1)
                     for s, d, a in cords if d == DST_CUTOFF and s in (SRC_KEY, SRC_KEY_C))
            P["keytrack"] = max(-1.0, min(1.0, kt))
            vf = next((a for s, d, a in cords if s in SRC_VEL and d == DST_CUTOFF), 0.0)
            if vf:
                P["vel_filter"] = e4xt_cord_amount_to_cents(base, vf * 100)
            P["_base"] = base
    ll = v.list(b"LFOL")
    lfos = [c for c in (ll.children() if ll else []) if c.tag == b"E5LF"][:2]
    for n, (lfo, srcs) in enumerate(zip(lfos, (SRC_LFO1, SRC_LFO2)), 1):
        pitch = sum(a for s, d, a in cords if s in srcs and d == DST_PITCH)
        cut = sum(a for s, d, a in cords if s in srcs and d == DST_CUTOFF)
        if not pitch and not cut:
            continue
        P[f"lfo{n}"] = (LFO_SHAPE.get(lfo.u8(13), "sine"), max(0.08, min(18.01, lfo.f32(8))),
                        max(0.0, min(20.0, lfo.f32(4))), lfo.u8(18) == 0, max(-1.0, min(1.0, pitch)),
                        e4xt_cord_amount_to_cents(P.get("_base", 255.0), cut * 100) if cut else 0.0)
    P.pop("_base", None)
    return P


def _sig(P: dict) -> tuple:
    def r(x):
        if isinstance(x, float):
            return round(x, 4)
        if isinstance(x, tuple):
            return tuple(r(y) for y in x)
        return x
    return tuple(sorted((k, r(v)) for k, v in P.items()))


def _layer(P: dict):
    from models.common import (Envelope, VoiceLayer, env_level_to_byte,
                               env_sustain_from_byte)
    v = VoiceLayer(zones=[])
    a, d, s, rel = P["amp"]
    v.amp_env = Envelope(attack=max(0.001, a), decay=max(0.001, d),
                         sustain=env_sustain_from_byte(env_level_to_byte(100 * s)),
                         release=max(0.005, rel))
    if "vel_db" in P:
        v.velocity_to_volume_db = P["vel_db"]
        v.velocity_to_volume_pivot = P["vel_pivot"]
    if "filter" in P:
        v.filter_type, v.filter_cutoff, v.filter_resonance = P["filter"]
        v.filter_keytrack = P.get("keytrack", 0.0)
        if "fenv" in P and P["fenv"][0]:
            (fa, fd, fs, fr), cents = P["fenv"]
            v.filter_env = Envelope(attack=max(0.001, fa), decay=max(0.001, fd), sustain=fs,
                                    release=max(0.005, fr))
            v.filter_env_cents = cents
        if "vel_filter" in P:
            v.velocity_to_filter_cents = P["vel_filter"]
    for n in (1, 2):
        if f"lfo{n}" in P:
            shape, rate, delay, keysync, pitch, cut = P[f"lfo{n}"]
            setattr(v, f"lfo{n}_shape", shape)
            setattr(v, f"lfo{n}_rate", rate)
            setattr(v, f"lfo{n}_delay", delay)
            setattr(v, f"lfo{n}_sync", not keysync)
            setattr(v, f"lfo{n}_to_pitch", pitch)
            setattr(v, f"lfo{n}_to_filter_cents", cut)
    return v


def _load(bank: dict, sid: int, out_bank, taken: set[str], div: int = 1,
          mono: bool = False) -> str:
    from models.common import LoopType, SampleData
    from .extract import _unique
    s = read_sample(bank["path"], bank["samples"][sid])
    name = _unique(s["name"] or f"SMP {sid}", taken)
    lp, rate, pcm, ch = s["loop"], s["rate"], s["pcm"], s["channels"]
    if mono and ch == 2:
        x = np.frombuffer(pcm, dtype="<i2").reshape(-1, 2).astype(np.int32)
        pcm, ch = ((x[:, 0] + x[:, 1]) // 2).astype("<i2").tobytes(), 1
    while div > 1:
        pcm = _halve(np.frombuffer(pcm, dtype="<i2"), ch).tobytes()
        rate, div = rate // 2, div // 2
        lp = lp and (lp[0] // 2, lp[1] // 2)
    out_bank.samples.append(SampleData(
        name=name, data=pcm, sample_rate=rate, channels=ch, bit_depth=16,
        loop_type=LoopType.FORWARD if lp else LoopType.NO_LOOP,
        loop_start=lp[0] if lp else 0, loop_end=lp[1] if lp else 0))
    return name


def add_presets(path: str, rel: str, presets: list[dict], out_bank, taken: set[str],
                source: str, log: list[str], target: str = "akai") -> int:
    """Append `presets` (entries of read_bank(path, rel)['presets']) to `out_bank`.

    target "emu": one VoiceLayer per Emulator X voice carrying its native EOS
    voice bytes (exb_e4), for the E4B writer. target "akai": voices converted
    to the model's envelopes, filter and LFOs, layers merged by settings."""
    from models.common import Preset, VoiceLayer, ZoneMapping
    from .exb_e4 import e4_voice, preset_header
    bank = read_bank(path, rel)
    loaded: dict = getattr(out_bank, "_exb_loaded", {})
    out_bank._exb_loaded = loaded
    n = 0
    for pr in presets:
        f = fit(bank, pr, LIMIT[target])
        if f["note"]:
            log.append(f"{pr['name']}: {f['note']}")
        if f["skip"]:
            continue
        ch = pr["chunk"]
        ic = ch.child(b"E5IC")
        init = [-1 if not ic or ic.u8(4 + i) == 0xFF else ic.u8(4 + i) for i in range(16)]
        layers: dict[tuple, object] = {}
        vl = ch.list(b"E5VL")
        for vi, v in enumerate(vl.children() if vl else []):
            if v.tag != b"E5V1":
                continue
            native = None
            if target == "emu":
                native = VoiceLayer(zones=[])
                native.firmware_raw = {
                    "voice_fixed": e4_voice(v, init, log, f"{pr['name']} v{vi}"),
                    # the writer's: zone-table structure, and the velocity
                    # window of each velocity layer it splits off
                    "voice_keep": (2, 3, 4, 18, 21)}
                layers[("native", vi)] = native
            kw = _windows(v.list(b"TWL "))
            vk, vv = (kw + [(0, 127)] * 2)[:2]
            osc, amp = v.child(b"E5Oc"), v.child(b"E5Am")
            semis = (osc.s8(14) + osc.s8(15)) if osc else 0
            cents = osc.f32(16) if osc else 0.0
            fixed = bool(osc and osc.u8(24) == 1)
            vol = max(-96.0, min(10.0, amp.f32(4))) if amp else 0.0
            pan = max(-1.0, min(1.0, amp.s8(8) / 64.0)) if amp else 0.0
            P = None
            zl = v.list(b"E5ZL")
            hdr, zi = None, -1
            for z in (zl.children() if zl else []):
                if z.tag == b"Zhdr":
                    hdr = z
                    continue
                if hdr is None or z.tag != b"LIST":
                    continue
                sid, root = hdr.u16(4), hdr.u8(10)
                hdr, zi = None, zi + 1
                if not sid:
                    continue
                trim = f["vel"].get((vi, zi), ()) if f["vel"] else ()
                if trim is None:          # a velocity layer left out to fit
                    continue
                if bank["samples"].get(sid) is None:
                    log.append(f"{pr['name']}: sample {sid} missing")
                    continue
                key = (path, rel, sid, f["div"], f["mono"])
                if key not in loaded:
                    try:
                        loaded[key] = _load(bank, sid, out_bank, taken, f["div"], f["mono"])
                    except (ValueError, OSError) as ex:
                        loaded[key] = None
                        log.append(f"{pr['name']}: sample {sid}: {ex}")
                if loaded[key] is None:
                    continue
                zk, zv = (_windows(z) + [(0, 127)] * 2)[:2]
                lo, hi = max(vk[0], zk[0]), min(vk[1], zk[1])
                vlo, vhi = max(vv[0], zv[0]), min(vv[1], zv[1])
                if lo > hi or vlo > vhi:
                    continue
                if trim:
                    vlo, vhi = trim
                if native is not None:
                    native.zones.append(ZoneMapping(
                        sample_name=loaded[key], lo_key=lo, hi_key=hi, lo_vel=vlo,
                        hi_vel=vhi, root_key=root))
                    continue
                if P is None:
                    P = _voice_params(v, init)
                    sig = _sig(P)
                    if sig not in layers:
                        layers[sig] = _layer(P)
                layer = layers[sig]
                c_semi = int(round(cents / 100))
                # Fixed pitch (drums, drones): the sample plays at its own pitch
                # on every key, so each key is rooted on itself.
                spans = [(k, k, k) for k in range(lo, hi + 1)] if fixed else [(lo, hi, root)]
                for a, b, r in spans:
                    layer.zones.append(ZoneMapping(
                        sample_name=loaded[key], lo_key=a, hi_key=b, lo_vel=vlo, hi_vel=vhi,
                        root_key=r, coarse_tune=semis + c_semi,
                        fine_tune=int(round(cents - 100 * c_semi)), pan=pan, volume=vol))
        layers = {k: ly for k, ly in layers.items() if ly.zones}
        if not layers:
            log.append(f"{pr['name']}: no zone has a sample, skipped")
            continue
        preset = Preset(name=pr["name"][:16], voices=list(layers.values()))
        if target == "emu":
            preset.firmware_raw = {"hdr": preset_header(init)}
        preset.source = source
        preset.trimmed = bool(f["vel"] or f["mono"] or f["div"] > 1)
        out_bank.presets.append(preset)
        n += 1
    return n
