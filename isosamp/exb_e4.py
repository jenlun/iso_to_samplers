"""Emulator X voices as native EOS (E4B) voice bytes, for the E6400.

The Emulator X is the EOS engine in software and stores the EOS parameters
almost one for one. A bank converted from hardware (Proteus 2000) shows the
encodings exactly: envelope times are the EOS rate byte / 254, levels byte /
127 x 100 %, cutoff byte / 255, resonance byte / 127, fine tune 1/64
semitones, cord amounts whole percent, LFO rates the E4XT's own Hz table,
glide its sec/oct table. So each field is turned back into the EOS byte
rather than through the laws mpc2emu uses for other samplers, and the voice
goes to the E4B writer whole (VoiceLayer.firmware_raw['voice_fixed']).

Byte map (mpc2emu docs/E4B_FORMAT.md, eosed eos/params.py):
  vpar[14:18] key window low/lowfade/highfade/high, [18:22] velocity, [22:26]
  realtime; [27] assign group; [28:30] key delay ms (BE); [33] start offset;
  [34] transpose, [35] coarse, [36] fine (1/64 st); [37] glide rate; [38]
  non-transpose; [39] solo mode; [41] chorus width (-128..0); [42] chorus
  amount; [44] chorus ITD; [50] latch; [53] glide curve; [54] volume dB;
  [55] pan; [57] amp envelope depth; [58] filter type; [60] cutoff; [61] Q;
  [62:70] filter parameters 1-8.
  pzt[0:12] amp, [14:26] filter, [28:40] aux envelope (aux in segment order
  Atk1 Dcy1 Rls1 Atk2 Dcy2 Rls2); [42:47]/[50:55] LFO 1/2 rate, shape,
  delay, variation, sync; [57]/[59] lag 0/1.
  mod[0:80] 20 cords of source, destination, amount (+-127), 0.
  Preset header [56:60] initial values of MIDI controllers A-D (0xFF off).

What EOS cannot hold, and how it is handled:
  - MIDI controllers I-P (sources 0x28-0x2F) do not exist on EOS: each cord
    becomes a DC cord holding the controller's initial position.
  - Initial values of controllers E-H: EOS presets store only A-D, so a
    non-zero one is added as a DC cord (the controller still works on top).
  - 36 cords: those EOS can use are packed into its 20 slots, cord-amount
    destinations (C00Amt + n) renumbered to follow.
  - Pitch bend range: EOS bends through a PitWl -> Pitch cord (32 semitones
    = 100 %), which the Emulator X moved into the voice header; it goes back.
  - The 12th-order filters (131-163) are Emulator X only; each becomes the
    EOS filter of its family (see TWELFTH).
  - Tempo-synced envelopes become times at 120 BPM; tempo-synced LFOs keep
    their stored rate (the division table is not decoded).
  - Function generators, zone crossfades and loop overrides are not carried.
"""
from __future__ import annotations

import math
import struct

from .exb import _TIMES, CTRL_SRC, Chunk, _cords, tempo_seconds

# EOS cord sources and destinations (eosed CORD_SOURCES / CORD_DESTINATIONS)
EOS_SOURCES = {0, 4, 8, 9, 10, 11, 12, 13, 14, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26,
               27, 32, 33, 34, 35, 36, 37, 38, 39, 48, 72, 73, 74, 80, 81, 82, 88, 89, 90,
               96, 97, 98, 99, 100, 101, 104, 105, 106, 107, 108, 109,
               144, 145, 146, 147, 148, 149, 160, 161, 162, 163, 164, 165, 166, 167}
EOS_DESTS = {8, 47, 48, 49, 50, 51, 52, 53, 54, 56, 57, 64, 65, 66, 72, 73, 74, 75, 80, 81,
             82, 83, 86, 88, 89, 90, 91, 94, 96, 97, 104, 105, 106, 108,
             161, 162, 163, 164, 165, 166, 167}
AMT_DEST = 168                      # C00Amt; C{n}Amt = 168 + n
SLOTS = 20
SRC_DC, SRC_PITWL, DST_PITCH = 0xA0, 0x10, 0x30

