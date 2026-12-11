"""
Regression tests for the collection layout and tick spacing.

Covers three behaviours of :class:`~dvrazer.abstract.signal_1d_collection.Signal1DCollection`:

- **Value scale isolation** --- ``set_default_annotations()`` must keep each
  continuous signal's own ``value_annotation.limit`` while the collection
  annotation holds the union.  Mode 0 overlays every signal on the shared
  collection y-scale (borrowing it only while drawing), so subsequent
  ``plot(mode=1)`` / ``plot(mode=2)`` calls still see the per-signal limits.
  ``plot_args.align_value_limits = True`` opts into aligning the per-signal
  limits to the union instead.
- **1/2/5 "nice" ticks** --- the axis (and, per signal, the value) tick
  spacing is a 1/2/5 multiple with a floor aligned to the limit, and the minor
  spacing is exactly one fifth of the major spacing.
- **Subplot gaps in mode 2** --- a fixed ``ax_size`` layout measures the
  interior horizontal / vertical gap needed by the tick labels and axis
  labels, so a column never overlaps the previous column's data area; the
  user can also force ``wspace_cm`` / ``hspace_cm`` explicitly.

The tests use the ``Agg`` backend (no display needed) and close every figure.
"""

import math
import sys

sys.path.append("..")

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pytest

from dvrazer.abstract.display import _DEFAULT_HSPACE_CM, _DEFAULT_WSPACE_CM
from dvrazer.abstract.signal_1d import ContinuousSignal1D
from dvrazer.abstract.signal_1d_collection import (
    ContinuousSignal1DCollection,
    Signal1DCollection,
)

#: Shared x range for the two otherwise dissimilar signals.
AXIS = [-0.7, -0.1, 0.5]

#: (name, values) pairs with deliberately very different y ranges (absorbance
#: data in the 1e-6 .. 1e-5 range, so tick formatting matters too).
SIGNAL_SPECS = [
    ("sample a", [-8.7e-7, 0.0, 4.8e-6]),
    ("sample b", [-4.35e-6, 0.0, 1.57e-5]),
]

LOW_SIGNAL_LIMIT = (-8.7e-7, 4.8e-6)
HIGH_SIGNAL_LIMIT = (-4.35e-6, 1.57e-5)
UNION_VALUE_LIMIT = (-4.35e-6, 1.57e-5)


def make_continuous_signal(
    name: str, values: list[float], axis: list[float] = AXIS
) -> ContinuousSignal1D:
    """Build a ``ContinuousSignal1D`` with the shared axis and given values."""
    data = pd.DataFrame({"axis": axis, "value": values})
    return ContinuousSignal1D.from_data(
        data=data,
        name=name,
        axis_name="Wavelength",
        axis_unit="nm",
        value_name="Absorbance",
        value_unit="AU",
    )


def make_collection(
    specs=SIGNAL_SPECS, collection_cls=ContinuousSignal1DCollection
):
    """Build a collection from ``(name, values)`` specs."""
    signals = [make_continuous_signal(name, values) for name, values in specs]
    return collection_cls.from_similar_signals(signals, name="test collection")


def nice_tick_parameters(annotation) -> tuple[float, float]:
    """Return ``(major, minor)`` tick spacings of a continuous annotation."""
    return annotation.ticklabel_space_major, annotation.ticklabel_space_minor


