"""
Tests for ``ContDescAnno`` tick generation and tick-label formatting.

Covers the two regressions that motivated the fix:

- ``ticks`` used to be recomputed by parsing the already-rounded
  ``ticklabels`` strings, so any rounding / collapsing of labels moved the
  ticks or collapsed them onto a single position.
- ``ticklabel_digits`` used to be capped at 4, so small-magnitude ranges
  (microampere currents, narrow offsets) produced all-identical labels.

Run with::

    uv run pytest tests/test_signal_ticks.py tests/test_abstract.py -q
"""

import sys

sys.path.append("..")

import numpy as np
import pytest

from dvrazer import abstract
from dvrazer.abstract.signal import ContDescAnno


def make_anno(limit, margin=(0.1, 0.9), **kwargs):
    return ContDescAnno(limit=limit, margin=margin, **kwargs)


class TestTicklabelDigits:
    """The digit count must follow the magnitude of the major spacing."""

    @pytest.mark.parametrize(
        "space, expected_digits",
        [
            (10.0, 0),
            (1.0, 0),
            (0.5, 1),
            (0.1, 1),
            (0.05, 2),
            (0.005, 3),
            (0.001, 3),
            (2e-6, 6),
        ],
    )
    def test_digits_follow_spacing(self, space, expected_digits):
        anno = ContDescAnno()
        anno.ticklabel_space_major = space
        assert anno.ticklabel_digits == expected_digits

    def test_non_positive_spacing_falls_back_to_four_digits(self):
        anno = ContDescAnno()
        anno.ticklabel_space_major = 0.0
        assert anno.ticklabel_digits == 4


class TestTicksIndependentOfLabels:
    def test_ticks_are_exact_when_labels_are_rounded(self):
        """Digit=0 rounds every label to the same string; ticks must not care."""
        anno = make_anno((0.0, 1.0), margin=(0.0, 1.0))
        anno.ticklabel_floor = 0.0
        anno.ticklabel_space_major = 0.1
        anno.ticklabel_digits = 0  # deliberately too coarse

        # Every label collapses to "0" / "1" with digits=0 ...
        assert len(set(anno.ticklabels)) < len(anno.ticklabels)

        ticks = anno.ticks
        # ... but ticks stay at the true, unrounded positions.
        assert len(ticks) == 11
        np.testing.assert_allclose(ticks, np.linspace(0.0, 1.0, 11), atol=1e-12)
        assert np.all(np.diff(ticks) > 0)

    def test_tick_values_are_uniform_and_raw(self):
        anno = make_anno((0.0, 1.0))
        anno.ticklabel_space_major = 0.1
        values = anno._tick_values()

        assert values[0] == 0.0
        assert values[-1] == pytest.approx(1.0, abs=1e-12)
        np.testing.assert_allclose(np.diff(values), 0.1, atol=1e-12)

    def test_tick_values_do_not_accumulate_drift(self):
        """floor + k * step, not repeated += (which drifts on long axes)."""
        anno = make_anno((0.0, 1.0))
        anno.ticklabel_space_major = 0.1
        values = anno._tick_values()

        expected = np.arange(11) * 0.1
        np.testing.assert_array_equal(values, expected)

    def test_tick_values_snaps_negative_zero(self):
        anno = make_anno((-0.3, 0.3))
        anno.ticklabel_space_major = 0.1
        values = anno._tick_values()

        assert 0.0 in values
        zero = values[values == 0.0]
        assert zero.size == 1
        assert not np.signbit(zero[0])  # +0.0, never -0.0
        assert "-0.0" not in anno.ticklabels

    def test_non_positive_step_raises(self):
        anno = make_anno((0.0, 1.0))
        anno.ticklabel_space_major = 0.0
        with pytest.raises(ValueError):
            anno._tick_values()

    def test_ticks_stay_inside_margin(self):
        anno = make_anno((-0.7, 0.5), margin=(0.2, 0.8))
        anno.set_nice_ticks()

        ticks = anno.ticks
        assert ticks.min() >= 0.2 - 1e-12
        assert ticks.max() <= 0.8 + 1e-12
        # limit[0] lies exactly on the first tick -> maps to margin[0]
        assert ticks[0] == pytest.approx(0.2)
        assert ticks[-1] == pytest.approx(0.8)