# The 12th-order filters, codes 131.. in the order of the Proteus X manual's
# filter table (unconfirmed: the manual prints no ids; there are exactly 33
# codes and 33 names), with the EOS filter of their family.
_LP6, _LP4, _VOW, _PHA, _FLG, _EQ = 0x02, 0x00, 0x50, 0x40, 0x48, 0x20
TWELFTH = [("Ace of Bass", _EQ), ("MegaSweepz", _LP6), ("EarlyRizer", _LP6),
           ("Millennium", _LP6), ("MeatyGizmo", _LP4), ("KlubKlassik", _LP6),
           ("BassBox-303", _LP6), ("FuzziFace", _LP4), ("DeadRinger", _LP4),
           ("TB-OrNot-TB", _EQ), ("Ooh-To-Eee", _VOW), ("BolandBass", _EQ),
           ("MultiQVox", _VOW), ("TalkingHedz", _VOW), ("ZoomPeaks", _LP4),
           ("DJAlkaline", _EQ), ("BassTracer", _EQ), ("RogueHertz", _EQ),
           ("RazorBlades", _EQ), ("RadioCraze", _EQ), ("Eeh-To-Aah", _VOW),
           ("UbuOrator", _VOW), ("DeepBouche", _VOW), ("FreakShifta", _PHA),
           ("CruzPusher", _PHA), ("AngelzHairz", _FLG), ("DreamWeava", _FLG),
           ("AcidRavage", _LP4), ("BassOMatic", _LP4), ("LucifersQ", _LP4),
           ("ToothComb", _LP4), ("EarBender", _LP4), ("KlangKling", _LP4)]
NO_FILTER = 127

# The E4XT's LFO rate display table (eosed docs/data/e4xt_lfo_rate_table.json)
LFO_HZ = [0.08, 0.11, 0.15, 0.17, 0.21, 0.25, 0.28, 0.32, 0.36, 0.38, 0.42, 0.48, 0.5, 0.53,
          0.56, 0.65, 0.69, 0.72, 0.76, 0.8, 0.84, 0.92, 0.95, 0.99, 1.03, 1.11, 1.13, 1.22,
          1.26, 1.3, 1.37, 1.41, 1.49, 1.56, 1.6, 1.68, 1.72, 1.79, 1.87, 1.95, 1.98, 2.06,
          2.14, 2.21, 2.29, 2.37, 2.44, 2.52, 2.59, 2.67, 2.75, 2.82, 2.98, 3.05, 3.13, 3.2,
          3.28, 3.43, 3.51, 3.59, 3.74, 3.81, 3.89, 4.04, 4.12, 4.26, 4.34, 4.5, 4.58, 4.73,
          4.88, 4.96, 5.11, 5.26, 5.34, 5.49, 5.65, 5.8, 5.95, 6.1, 6.26, 6.41, 6.56, 6.71,
          6.87, 7.02, 7.17, 7.32, 7.63, 7.78, 7.93, 8.09, 8.39, 8.53, 8.69, 8.85, 9.16, 9.31,
          9.61, 9.77, 10.07, 10.22, 10.53, 10.68, 10.99, 11.14, 11.44, 11.75, 12.05, 12.21,
          12.51, 12.82, 13.12, 13.43, 13.73, 14.04, 14.34, 14.65, 14.95, 15.26, 15.56, 15.87,
          16.17, 16.78, 17.09, 17.39, 17.7, 18.01]
# EOS glide rate table, sec/oct (eosed _GLIDE_UNITS1/2)
GLIDE_S = [0.0, 0.002, 0.004, 0.006, 0.008, 0.01, 0.012, 0.014, 0.016, 0.018, 0.02, 0.022,
           0.024, 0.026, 0.028, 0.03, 0.032, 0.034, 0.036, 0.038, 0.04, 0.042, 0.044, 0.046,
           0.05, 0.052, 0.056, 0.058, 0.064, 0.068, 0.072, 0.076, 0.082, 0.086, 0.092, 0.098,
           0.104, 0.11, 0.116, 0.124, 0.13, 0.14, 0.148, 0.158, 0.166, 0.176, 0.186, 0.196,
           0.208, 0.22, 0.234, 0.248, 0.262, 0.278, 0.294, 0.312, 0.33, 0.348, 0.368, 0.39,
           0.412, 0.436, 0.462, 0.488, 0.518, 0.546, 0.578, 0.612, 0.646, 0.684, 0.724, 0.764,
           0.808, 0.856, 0.904, 0.956, 1.01, 1.068, 1.128, 1.194, 1.264, 1.334, 1.412, 1.492,
           1.58, 1.67, 1.766, 1.868, 1.974, 2.09, 2.212, 2.34, 2.476, 2.622, 2.776, 2.94,
           3.112, 3.298, 3.496, 3.706, 3.93, 4.17, 4.426, 4.7, 4.994, 5.308, 5.648, 6.012,
           6.404, 6.83, 7.288, 7.786, 8.328, 8.92, 9.568, 10.282, 11.068, 11.94, 12.912,
           14.006, 15.244, 16.656, 18.28, 20.174, 22.418, 25.13, 28.472, 32.738]