def assert_nice_ticks(annotation) -> None:
    """Assert that ``annotation`` carries a valid 1/2/5 tick configuration."""
    lo, hi = annotation.limit
    major, minor = nice_tick_parameters(annotation)
    assert major is not None and major > 0
    assert minor is not None and minor > 0
    # Minor ticks are exactly one fifth of the major tick spacing.
    assert minor == pytest.approx(major / 5, rel=1e-9)
    # The major step is a 1/2/5 multiple of a power of ten.
    mantissa = major / 10 ** math.floor(math.log10(major))
    assert round(mantissa, 6) in (1.0, 2.0, 5.0), (
        f"tick step {major} is not a 1/2/5 nice number"
    )
    # The floor is the first multiple of the step at or above the lower limit.
    expected_floor = math.ceil(lo / major - 1e-9) * major
    assert annotation.ticklabel_floor == pytest.approx(expected_floor, rel=1e-9)
    assert annotation.ticklabel_floor >= lo - 1e-12
    # Raw tick values are evenly spaced by the major step and inside the range.
    values = annotation._tick_values()
    assert values.size > 1
    assert np.allclose(np.diff(values), major, rtol=1e-9)
    assert values[0] == pytest.approx(annotation.ticklabel_floor, rel=1e-9)
    assert values[0] >= lo - 1e-12
    assert values[-1] <= hi + major  # floor + n * step may end just past hi
    assert len(annotation.ticklabels) == values.size
    # ``ticks`` exposes the same positions normalized onto [0, 1].
    normalized = np.asarray(annotation.ticks, dtype=float)
    assert normalized.size == values.size
    assert np.allclose(np.diff(normalized), major / (hi - lo), rtol=1e-9)


@pytest.fixture(autouse=True)
def close_figures():
    """Make sure no figure leaks between tests."""
    plt.close("all")
    yield
    plt.close("all")


class TestValueLimitsStayPerSignal:
    """``set_default_annotations`` must not flatten the per-signal y scales."""

    def test_each_signal_keeps_its_own_value_limit(self):
        collection = make_collection()
        collection.set_default_annotations()
        signal_a, signal_b = collection.signals
        assert signal_a.value_annotation.limit == pytest.approx(LOW_SIGNAL_LIMIT)
        assert signal_b.value_annotation.limit == pytest.approx(HIGH_SIGNAL_LIMIT)
        # The collection annotation holds the union of every signal.
        assert collection.value_annotation.limit == pytest.approx(UNION_VALUE_LIMIT)

    def test_axis_limits_are_aligned_to_the_union(self):
        collection = make_collection()
        collection.set_default_annotations()
        assert collection.axis_annotation.limit == pytest.approx((-0.7, 0.5))
        for signal in collection.signals:
            assert signal.axis_annotation.limit == pytest.approx((-0.7, 0.5))

    def test_mode_0_uses_the_union_scale_without_mutating_signal_limits(self):
        collection = make_collection()
        collection.set_default_annotations()
        signal_a, signal_b = collection.signals

        fig, ax = collection.plot(mode=0)

        # The temporary borrow during plot_at must be restored afterwards.
        assert signal_a.value_annotation.limit == pytest.approx(LOW_SIGNAL_LIMIT)
        assert signal_b.value_annotation.limit == pytest.approx(HIGH_SIGNAL_LIMIT)

        # The collection scale is what the shared y axis shows.
        assert ax.get_ylim() == pytest.approx((0.0, 1.0))
        assert [t.get_text() for t in ax.get_yticklabels()] == list(
            collection.value_annotation.ticklabels
        )

        # Both lines are drawn on the union scale: the narrower signal does not
        # span the whole [0, 1] range (it would with its own limit), while the
        # widest signal does.
        line_a, line_b = ax.get_lines()[:2]
        values_a = np.asarray(line_a.get_ydata(), dtype=float)
        values_b = np.asarray(line_b.get_ydata(), dtype=float)
        assert values_a.min() > 0.1
        assert values_a.max() < 0.6
        assert values_b.min() == pytest.approx(0.0, abs=1e-9)
        assert values_b.max() == pytest.approx(1.0, abs=1e-9)
        assert values_a.min() >= 0.0 and values_a.max() <= 1.0

    def test_mode_0_with_align_value_limits_false_uses_each_own_scale(self):
        collection = make_collection()
        collection.plot_args.align_value_limits = False
        collection.set_default_annotations()
        signal_a, signal_b = collection.signals

        fig, ax = collection.plot(mode=0)

        assert signal_a.value_annotation.limit == pytest.approx(LOW_SIGNAL_LIMIT)
        line_a = ax.get_lines()[0]
        values_a = np.asarray(line_a.get_ydata(), dtype=float)
        # Without borrowing, every signal fills the whole [0, 1] band.
        assert values_a.min() == pytest.approx(0.0, abs=1e-9)
        assert values_a.max() == pytest.approx(1.0, abs=1e-9)

    def test_align_value_limits_true_aligns_signals_to_the_union(self):
        collection = make_collection()
        collection.plot_args.align_value_limits = True
        collection.set_default_annotations()

        collection_annotation = collection.value_annotation
        assert collection_annotation.limit == pytest.approx(UNION_VALUE_LIMIT)
        for signal in collection.signals:
            annotation = signal.value_annotation
            assert annotation.limit == pytest.approx(UNION_VALUE_LIMIT)
            assert annotation.ticklabel_floor == pytest.approx(
                collection_annotation.ticklabel_floor
            )
            assert annotation.ticklabel_space_major == pytest.approx(
                collection_annotation.ticklabel_space_major
            )
            assert annotation.ticklabel_space_minor == pytest.approx(
                collection_annotation.ticklabel_space_minor
            )

    def test_default_none_keeps_signal_values_unaligned(self):
        collection = make_collection(SIGNAL_SPECS, Signal1DCollection)
        collection.set_default_annotations()
        assert collection.plot_args.align_value_limits is None
        assert collection.signals[0].value_annotation.limit == pytest.approx(
            LOW_SIGNAL_LIMIT
        )
        assert collection.value_annotation.limit == pytest.approx(UNION_VALUE_LIMIT)