class TestMicroampereRange:
    LIMIT = (-4.35e-6, 1.57e-5)

    def make(self):
        anno = make_anno(self.LIMIT)
        anno.set_nice_ticks()
        return anno

    def test_set_nice_ticks_spacing(self):
        anno = self.make()
        assert anno.ticklabel_floor == pytest.approx(-4e-6, abs=1e-18)
        assert anno.ticklabel_space_major == pytest.approx(2e-6, rel=1e-12)
        assert anno.ticklabel_space_minor == pytest.approx(4e-7, rel=1e-12)
        assert anno.ticklabel_digits == 6

    def test_labels(self):
        anno = self.make()
        labels = anno.ticklabels
        assert labels == [
            "-4e-06",
            "-2e-06",
            "0",
            "2e-06",
            "4e-06",
            "6e-06",
            "8e-06",
            "1e-05",
            "1.2e-05",
            "1.4e-05",
        ]
        # Not the old "0.0000" collapse.
        assert labels[2] == "0"
        assert len(set(labels)) == len(labels)
        assert all(label != "0.0000" for label in labels)

    def test_ticks_are_uniform(self):
        anno = self.make()
        ticks = anno.ticks

        assert len(ticks) == 10
        assert np.all(np.diff(ticks) > 0)
        np.testing.assert_allclose(np.diff(ticks), np.diff(ticks)[0], atol=1e-12)
        assert ticks.min() >= anno.margin[0]
        assert ticks.max() <= anno.margin[1]

    def test_ticks_correspond_to_raw_values(self):
        anno = self.make()
        raw = anno._tick_values()
        lo, hi = self.LIMIT
        expected = (raw - lo) / (hi - lo) * (
            anno.margin[1] - anno.margin[0]
        ) + anno.margin[0]
        np.testing.assert_allclose(anno.ticks, expected, atol=1e-12)

    def test_minor_ticks_are_uniform(self):
        anno = self.make()
        minor = anno.ticks_minor
        assert minor is not None
        assert np.all(np.diff(minor) > 0)
        np.testing.assert_allclose(
            np.diff(minor), np.diff(minor)[0], atol=1e-12
        )
        # 5 minor intervals per major interval.
        assert np.diff(minor)[0] == pytest.approx(
            np.diff(anno.ticks)[0] / 5, rel=1e-9
        )


class TestDecimalRange:
    def test_minus_point_seven_to_point_five(self):
        anno = make_anno((-0.7, 0.5))
        anno.set_nice_ticks()

        labels = anno.ticklabels
        assert labels == [
            "-0.7",
            "-0.6",
            "-0.5",
            "-0.4",
            "-0.3",
            "-0.2",
            "-0.1",
            "0.0",
            "0.1",
            "0.2",
            "0.3",
            "0.4",
            "0.5",
        ]
        # The old += loop could skip ticks; neither -0.4 nor 0.2 may vanish.
        assert "-0.4" in labels
        assert "0.2" in labels
        assert labels[-1] == "0.5"  # endpoint included
        assert "-0.0" not in labels

    def test_ticks_are_uniform(self):
        anno = make_anno((-0.7, 0.5))
        anno.set_nice_ticks()

        ticks = anno.ticks
        assert len(ticks) == 13
        np.testing.assert_allclose(np.diff(ticks), 0.8 / 12, atol=1e-12)


class TestNarrowOffsetRange:
    def test_labels_do_not_collapse(self):
        anno = make_anno((1.0000, 1.0005))
        anno.set_nice_ticks()

        labels = anno.ticklabels
        assert labels[0] != "1"
        assert labels == [
            "1.00000",
            "1.00005",
            "1.00010",
            "1.00015",
            "1.00020",
            "1.00025",
            "1.00030",
            "1.00035",
            "1.00040",
            "1.00045",
            "1.00050",
        ]
        assert len(set(labels)) == len(labels)

    def test_ticks_are_uniform(self):
        anno = make_anno((1.0000, 1.0005))
        anno.set_nice_ticks()

        ticks = anno.ticks
        assert len(ticks) == 11
        np.testing.assert_allclose(np.diff(ticks), 0.8 / 10, atol=1e-12)


class TestZeroRange:
    def test_zero_range_fallback(self):
        anno = make_anno((2.0, 2.0))
        anno.set_nice_ticks()

        assert anno.ticklabel_space_major == 1.0
        assert anno.ticklabel_space_minor == 0.2
        assert anno.ticklabel_floor == 2.0

    def test_zero_range_ticks_center(self):
        anno = make_anno((2.0, 2.0), margin=(0.25, 0.75))
        anno.set_nice_ticks()

        ticks = anno.ticks
        assert ticks.size >= 1
        np.testing.assert_allclose(ticks, 0.5)
        minor = anno.ticks_minor
        np.testing.assert_allclose(minor, 0.5)

    def test_set_nice_ticks_requires_limit(self):
        anno = ContDescAnno()
        with pytest.raises(AssertionError):
            anno.set_nice_ticks()

    def test_set_nice_ticks_requires_positive_target(self):
        anno = make_anno((0.0, 1.0))
        with pytest.raises(AssertionError):
            anno.set_nice_ticks(target_ticks=0)


class TestSetNiceTicks:
    def test_zero_floor_is_exactly_zero(self):
        anno = make_anno((1e-12, 0.08))
        anno.set_nice_ticks()
        assert anno.ticklabel_floor == 0.0
        assert not np.signbit(anno.ticklabel_floor)

    def test_spacing_is_one_two_or_five(self):
        for limit in [(0.0, 1.0), (0.0, 3.7), (-12.0, 87.0), (1e-5, 5e-5)]:
            anno = make_anno(limit)
            anno.set_nice_ticks()
            step = anno.ticklabel_space_major
            mantissa = step / 10.0 ** np.floor(np.log10(step))
            assert mantissa == pytest.approx(1.0) or mantissa == pytest.approx(
                2.0
            ) or mantissa == pytest.approx(5.0)
            assert anno.ticklabel_space_minor == pytest.approx(step / 5)

    def test_handles_numpy_limits(self):
        anno = make_anno(np.array([-0.7, 0.5]))
        anno.set_nice_ticks()
        labels = anno.ticklabels
        assert labels[0] == "-0.7"
        assert labels[-1] == "0.5"