def _nearest(table, x) -> int:
    return min(range(len(table)), key=lambda i: abs(table[i] - x))


def _lfo_delay_byte(s: float) -> int:
    """LFO delay seconds -> 0..127. EOS's table is not published; Proteus 2000
    shows semitone steps (0.25, 0.266, 0.283 s ...) up to about 21.7 s, so the
    byte is placed on that curve (an estimate, to check on hardware)."""
    if s <= 0:
        return 0
    return max(1, min(127, round(127 + 12 * math.log2(s / 21.694))))


def _s8(x: int) -> int:
    return x & 0xFF


def _clamp(x, lo, hi):
    return max(lo, min(hi, x))


def _rate(e: Chunk, i: int, levels: list[float]) -> int:
    """One envelope stage's EOS rate byte."""
    pos = max(0.0, e.f32(10 + 9 * i))
    if e.u16(2) < 2:
        pos /= 2
    if e.u8(8) != 2:                      # time based: position x 254 is the byte
        return _clamp(round(pos * 254), 0, 127)
    # tempo based: a duration at 120 BPM, independent of the level change;
    # EOS stretches the table time by the level change, so divide it out
    ch = 1.0 if i == 4 else abs(levels[i] - (levels[i - 1] if i else 0.0)) or 1.0
    t = tempo_seconds(pos) / ch
    return _nearest(_TIMES, t)


def _envelope(e: Chunk | None, signed: bool) -> list[tuple[int, int]]:
    """Six (rate, level) byte pairs in stage order Atk1 Atk2 Dcy1 Dcy2 Rls1 Rls2."""
    if e is None:
        return [(0, 127), (0, 127), (0, 127), (0, 127), (20, 0), (0, 0)]
    lv = [_clamp(e.f32(14 + 9 * i) / 100.0, -1.0, 1.0) for i in range(6)]
    out = []
    for i in range(6):
        level = round(lv[i] * 127)
        level = _clamp(level, -127, 127) if signed else _clamp(level, 0, 127)
        out.append((_rate(e, i, lv), _s8(level)))
    return out


def preset_header(init: list[int]) -> dict[int, int]:
    """E4B preset header bytes 56-59: initial values of controllers A-D."""
    return {56 + i: (0xFF if init[i] < 0 else init[i]) for i in range(4)}