class TestNiceTicks:
    """The axis and value ticks use 1/2/5 "nice" steps."""

    def test_collection_axis_ticks_are_nice(self):
        collection = make_collection()
        collection.set_default_annotations()
        assert_nice_ticks(collection.axis_annotation)
        # x range [-0.7, 0.5] -> 1.2 / 10 = 0.12 -> nice step 0.1.
        assert collection.axis_annotation.ticklabel_space_major == pytest.approx(0.1)
        for signal in collection.signals:
            assert_nice_ticks(signal.axis_annotation)
            # Modes 1 / 2 draw the per-signal axis annotation: identical ticks.
            assert signal.axis_annotation.ticklabel_space_major == pytest.approx(0.1)
            assert signal.axis_annotation.ticklabel_floor == pytest.approx(-0.7)

    def test_collection_value_ticks_are_nice(self):
        collection = make_collection()
        collection.set_default_annotations()
        assert_nice_ticks(collection.value_annotation)
        # union range 2.005e-5 / 10 -> nice step 2e-6, floor -4e-6.
        assert collection.value_annotation.ticklabel_space_major == pytest.approx(
            2e-6, rel=1e-6
        )
        assert collection.value_annotation.ticklabel_floor == pytest.approx(
            -4e-6, rel=1e-6
        )

    def test_per_signal_value_ticks_are_nice(self):
        collection = make_collection()
        collection.set_default_annotations()
        for signal in collection.signals:
            assert_nice_ticks(signal.value_annotation)

    def test_constant_value_range_falls_back_to_unit_spacing(self):
        collection = make_collection(
            [("flat", [2.0, 2.0, 2.0])], Signal1DCollection
        )
        collection.set_default_annotations()
        annotation = collection.signals[0].value_annotation
        assert annotation.ticklabel_space_major == pytest.approx(1.0)
        assert annotation.ticklabel_space_minor == pytest.approx(0.2)
        assert collection.value_annotation.ticklabel_space_major == pytest.approx(1.0)
        assert collection.value_annotation.ticklabel_space_minor == pytest.approx(0.2)


def get_renderer(fig):
    """Return a renderer after making sure the figure has been drawn."""
    fig.canvas.draw()
    return fig.canvas.get_renderer()


