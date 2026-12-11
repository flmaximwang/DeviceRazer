from __future__ import annotations

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pytest

import dvrazer
from dvrazer.concrete.voltammetry import (
    Voltammegram,
    VoltammegramCollection,
    VoltammegramPlotArgs,
)


def _make_base_cv() -> VoltammegramCollection:
    pot_1 = np.linspace(-0.4, 0.6, 40)
    pot_2 = np.linspace(0.6, -0.4, 40)
    pot = np.concatenate([pot_1, pot_2])
    seg = np.concatenate([np.ones(40, dtype=int), np.full(40, 2, dtype=int)])
    cur_a = np.sin(np.linspace(0.0, 2.0 * np.pi, len(pot))) * 1e-5
    cur_b = np.cos(np.linspace(0.0, 2.0 * np.pi, len(pot))) * 2e-5
    df_a = pd.DataFrame({"Potential (V)": pot, "Current (A)": cur_a, "Segment": seg})
    df_b = pd.DataFrame({"Potential (V)": pot, "Current (A)": cur_b, "Segment": seg})
    return VoltammegramCollection(
        [Voltammegram(df_a, name="base_a"), Voltammegram(df_b, name="base_b")],
        name="Base CV",
    )


def test_voltammegram_plot_args_reexported():
    assert dvrazer.VoltammegramPlotArgs is VoltammegramPlotArgs


def test_base_voltammegram_collection_endpoint_markers_and_direction():
    cv = _make_base_cv()
    assert isinstance(cv.plot_args, VoltammegramPlotArgs)

    fig, ax = cv.plot(mode=0, show_direction=True)
    assert len(ax.lines) == 6
    assert [t.get_text() for t in ax.get_legend().get_texts()] == [
        "base_a",
        "base_b",
        "Start",
        "End",
    ]
    curves = [line for line in ax.lines if hasattr(line, "_dvrazer_endpoint_artists")]
    assert len(curves) == 2
    for curve in curves:
        assert len(curve._dvrazer_endpoint_artists) == 2
        assert len(curve._dvrazer_direction_artists) == 2
    plt.close(fig)

    empty = VoltammegramCollection()
    assert len(empty.signals) == 0


def test_base_voltammegram_invalid_endpoint_mode():
    cv = _make_base_cv()
    with pytest.raises(ValueError):
        cv.plot(mode=0, show_endpoints="bad")


def test_cv_negative_current_on_top_by_default_and_override():
    cv = _make_base_cv()
    assert cv.plot_args.invert_y is True

    # Mode 0: negative y ticks appear visually above positive y ticks.
    fig0, ax0 = cv.plot(mode=0)
    assert ax0.get_ylim() == (1.0, 0.0)
    assert ax0.yaxis_inverted()
    fig0.canvas.draw()
    ytick_positions = [
        (float(tick.get_text()), tick.get_window_extent().y0)
        for tick in ax0.get_yticklabels()
        if tick.get_text()
    ]
    min_label, min_px_y = min(ytick_positions, key=lambda item: item[0])
    max_label, max_px_y = max(ytick_positions, key=lambda item: item[0])
    assert min_label < max_label
    assert min_px_y > max_px_y
    plt.close(fig0)

    # Mode 1: primary and twin y-axes are both inverted.
    fig1, axes1 = cv.plot(mode=1)
    assert all(ax_i.get_ylim() == (1.0, 0.0) for ax_i in axes1)
    plt.close(fig1)

    # Mode 2: all subplots are inverted.
    fig2, axes2 = cv.plot(mode=2)
    for row in axes2:
        for ax_i in row:
            assert ax_i.get_ylim() == (1.0, 0.0)
    plt.close(fig2)

    # One-off override invert_y=False leaves plot_args.invert_y unchanged.
    fig_up, ax_up = cv.plot(mode=0, invert_y=False)
    assert ax_up.get_ylim() == (0.0, 1.0)
    assert not ax_up.yaxis_inverted()
    assert cv.plot_args.invert_y is True
    plt.close(fig_up)