def _cords_for_eos(v: Chunk, init: list[int], log: list[str], ctx: str):
    """The voice's cords as up to 20 EOS cords (src, dst, amount byte)."""
    raw = [(i, s, d, a) for i, (s, d, a) in enumerate(_cords(v))]
    targeted = {d - AMT_DEST for _, s, d, a in raw if s and d >= AMT_DEST}
    kept = []                                   # (old index, src, dst, amount fraction)
    for i, s, d, a in raw:
        if not s or not d:
            continue
        if not a and i not in targeted:
            continue                            # does nothing
        if not (d in EOS_DESTS or d >= AMT_DEST):
            log.append(f"{ctx}: cord {i + 1} to destination {d:#x}: not on EOS, dropped")
            continue
        if s in CTRL_SRC:
            c = CTRL_SRC.index(s)
            if c >= 8:                          # I-P: no such source on EOS
                if init[c] > 0 and a:
                    kept.append((i, SRC_DC, d, a * init[c] / 127.0))
                continue
            if c >= 4 and init[c] > 0 and a:    # E-H: their start position as DC
                kept.append((None, SRC_DC, d, a * init[c] / 127.0))
            kept.append((i, s, d, a))
            continue
        if s not in EOS_SOURCES:
            log.append(f"{ctx}: cord {i + 1} from source {s:#x}: not on EOS, dropped")
            continue
        kept.append((i, s, d, a))
    vh = v.child(b"Vhdr")
    bend = vh.f32(7) if vh else 2.0
    if bend and not any(s == SRC_PITWL and d == DST_PITCH for _, s, d, _ in kept):
        kept.append((None, SRC_PITWL, DST_PITCH, _clamp(bend / 32.0, -1.0, 1.0)))
    # A cord-amount destination names its target by the ORIGINAL cord index
    # until the slots are final; a cord whose target is gone goes too.
    def prune(cs):
        while True:
            have = {o for o, *_ in cs if o is not None}
            nxt = [c for c in cs if c[2] < AMT_DEST or c[2] - AMT_DEST in have]
            if len(nxt) == len(cs):
                return nxt
            cs = nxt
    kept = prune(kept)
    # A constant into a cord's amount is that cord's amount: fold it in
    # (exact). Constants into the same destination add: merge them.
    amt = {o: a for o, s, d, a in kept if o is not None}
    for o, s, d, a in kept:
        if s == SRC_DC and d >= AMT_DEST and d - AMT_DEST in amt:
            amt[d - AMT_DEST] += a
    dc: dict[int, float] = {}
    rest = []
    for o, s, d, a in kept:
        if s == SRC_DC and d >= AMT_DEST and d - AMT_DEST in amt:
            continue
        if s == SRC_DC and o is None or s == SRC_DC and o not in {
                t - AMT_DEST for _, _, t, _ in kept if t >= AMT_DEST}:
            dc[d] = dc.get(d, 0.0) + a
            continue
        rest.append((o, s, d, amt.get(o, a) if o is not None else a))
    kept = rest + [(None, SRC_DC, d, max(-1.0, min(1.0, a))) for d, a in dc.items() if a]
    if len(kept) > SLOTS:
        need = {d - AMT_DEST for _, _, d, _ in kept if d >= AMT_DEST}
        perf = {0x10, 0x11, 0x12, 0x13, 0x16, 0x17, 0x18, 0x19}

        def tier(c):
            o, s, d, a = c
            if (s, d) == (SRC_PITWL, DST_PITCH) or o in need:
                return 0
            if s in CTRL_SRC[2:8]:
                c = CTRL_SRC.index(s)
                # C and D start at their header value; E-H at 0 (their start
                # value is a DC cord): at 0 such a cord is a knob, nothing more
                return 1 if c < 4 and init[c] > 0 else 3
            if s in perf:
                return 2
            return 1
        rank = sorted(range(len(kept)), key=lambda k: (tier(kept[k]), -abs(kept[k][3])))
        log.append(f"{ctx}: {len(kept)} cords, {len(kept) - SLOTS} dropped "
                   f"({', '.join(f'{kept[k][1]:#x}>{kept[k][2]:#x}' for k in rank[SLOTS:])})")
        kept = prune([kept[k] for k in sorted(rank[:SLOTS])])
    slot = {o: n for n, (o, *_) in enumerate(kept) if o is not None}
    return [(s, AMT_DEST + slot[d - AMT_DEST] if d >= AMT_DEST else d,
             _s8(_clamp(round(a * 127), -127, 127))) for _, s, d, a in kept]


