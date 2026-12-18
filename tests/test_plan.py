import re
from pathlib import Path

from isosamp.akai_out import Names
from isosamp.catalog import Disc, Unit
from isosamp.plan import MAX_SAMPLES, akai_plan, emu_plan, path_name


class FakeDisc(Disc):
    """A Disc whose units are given, so no ISO is needed."""

    def __init__(self, units, akai=True, merge=True, rules=()):
        super().__init__(iso="x.iso", name="Test Disc", short="Test", path=Path("x"),
                         merge=merge, rules=[(g, re.compile(r)) for g, r in rules])
        self._akai = akai
        for u in units:
            u.group = next((g for g, rx in self.rules if rx.search(u.key)), u.key.split("/")[0])
        self.units = units

    @property
    def is_akai(self):
        return self._akai


def unit(key, mb, presets=1, samples=10):
    return Unit(key, key.split("/")[-1], "akai", int(mb * 2**20), None,
                n_presets=presets, n_samples=samples)


def test_groups_split_by_size_in_disc_order():
    d = FakeDisc([unit(f"A/V{i}", 40) for i in range(5)], rules=[("Strings", "^A/")])
    banks = emu_plan(d, bank_mb=96)
    assert [b.name for b in banks] == ["Strings 1", "Strings 2", "Strings 3"]
    assert [len(b.units) for b in banks] == [2, 2, 1]


def test_groups_split_by_sample_count():
    d = FakeDisc([unit(f"A/V{i}", 1, samples=600) for i in range(3)])
    banks = emu_plan(d, bank_mb=96)
    assert len(banks) == 3
    assert all(sum(u.n_samples for u in b.units) <= MAX_SAMPLES for b in banks)


def test_unmerged_disc_keeps_banks_and_gets_akai_subfolders():
    us = [Unit("F/Bank A", "Bank A", "e4b", 2**20, None, n_presets=3, n_samples=3),
          Unit("F/Bank/B", "Bank/B", "e4b", 2**20, None, n_presets=3, n_samples=3)]
    d = FakeDisc(us, akai=False, merge=False)
    assert [b.name for b in emu_plan(d, 96)] == ["Bank A", "Bank/B"]
    assert [f.path for f in akai_plan(d)] == [("Test Disc", "Bank A"), ("Test Disc", "Bank-B")]


def test_names_unique_case_insensitive_and_short():
    n = Names(12)
    assert n.get("PIANO C3") == "PIANO C3"
    assert n.get("piano c3") == "piano c3_2"
    long = n.get("A VERY LONG SAMPLE NAME")
    assert len(long) <= 12 and n.get("A VERY LONG SAMPLE NAME") != long


def test_path_name():
    assert path_name("Proteus 1/Pop  X ") == "Proteus 1-Pop X"
