"""Akai floppy disks: the image containers, and the floppy filesystem.

Containers, each turned into the raw sector image (800 KB or 1.6 MB):
- raw images (.img, .akai, .ima), as dumped by akaiutil or a Gotek;
- HFE v1 (HxC Floppy Emulator): MFM bitstreams per track, decoded here;
- Teledisk (.td0) without advanced compression.

The filesystem is the same on the S900/S950 and the S1000/S3000 (akaiutil,
akaiutil.h): 1 KB blocks; the disk starts with a 64-entry directory of
24-byte entries and a block map at 0x600, one little-endian 16-bit entry per
block giving the next block of the file. Header: 4 blocks (800 KB) or 5 (1.6 MB).

Directory entry: name (10 bytes ASCII on the S900, 12 in the Akai character
set on the S1000), 4 bytes of tags, type, size (24-bit), start block, and on
the S900 the uncompressed block count of a compressed sample."""
from __future__ import annotations

import struct
from dataclasses import dataclass

import numpy as np

BLOCK = 1024
SIZES = (800 * BLOCK, 1600 * BLOCK)
EXTS = (".img", ".ima", ".akai", ".hfe", ".td0")
EII_EXTS = (".eii",)        # Emulator II banks: isosamp/eii.py

# Akai S1000/S3000 character set (akaiutil: akai2ascii)
_AKAI_CHARS = "0123456789 ABCDEFGHIJKLMNOPQRSTUVWXYZ#+-."


def akai_name(raw: bytes) -> str:
    return "".join(_AKAI_CHARS[b] if b < len(_AKAI_CHARS) else "?" for b in raw).rstrip()


# ---- containers ----------------------------------------------------------------

def _mfm_sectors(bits: np.ndarray) -> dict[tuple[int, int, int], bytes]:
    """{(cylinder, head, sector): data} from one side of a track as MFM bits."""
    sync = np.array([0, 1, 0, 0, 0, 1, 0, 0, 1, 0, 0, 0, 1, 0, 0, 1], dtype=np.uint8)  # A1*
    s = bits.tobytes()
    pat = sync.tobytes()
    starts, p = [], s.find(pat)
    while p >= 0:
        starts.append(p)
        p = s.find(pat, p + 16)

    def decode(pos: int, n: int) -> bytes:
        data = bits[pos + 1:pos + 16 * n:2]          # data bits sit between the clock bits
        return np.packbits(data[:8 * n]).tobytes()

    out, idam = {}, None
    for p in starts:
        if s[p + 16:p + 32] == pat:
            continue                                    # wait for the last of the A1 run
        mark = decode(p + 16, 1)
        if not mark:
            continue
        if mark[0] == 0xFE:
            idam = decode(p + 32, 4)                    # C H R N
        elif mark[0] in (0xFB, 0xF8) and idam and len(idam) == 4:
            n = 128 << (idam[3] & 3)
            out[(idam[0], idam[1], idam[2])] = decode(p + 32, n)
            idam = None
    return out


