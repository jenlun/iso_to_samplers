"""Roland S-50/S-550/S-330 reader: a synthetic floppy, packed as the sampler
writes it, read back through isosamp/s550.py."""
import numpy as np

from isosamp import env  # noqa: F401
from isosamp.s550 import (BANK, FLOPPY, PARAMS, SEGMENT, SOUND, Volume, add_volume, is_floppy,
                          patches, wave_hashes)
from models.common import Bank, LoopType


def pack12(s: np.ndarray) -> bytes:
    u = (s.astype(np.int32) & 0xFFF).reshape(-1, 2)
    out = np.empty((len(u), 3), np.uint8)
    out[:, 0] = u[:, 0] >> 4
    out[:, 1] = ((u[:, 0] & 15) << 4) | (u[:, 1] & 15)
    out[:, 2] = u[:, 1] >> 4
    return out.tobytes()


def floppy(octave=0, mode=0, threshold=64):
    d = bytearray(FLOPPY)
    d[4:8] = b"S550"
    waves = np.zeros(2 * BANK, np.int16)
    t = np.arange(SEGMENT)
    waves[:SEGMENT] = (1500 * np.sin(2 * np.pi * t / 100)).astype(np.int16)        # bank A seg 0
    waves[BANK:BANK + SEGMENT] = (-800 * np.sin(2 * np.pi * t / 50)).astype(np.int16)  # bank B
    d[SOUND + PARAMS:] = pack12(waves)
    p = SOUND
    d[p:p + 12] = b"Test\0Patch\0\0"               # NUL as space, as S-50 disks write
    d[p + 15], d[p + 16] = mode, threshold
    d[p + 0x11:p + 0x11 + 109] = bytes([0] * 48 + [1] * 61)   # tone 0 below C4, tone 1 from C4
    d[p + 0x7E:p + 0x7E + 109] = bytes([1] * 109)
    d[p + 0xEC], d[p + 0xED] = octave & 0xFF, 127
    for i, (name, bank, root, end, loop) in enumerate([(b"SINE 100", 0, 60, 10000, 9900),
                                                        (b"SINE 50 ", 1, 72, 12000, 11950)]):
        o = SOUND + 0x1200 + 128 * i
        d[o:o + 8] = name
        d[o + 11], d[o + 12], d[o + 13], d[o + 14], d[o + 15] = 0, root, bank, 0, 1
        d[o + 19:o + 22] = end.to_bytes(3, "big")
        d[o + 22:o + 25] = loop.to_bytes(3, "big")
        d[o + 0x33], d[o + 0x34] = 1, 2                            # sustain 1, end 2
        d[o + 0x35:o + 0x39] = bytes([127, 127, 0, 64])
        d[o + 0x47], d[o + 0x69] = 127, 1                          # level, pitch follow
    return bytes(d), waves


def test_decodes_the_packed_waves():
    data, waves = floppy()
    assert is_floppy(data)
    v = Volume.from_floppy(data)
    assert np.array_equal(v.waves, waves)


def test_patch_becomes_a_preset_with_loops_and_keys():
    data, waves = floppy()
    v = Volume.from_floppy(data)
    assert [p["name"] for p in patches(v)] == ["Test Patch"]
    bank, log = Bank(name="t"), []
    assert add_volume(v, "disk", bank, log, "src") == 1
    s = {x.name: x for x in bank.samples}
    a = s["SINE 100"]
    assert a.sample_rate == 30000 and a.loop_type == LoopType.FORWARD
    assert (a.loop_start, a.loop_end) == (9900, 9999)
    assert len(a.data) == 2 * 10000
    pcm = np.frombuffer(a.data, "<i2")
    assert np.array_equal(pcm, waves[:10000].astype(np.int32) << 4)
    zones = sorted((z.lo_key, z.hi_key, z.root_key, z.sample_name)
                   for vo in bank.presets[0].voices for z in vo.zones)
    assert zones == [(12, 59, 60, "SINE 100"), (60, 120, 72, "SINE 50")]


def test_octave_shift_moves_the_keys_not_the_pitch():
    data, _ = floppy(octave=-1)
    bank = Bank(name="t")
    add_volume(Volume.from_floppy(data), "disk", bank, [], "src")
    zones = sorted((z.lo_key, z.hi_key, z.root_key)
                   for vo in bank.presets[0].voices for z in vo.zones)
    assert zones == [(24, 71, 60), (72, 127, 72)]


def test_velocity_switch_splits_the_layers():
    data, _ = floppy(mode=1, threshold=90)
    bank = Bank(name="t")
    add_volume(Volume.from_floppy(data), "disk", bank, [], "src")
    vel = sorted({(z.lo_vel, z.hi_vel) for vo in bank.presets[0].voices for z in vo.zones})
    assert vel == [(0, 89), (90, 127)]


def test_the_same_waves_hash_the_same():
    a, _ = floppy()
    b, _ = floppy(octave=1)
    assert wave_hashes(Volume.from_floppy(a)) == wave_hashes(Volume.from_floppy(b))
    assert len(wave_hashes(Volume.from_floppy(a))) == 2
