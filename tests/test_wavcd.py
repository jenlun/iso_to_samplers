"""WAV sample CDs (isosamp/wavcd.py): names, families, key maps and the
presets built from a synthetic disc."""
import struct
import wave
from pathlib import Path

import numpy as np

from isosamp import env  # noqa: F401
from isosamp.wavcd import (add_preset, family, header, loose_family, name_note, plan_folder,
                           read_pcm, side, index)
from models.common import Bank, LoopType


def write(path: Path, freq=220.0, n=4410, root=None, loop=None, ch=1, bits=16, rate=44100):
    path.parent.mkdir(parents=True, exist_ok=True)
    t = np.arange(n) / rate
    x = 0.5 * np.sin(2 * np.pi * freq * t)
    x = np.repeat(x[:, None], ch, axis=1)
    if bits == 16:
        data = (x * 32767).astype("<i2").tobytes()
    else:
        data = (x * 127 + 128).astype(np.uint8).tobytes()
    fmt = struct.pack("<HHIIHH", 1, ch, rate, rate * ch * bits // 8, ch * bits // 8, bits)
    chunks = b"fmt " + struct.pack("<I", len(fmt)) + fmt
    if root is not None:
        loops = 1 if loop else 0
        sm = struct.pack("<9I", 0, 0, 0, root, 0, 0, 0, loops, 0)
        if loop:
            sm += struct.pack("<6I", 0, 0, loop[0], loop[1] - 1, 0, 0)
        chunks += b"smpl" + struct.pack("<I", len(sm)) + sm
    chunks += b"data" + struct.pack("<I", len(data)) + data
    path.write_bytes(b"RIFF" + struct.pack("<I", 4 + len(chunks)) + b"WAVE" + chunks)


def test_names():
    assert name_note("TRP C3") == 48
    assert name_note("BUCK A#2") == 46
    assert name_note("CLAV1-EB2") == 39
    assert name_note("A21 C1") == 24            # the number is the sound, the note the key
    assert name_note("20ITB B-12") is None      # not a note: B-1 then a digit
    assert name_note("A1F") == 33                # B3 organ: A1, fast Leslie
    assert family("TRP C3") == "TRP"
    assert family("ADHYPA24") == "ADHYPA"
    assert family("A21 C1") == "A21"
    assert family("U085  C2  -L") == family("U085 R  C3") == "U085"
    assert side("MD.PF5F 6 -L") == "L" and side("R  C1  DANCE") == "R" and side("GUITAR") == ""
    assert loose_family("48-BOLERO WE") == "BOLEROWE"
    assert loose_family("01 152PSYKO3") == "PSYKO"
    assert loose_family("51501C#") == ""


def test_header_and_pcm(tmp_path):
    write(tmp_path / "a.wav", root=57, loop=(100, 300))
    h = header(tmp_path / "a.wav")
    assert (h["root"], h["loop"], h["frames"], h["ch"]) == (57, (100, 300), 4410, 1)
    write(tmp_path / "b.wav", bits=8, ch=2)
    pcm, rate = read_pcm(tmp_path / "b.wav")
    assert pcm.shape == (4410, 2) and rate == 44100 and abs(int(pcm.max()) - 16256) < 400


def disc(tmp_path):
    root = tmp_path / "Disc"
    for note, k in (("C2", 48), ("C3", 60), ("C4", 72)):          # a looped multisample
        write(root / "PIANO" / f"PNO {note}.wav", root=k, loop=(1000, 4000))
        for dyn in "PF":                                          # two velocity layers
            write(root / "HORN" / f"HRN{dyn} {note}.wav", root=k, loop=(1000, 4000))
    for i in range(5):                                            # hits: a kit
        write(root / "KICKS" / f"KICK {i + 1}.wav", freq=0.0 + 1e-9, root=60)
    write(root / "PAD" / "PAD C3 -L.wav", root=60, loop=(10, 4000))   # a stereo pair
    write(root / "PAD" / "PAD C3 -R.wav", root=60, loop=(10, 4000))
    write(root / "PAD" / "PAD C4 -L.wav", root=72, loop=(10, 4000))
    write(root / "PAD" / "PAD C4 -R.wav", root=72, loop=(10, 4000))
    return root


def plan(root, folder):
    heads, folders = index(str(root))
    return plan_folder(root, folder, folders[folder], heads, 0, False)


def test_multisample(tmp_path):
    root = disc(tmp_path)
    (p,) = plan(root, "PIANO")
    assert p["kind"] == "multi" and p["name"] == "Piano"
    assert [(z["lo"], z["hi"], z["root"]) for z in p["layers"][0]] == [(0, 54, 48), (55, 66, 60), (67, 127, 72)]


def test_velocity_layers(tmp_path):
    root = disc(tmp_path)
    (p,) = plan(root, "HORN")
    assert len(p["layers"]) == 2
    assert all(Path(z["rel"]).stem.startswith("HRNP") for z in p["layers"][0])   # soft first


def test_kit(tmp_path):
    root = disc(tmp_path)
    (p,) = plan(root, "KICKS")
    assert p["kind"] == "kit"
    assert [(z["lo"], z["root"]) for z in p["layers"][0]] == [(36 + i, 36 + i) for i in range(5)]


def test_stereo_pairs_and_preset(tmp_path):
    root = disc(tmp_path)
    (p,) = plan(root, "PAD")
    assert all(isinstance(z["rel"], tuple) for z in p["layers"][0])
    bank = Bank(name="T")
    assert add_preset((str(root), "PAD", p), bank, [], "PAD/Pad") == 1
    assert len(bank.samples) == 2 and all(s.channels == 2 for s in bank.samples)
    s = bank.samples[0]
    assert s.loop_type == LoopType.FORWARD and (s.loop_start, s.loop_end) == (10, 3999)
    z = bank.presets[0].voices[0].zones
    assert [(x.lo_key, x.hi_key, x.root_key) for x in z] == [(0, 66, 60), (67, 127, 72)]


def test_a_program_anywhere_is_not_a_wav_cd(tmp_path):
    import struct
    from isosamp.wavcd import is_collection
    def wav(p, frames):
        data = bytes(2 * frames)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVEfmt "
                      + struct.pack("<IHHIIHH", 16, 1, 1, 44100, 88200, 2, 16)
                      + b"data" + struct.pack("<I", len(data)) + data)
    wav(tmp_path / "A Kick" / "kick.wav", 10000)    # sorts before the programs
    assert is_collection(tmp_path)
    (tmp_path / "Z Kit").mkdir()
    (tmp_path / "Z Kit" / "kit.akp").write_bytes(b"RIFF")
    assert not is_collection(tmp_path)