def _hfe(data: bytes) -> bytes:
    if data[:8] != b"HXCPICFE":
        raise ValueError("not an HFE v1 image")
    tracks, sides = data[9], data[10]
    tlist = struct.unpack_from("<H", data, 18)[0] * 512
    secs: dict = {}
    for t in range(tracks):
        off, length = struct.unpack_from("<HH", data, tlist + 4 * t)
        raw = np.frombuffer(data, dtype=np.uint8, count=length, offset=off * 512)
        blocks = raw[:len(raw) // 512 * 512].reshape(-1, 512)
        for side in range(sides):
            half = blocks[:, side * 256:(side + 1) * 256].reshape(-1)
            bits = np.unpackbits(half, bitorder="little")
            for (c, h, r), d in _mfm_sectors(bits).items():
                secs[(t, side, r)] = d
    return _assemble(secs, tracks, sides)


def _td0(data: bytes) -> bytes:
    if data[:2] == b"td":
        raise ValueError("Teledisk with advanced compression is not supported")
    if data[:2] != b"TD":
        raise ValueError("not a Teledisk image")
    p = 12
    if data[7] & 0x80:                                   # comment block
        p += 10 + struct.unpack_from("<H", data, 14)[0]
    secs: dict = {}
    tracks = sides = 0
    while p < len(data):
        nsec = data[p]
        if nsec == 0xFF:
            break
        cyl, head = data[p + 1], data[p + 2] & 1
        tracks, sides = max(tracks, cyl + 1), max(sides, head + 1)
        p += 4
        for _ in range(nsec):
            c, h, r, n, flags = data[p:p + 5]
            p += 6
            size = 128 << (n & 7)
            if flags & 0x30:
                if not flags & 0x40:
                    secs[(cyl, head, r)] = bytes(size)
                continue
            length, enc = struct.unpack_from("<HB", data, p)
            body = data[p + 3:p + 2 + length]
            p += 2 + length
            if enc == 0:
                out = body
            elif enc == 1:
                count = struct.unpack_from("<H", body, 0)[0]
                out = body[2:4] * count
            else:
                out, q = bytearray(), 0
                while q < len(body) and len(out) < size:
                    t = body[q]
                    if t == 0:
                        out += body[q + 2:q + 2 + body[q + 1]]
                        q += 2 + body[q + 1]
                    else:
                        ln = 2 << (t - 1)
                        out += body[q + 2:q + 2 + ln] * body[q + 1]
                        q += 2 + ln
            if not flags & 0x40:     # 0x40: a sector without an ID field, not part of the disk
                secs[(cyl, head, r)] = bytes(out[:size]).ljust(size, b"\0")
    return _assemble(secs, tracks, sides)


def _assemble(secs: dict, tracks: int, sides: int) -> bytes:
    """Sectors in image order: track, side, sector number. Only the 1 KB
    sectors numbered 1..n (n the usual count per track: 5 or 10) on the
    first 80 tracks; anything else a dump recorded (a stray long sector,
    an extra track) is not part of an Akai disk."""
    from collections import Counter
    per_track = Counter((k[0], k[1]) for k, v in secs.items() if len(v) == BLOCK)
    n = Counter(per_track.values()).most_common(1)[0][0] if per_track else 0
    out = bytearray()
    for t in range(min(tracks, 80)):
        for h in range(sides):
            for r in range(1, n + 1):
                out += secs.get((t, h, r), bytes(BLOCK))[:BLOCK].ljust(BLOCK, b"\0")
    if len(out) not in SIZES:
        # a short dump (missing sectors) still reads if the files it holds are there
        target = SIZES[0] if len(out) <= SIZES[0] else SIZES[1]
        out = out[:target].ljust(target, b"\0")
    return bytes(out)


def raw_image(name: str, data: bytes) -> bytes:
    n = name.lower()
    if n.endswith(".hfe"):
        return _hfe(data)
    if n.endswith(".td0"):
        return _td0(data)
    if SIZES[0] * 0.9 < len(data) < SIZES[0]:
        return data.ljust(SIZES[0], b"\0")          # a short dump: its last blocks are empty
    return data


# ---- filesystem ----------------------------------------------------------------

@dataclass
class FloppyFile:
    name: str
    type: int           # 'S','P',... (S900); 0x73 's' / 0x70 'p' (S1000); 0xF3/0xF0 (S3000)
    size: int
    start: int
    osver: int          # S900: uncompressed blocks of a compressed sample
    data: bytes = b""


def _directory(img: bytes) -> tuple[int, int]:
    """(offset, entries) of the directory. An S3000 floppy flags the header's
    first slot with type 0xFF and keeps a 512-entry directory after the
    header: at block 5 on a 1.6 MB disk (VinSamLib, vfs/akai.py). On an 800 KB
    disk VinSamLib expects block 4, but the disks here have it at block 5 too,
    so the first of the two that starts with a file entry is taken."""
    if img[16] == 0xFF:
        for blk in (5,) if len(img) == SIZES[1] else (4, 5):
            if img[blk * BLOCK + 16] >= 0x60:
                return blk * BLOCK, 512
        return 5 * BLOCK, 512
    return 0, 64


def _entries(img: bytes) -> list[int]:
    """Offsets of the used directory entries. The directory is packed from
    the start: the first empty entry (no name, no type) ends it, and what
    follows can be stale."""
    at, n = _directory(img)
    out = []
    for i in range(n):
        o = at + i * 24
        t = img[o + 16]
        if t == 0xFF and o == 0:
            continue                                     # the S3000 floppy flag
        if t == 0:
            if any(img[o:o + 12]):
                continue                 # named but typeless: the S900's "TONE PRGRM" slot
            break
        out.append(o)
    return out


def family(img: bytes) -> str | None:
    """'s900', 's1000' (S1000 or S3000) or None (not an Akai floppy, or an empty one)."""
    if len(img) not in SIZES:
        return None
    used = [img[o + 16] for o in _entries(img)]
    if not used:
        return None
    letters = sum(ord("A") <= t <= ord("Z") for t in used)
    if _directory(img)[0] == 0 and letters >= max(1, len(used) - 1):
        # an S900 disk; a stray nameless entry of another type is ignored
        name = img[:10]
        return "s900" if all(32 <= c < 127 or c == 0 for c in name) else None
    if all(t >= ord("a") for t in used):
        return "s1000"
    return None


def files(img: bytes) -> list[FloppyFile]:
    s900 = family(img) == "s900"
    nblocks = len(img) // BLOCK
    out = []
    for o in _entries(img):
        e = img[o:o + 24]
        t = e[16]
        if s900 and not ord("A") <= t <= ord("Z"):
            continue
        size = e[17] | e[18] << 8 | e[19] << 16
        start = e[20] | e[21] << 8
        name = (e[:10].rstrip(b"\0 ").decode("latin-1") if s900 else akai_name(e[:12]))
        f = FloppyFile(name, t, size, start, e[22] | e[23] << 8 if s900 else 0)
        buf, b = bytearray(), start
        for _ in range(-(-size // BLOCK)):
            if not 0 < b < nblocks:
                break
            buf += img[b * BLOCK:(b + 1) * BLOCK]
            b = struct.unpack_from("<H", img, 0x600 + 2 * b)[0]
        if len(buf) < size:
            continue                                     # broken chain: leave the file out
        f.data = bytes(buf[:size])
        out.append(f)
    return out
