import numpy as np

from isosamp import akwf


def _saw(n=600, ch=1):
    x = np.linspace(-1, 1, n, endpoint=False)
    return np.repeat(x[:, None], ch, axis=1)


def test_zones_cover_the_keyboard_once():
    keys = [k for lo, hi, _r in akwf.zones() for k in range(lo, hi + 1)]
    assert keys == list(range(128))
    assert len(akwf.zones()) == akwf.LEVELS


def test_no_harmonic_passes_nyquist_at_a_zone_top():
    for j, (y, (lo, hi, root)) in enumerate(zip(akwf.levels(_saw()), akwf.zones())):
        assert y.shape == (akwf.CYCLE, 1)
        spec = np.abs(np.fft.rfft(y[:, 0]))
        bins = np.nonzero(spec > 1e-6 * spec.max())[0]
        c = 1 if j == 0 else 2 ** (j - 1)
        assert all(b % c == 0 for b in bins)           # c whole cycles in the loop
        # the copy sounds at root; bin b is (b / c) x the fundamental
        top_hz = bins.max() * 44100 / akwf.CYCLE * 2 ** ((hi - root) / 12)
        assert top_hz <= 22050 + 1


def test_full_band_copy_is_the_waveform():
    x = _saw()
    y = akwf.levels(x)[0][:, 0]
    x0 = x[:, 0] - x[:, 0].mean()
    # same shape up to scale, apart from the Nyquist bin
    scale = np.dot(x0, y) / np.dot(y, y)
    assert np.abs(scale * y - x0).max() < 0.02


def test_levels_share_one_scale_and_resample_other_lengths():
    ys = akwf.levels(_saw(n=256, ch=2))
    assert abs(max(float(np.abs(y).max()) for y in ys) - akwf.PEAK) < 1e-9
    assert all(y.shape == (akwf.CYCLE, 2) for y in ys)


def test_names_and_profiles():
    assert akwf.preset_name("AKWF_saw_0001") == "Saw 0001"
    assert akwf.preset_name("AKWF_0123") == "Wave 0123"
    assert akwf.category("AKWF_0007") == "Mixed 07"
    assert akwf.category("AKWF_bw_squ") == "Square"
    assert akwf.profile("AKWF_epiano") == "pluck"
    assert akwf.profile("AKWF_bw_saw") == "synth"


def test_padding_continues_the_loop():
    y = akwf.levels(_saw())[3]
    p = akwf.padded(y)
    assert len(p) == akwf.PRE + akwf.CYCLE + akwf.POST
    loop = p[akwf.PRE:akwf.PRE + akwf.CYCLE]
    # one period everywhere: frame i equals frame i + CYCLE wherever both exist
    assert np.allclose(p[:-akwf.CYCLE], p[akwf.CYCLE:])
    assert np.allclose(loop, y)