def e4_voice(v: Chunk, init: list[int], log: list[str], ctx: str) -> bytes:
    """The 284-byte EOS voice block (parameters, envelopes, LFOs, cords) of an
    Emulator X voice. The zone table is written by the E4B writer."""
    vpar, pzt, mod = bytearray(110), bytearray(64), bytearray(80)
    vpar[7], vpar[51] = 0x64, 0x80
    tw = v.list(b"TWL ")
    wins = [w for w in (tw.children() if tw else []) if w.tag == b"ETW "]
    for k, base in enumerate((14, 18, 22)):
        lo, lf, hf, hi = (wins[k].u8(4), wins[k].u8(5), wins[k].u8(6), wins[k].u8(7)) \
            if k < len(wins) else (0, 0, 0, 127)
        vpar[base:base + 4] = bytes((lo, lf, hf, hi))
    o, am, fl = v.child(b"E5Oc"), v.child(b"E5Am"), v.child(b"E5Fl")
    if o:
        vpar[27] = o.u8(5)
        struct.pack_into(">H", vpar, 28, o.u16(6))
        vpar[33] = _clamp(round(o.f32(10) * 1.27), 0, 127)
        vpar[34] = _s8(_clamp(o.s8(14), -36, 36))
        vpar[35] = _s8(_clamp(o.s8(15), -72, 24))
        vpar[36] = _s8(_clamp(round(o.f32(16) * 0.64), -64, 63))
        vpar[37] = _nearest(GLIDE_S, max(0.0, o.f32(20)))
        vpar[38] = 1 if o.u8(24) == 1 else 0
        vpar[39] = o.u8(25)
        vpar[41] = _s8(-_clamp(round(o.f32(27) * 1.28), 0, 128))
        vpar[42] = _clamp(round(o.f32(31) * 1.27), 0, 127)
        vpar[44] = _s8(_clamp(o.s8(35), -32, 32))
        vpar[50] = o.u8(36)
        vpar[53] = o.u8(37)
    if am:
        vpar[54] = _s8(_clamp(round(am.f32(4)), -96, 10))
        vpar[55] = _s8(_clamp(am.s8(8), -64, 63))
        vpar[57] = am.u8(9)
    ftype = fl.u8(4) if fl else NO_FILTER
    if 131 <= ftype < 131 + len(TWELFTH):
        name, eos = TWELFTH[ftype - 131]
        log.append(f"{ctx}: 12th-order filter {name} -> EOS {eos:#04x}")
        ftype = eos
    elif ftype > 127 or (ftype != NO_FILTER and ftype not in (
            0, 1, 2, 8, 9, 16, 17, 18, 32, 33, 34, 64, 65, 66, 72, 80, 81, 96, 97, 98, 104)):
        log.append(f"{ctx}: filter type {ftype} not on EOS, 4-pole low-pass used")
        ftype = 0
    if ftype == NO_FILTER:
        vpar[58], vpar[60] = 0x00, 255           # a wide-open low-pass
    else:
        vpar[58] = ftype
        vpar[60] = _clamp(round(fl.f32(5) * 255), 0, 255)
        vpar[61] = _clamp(round(fl.f32(9) * 127), 0, 127)
        for i in range(8):
            vpar[62 + i] = fl.u8(13 + i)
    el = v.list(b"EvL ")
    evs = [c for c in (el.children() if el else []) if c.tag == b"E5Ev"] + [None] * 3
    amp, fen, aux = _envelope(evs[0], False), _envelope(evs[1], True), _envelope(evs[2], True)
    for i, (r, l) in enumerate(amp):
        pzt[2 * i], pzt[2 * i + 1] = r, l
    for i, (r, l) in enumerate(fen):
        pzt[14 + 2 * i], pzt[15 + 2 * i] = r, l
    for p, stage in enumerate((0, 2, 4, 1, 3, 5)):     # aux: segment order
        pzt[28 + 2 * p], pzt[29 + 2 * p] = aux[stage]
    pzt[12], pzt[26], pzt[40] = 3, 3, 3
    ll = v.list(b"LFOL")
    lfos = [c for c in (ll.children() if ll else []) if c.tag == b"E5LF"]
    for n in range(2):
        b0 = 42 + 8 * n
        if n < len(lfos):
            lf = lfos[n]
            pzt[b0] = _nearest(LFO_HZ, lf.f32(8))
            pzt[b0 + 1] = lf.u8(13)
            pzt[b0 + 2] = _lfo_delay_byte(lf.f32(4))
            pzt[b0 + 3] = _clamp(round(lf.f32(14) * 1.27), 0, 127)
            pzt[b0 + 4] = 0 if lf.u8(18) else 1
        else:
            pzt[b0], pzt[b0 + 1] = 64, 1
    pzt[48] = 1
    mp = v.child(b"E5MP")
    if mp:
        pzt[57] = _clamp(round(mp.f32(4)), 0, 10)
        pzt[59] = _clamp(round(mp.f32(8)), 0, 10)
    for k, (s, d, a) in enumerate(_cords_for_eos(v, init, log, ctx)):
        mod[4 * k:4 * k + 3] = bytes((s, d, a))
    return bytes(vpar) + bytes(pzt) + bytes(16) + bytes(mod) + bytes(14)
