from isosamp.exb import _thin

BANDS = [(1, 20), (21, 39), (40, 60), (61, 80), (81, 100), (101, 127)]


def stack(keys=(0, 127), voice=0):
    return [(voice, i, 1 + i, keys[0], keys[1], lo, hi) for i, (lo, hi) in enumerate(BANDS)]


def kept(out):
    return sorted(v for v in out.values() if v)


def test_one_layer_is_the_loudest_over_the_whole_range():
    out = _thin(stack(), 1)
    assert kept(out) == [(1, 127)]
    assert out[(0, 5)] == (1, 127)          # the top band is the one kept


def test_layers_split_halfway_between_kept_centres():
    assert kept(_thin(stack(), 2)) == [(1, 62), (63, 127)]
    ranges = kept(_thin(stack(), 3))
    assert ranges[0][0] == 1 and ranges[-1][1] == 127
    assert all(a[1] + 1 == b[0] for a, b in zip(ranges, ranges[1:]))


def test_stacks_on_other_keys_are_thinned_separately():
    out = _thin(stack((0, 59)) + stack((60, 127), voice=1), 1)
    assert sum(v is not None for v in out.values()) == 2


def test_stack_within_the_limit_is_untouched():
    assert _thin(stack(), 6) == {}
