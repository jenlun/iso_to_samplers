import struct
import tempfile
from pathlib import Path

import numpy as np

from isosamp import env  # noqa: F401
from isosamp.emu_out import eos_loops, fill_right_fields
from models.common import Bank, LoopType, Preset, SampleData, VoiceLayer, ZoneMapping
from writers.e4b_writer import write_e4b


def _bank(loop_end, frames=95):
    pcm = np.zeros(frames, "<i2").tobytes()
    s = SampleData(name="S", data=pcm, sample_rate=44100, channels=1, bit_depth=16,
                   loop_type=LoopType.FORWARD, loop_start=4, loop_end=loop_end)
    b = Bank(name="T")
    b.samples.append(s)
    b.presets.append(Preset(name="P", voices=[VoiceLayer(zones=[ZoneMapping(sample_name="S")])]))
    return b, s


def _header(bank):
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "t.e4b"
        write_e4b(bank, str(p))
        raw = fill_right_fields(p.read_bytes())
    i = [k for k in range(len(raw)) if raw[k:k + 4] == b"E3S1"
         and struct.unpack_from("<I", raw, k + 30)[0] == 92][0] + 8
    return [(struct.unpack_from("<I", raw, i + o)[0] - 92) // 2 for o in (38, 46, 42, 50)]


def test_stored_loop_end_is_the_last_loop_frame():
    b, s = _bank(78)                       # a 75-frame loop: frames 4..78
    eos_loops(b)
    ls, le, ls_r, le_r = _header(b)
    assert (ls, le) == (4, 78)             # the E6400 plays to the stored frame
    assert (ls_r, le_r) == (ls, le)        # right fields filled, as E-mu does
    assert s.loop_end == 78                # the caller's sample is untouched


def test_a_loop_to_the_last_frame_stays_in_the_sample():
    b, _ = _bank(94)
    eos_loops(b)
    assert _header(b)[1] == 94


def test_edges_are_padded_silent_and_the_loop_moves():
    from isosamp.emu_out import EDGE, eos_edges
    b, s = _bank(78)
    s.data = np.full(95, 1000, "<i2").tobytes()
    eos_edges(b)
    t = b.samples[0]
    pcm = np.frombuffer(t.data, "<i2")
    assert len(pcm) == 95 + 2 * EDGE
    assert not pcm[:EDGE].any() and not pcm[-EDGE:].any() and pcm[EDGE] == 1000
    assert (t.loop_start, t.loop_end) == (4 + EDGE, 78 + EDGE)
    assert len(s.data) == 190                 # the caller's sample is untouched


def test_silent_edges_are_left_alone():
    from isosamp.emu_out import eos_edges
    b, s = _bank(78)                          # all zeros already
    eos_edges(b)
    assert b.samples[0] is s
