"""Pitch of a sample from its audio, for samples whose header has none.

YIN (de Cheveigné and Kawahara, 2002): the first period whose cumulative
mean normalised difference dips under a threshold, which avoids the octave
and overtone errors of picking the highest autocorrelation peak. Several
windows of the sustained part vote."""
from __future__ import annotations

import math

import numpy as np

THRESHOLD = 0.15


def _yin(seg: np.ndarray, rate: int) -> tuple[float, float]:
    n = len(seg) // 2
    lo, hi = max(2, int(rate / 2000)), min(n - 1, int(rate / 30))
    if hi <= lo + 2:
        return 0.0, 0.0
    x = seg - seg.mean()
    # d(tau) = sum (x_j - x_{j+tau})^2 over j < n, via FFT
    f = np.fft.rfft(x, 4 * n)
    r = np.fft.irfft(f * np.conj(np.fft.rfft(x[:n], 4 * n)))[:hi + 1]
    sq = np.concatenate([[0.0], np.cumsum(x * x)])
    e0 = sq[n]
    etau = sq[np.arange(hi + 1) + n] - sq[np.arange(hi + 1)]
    d = e0 + etau - 2 * r
    d[0] = 0.0
    cum = np.cumsum(d[1:])
    dp = np.ones(hi + 1)
    dp[1:] = d[1:] * np.arange(1, hi + 1) / np.where(cum > 0, cum, 1)
    tau = None
    for t in range(lo, hi):
        if dp[t] < THRESHOLD:
            while t + 1 < hi and dp[t + 1] < dp[t]:
                t += 1
            tau = t
            break
    if tau is None:
        tau = lo + int(np.argmin(dp[lo:hi]))
    conf = 1.0 - float(dp[tau])
    if 0 < tau < hi:
        a, b, c = dp[tau - 1], dp[tau], dp[tau + 1]
        den = a - 2 * b + c
        tau = tau + (max(-0.5, min(0.5, 0.5 * (a - c) / den)) if den else 0.0)
    return 69 + 12 * math.log2(rate / tau / 440.0), max(0.0, conf)


def detect(pcm: np.ndarray, rate: int, loop: tuple[int, int] | None = None) -> tuple[float, float]:
    """(MIDI note, confidence 0..1): the median of YIN over windows of the
    sustained part (the loop if there is one, else after the attack)."""
    x = pcm.astype(np.float64)
    win = min(4096, max(1024, int(rate / 15)))
    if loop and loop[1] - loop[0] > 64:
        body = x[loop[0]:loop[1] + 1]
        body = np.tile(body, 2 * win // len(body) + 2)
    else:
        body = x[min(len(x) // 5, int(0.05 * rate)):]
    if len(body) < 2 * 512 or not body.any():
        return 0.0, 0.0
    starts = range(0, max(1, len(body) - 2 * win), max(1, (len(body) - 2 * win) // 5 or 1))
    res = [_yin(body[s:s + 2 * win], rate) for s in list(starts)[:6]]
    res = [r for r in res if r[1] > 0]
    if not res:
        return 0.0, 0.0
    notes = np.array([r[0] for r in res])
    conf = float(np.median([r[1] for r in res]))
    if notes.max() - notes.min() > 1.0:          # windows disagree: less certain
        conf *= 0.8
    return float(np.median(notes)), conf