class TestMode2Layout:
    """Mode 2 with a fixed ``ax_size`` must reserve room for labels."""

    def test_columns_do_not_overlap_and_labels_stay_left_of_next_axes(self):
        collection = make_collection()
        collection.set_default_annotations()

        collection.plot_args.ax_size = (8, 6)
        fig, axes = collection.plot(mode=2, row=1, col=2)

        assert len(axes) == 1
        assert len(axes[0]) == 2
        ax_left, ax_right = axes[0]
        renderer = get_renderer(fig)

        # The data areas themselves never overlap.
        left_bb = ax_left.get_window_extent(renderer)
        right_bb = ax_right.get_window_extent(renderer)
        assert right_bb.x0 > left_bb.x1

        # Column 1's tick labels and y axis label must stay clear of column 0.
        for label in ax_right.get_yticklabels():
            if not label.get_text():
                continue
            assert label.get_window_extent(renderer).x0 >= left_bb.x1
        assert ax_right.yaxis.label.get_window_extent(renderer).x0 >= left_bb.x1

        # A measured gap was stored on the plot args (never left as a default).
        assert collection.plot_args.wspace_cm is not None
        assert collection.plot_args.wspace_cm >= 0.5
        # A single row needs no vertical gap.
        assert collection.plot_args.hspace_cm is None

    def test_rows_are_separated_so_xlabel_stays_above_next_title(self):
        specs = SIGNAL_SPECS + [("sample c", [-2e-6, 5e-6, 1.2e-5])]
        collection = make_collection(specs)
        collection.set_default_annotations()

        # 3 signals default to a 2 x 2 grid (row 0 is the top row).
        collection.plot_args.ax_size = (8, 6)
        fig, axes = collection.plot(mode=2)

        assert len(axes) == 2
        top_ax, bottom_ax = axes[0][0], axes[1][0]
        renderer = get_renderer(fig)

        top_bb = top_ax.get_window_extent(renderer)
        bottom_bb = bottom_ax.get_window_extent(renderer)
        assert bottom_bb.y1 < top_bb.y0

        xlabel_bb = top_ax.xaxis.label.get_window_extent(renderer)
        title_bb = bottom_ax.title.get_window_extent(renderer)
        assert xlabel_bb.y0 >= title_bb.y1

        assert collection.plot_args.hspace_cm is not None
        assert collection.plot_args.hspace_cm >= 0.5
        assert collection.plot_args.wspace_cm is not None
        assert collection.plot_args.wspace_cm >= 0.5

    def test_explicit_wspace_and_hspace_are_honoured(self):
        specs = SIGNAL_SPECS + [("sample c", [-2e-6, 5e-6, 1.2e-5])]
        collection = make_collection(specs)
        collection.set_default_annotations()
        collection.plot_args.wspace_cm = 3.0
        collection.plot_args.hspace_cm = 2.5

        collection.plot_args.ax_size = (4, 3)
        fig, axes = collection.plot(mode=2)

        assert collection.plot_args.wspace_cm == pytest.approx(3.0)
        assert collection.plot_args.hspace_cm == pytest.approx(2.5)
        renderer = get_renderer(fig)
        fig_w_in = fig.get_figwidth()
        fig_h_in = fig.get_figheight()
        # Axes are placed in a figure whose size includes the requested gaps,
        # so the gaps convert back to exactly the requested centimetres.
        left_bb = axes[0][0].get_window_extent(renderer)
        right_bb = axes[0][1].get_window_extent(renderer)
        gap_cm = (right_bb.x0 - left_bb.x1) / fig.dpi * 2.54
        assert gap_cm == pytest.approx(3.0, abs=1e-6)
        top_bb = axes[0][0].get_window_extent(renderer)
        bottom_bb = axes[1][0].get_window_extent(renderer)
        vgap_cm = (top_bb.y0 - bottom_bb.y1) / fig.dpi * 2.54
        assert vgap_cm == pytest.approx(2.5, abs=1e-6)
        assert fig_w_in > 0 and fig_h_in > 0

    def test_mode_2_does_not_leak_default_gaps_when_axis_size_is_auto(self):
        collection = make_collection()
        collection.set_default_annotations()
        collection.plot(mode=2, row=1, col=2)
        # No fixed ax_size: no measurement, so nothing was forced.
        assert collection.plot_args.wspace_cm is None
        assert collection.plot_args.hspace_cm is None

    def test_default_gap_constants(self):
        assert _DEFAULT_WSPACE_CM == pytest.approx(2.2)
        assert _DEFAULT_HSPACE_CM == pytest.approx(1.6)
