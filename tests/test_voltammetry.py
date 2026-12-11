from __future__ import annotations

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pytest

import dvrazer
from dvrazer.concrete.voltammetry import (
    CVPeakResult,
    CVRedoxCoupleResult,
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


def _make_realistic_heme_cv(name: str = "1016M304") -> Voltammegram:
    """Synthetic polarographic CV matching the 4-segment heme redox profile."""
    # Segment 1: +0.21 -> +0.50 V (initial partial anodic sweep)
    e1 = np.round(np.linspace(0.21, 0.50, 291), 4)
    i1 = -2.0e-6 - 1.5e-6 * (e1 - 0.21)

    # Segment 2: +0.500 -> -0.500 V (full cathodic sweep with rising background + shoulder wave)
    e2 = np.round(np.linspace(0.500, -0.500, 1001), 4)
    bg2 = 2.0e-6 + 1.37e-5 * np.exp(-2.1 * (e2 + 0.15)) - 0.6e-6 * e2
    # Shift background linear locally near [-0.35, +0.20] + gaussian cathodic wave at -0.200 V (+1.17 uA)
    bg2 = 6.2e-6 - 1.77e-5 * e2 + 0.35e-5 * np.maximum(0.0, -0.36 - e2)
    wave2 = 1.17e-6 * np.exp(-0.5 * ((e2 - (-0.200)) / 0.028) ** 2)
    i2 = bg2 + wave2

    # Segment 3: -0.500 -> +0.499 V (full anodic sweep with cathodic switching decay + post plateau)
    e3 = np.round(np.linspace(-0.500, 0.499, 1000), 4)
    switching_tail = 1.4e-5 * np.exp(-(e3 + 0.500) / 0.07)
    bg3 = -3.30e-6 + 0.4e-6 * (e3 - 0.0)
    peak3 = -1.12e-6 * np.exp(-0.5 * ((e3 - 0.026) / 0.038) ** 2)
    i3 = switching_tail + bg3 + peak3

    # Segment 4: +0.500 -> -0.386 V (repeat cathodic sweep)
    e4 = np.round(np.linspace(0.500, -0.386, 887), 4)
    bg4 = 5.9e-6 - 1.65e-5 * e4
    wave4 = 1.16e-6 * np.exp(-0.5 * ((e4 - (-0.198)) / 0.028) ** 2)
    i4 = bg4 + wave4

    pot = np.concatenate([e1, e2, e3, e4])
    cur = np.concatenate([i1, i2, i3, i4])
    seg = np.concatenate(
        [
            np.full(len(e1), 1, dtype=int),
            np.full(len(e2), 2, dtype=int),
            np.full(len(e3), 3, dtype=int),
            np.full(len(e4), 4, dtype=int),
        ]
    )
    df = pd.DataFrame({"Potential (V)": pot, "Current (A)": cur, "Segment": seg})
    return Voltammegram(df, name=name)


def test_cv_reexports_and_segment_directions():
    assert dvrazer.CVPeakResult is CVPeakResult
    assert dvrazer.CVRedoxCoupleResult is CVRedoxCoupleResult

    cv = _make_realistic_heme_cv()
    assert cv.segment_direction(1) == "anodic"
    assert cv.segment_direction(2) == "cathodic"
    assert cv.segment_direction(3) == "anodic"
    assert cv.segment_direction(4) == "cathodic"
    assert cv.segments_by_direction("anodic") == [1, 3]
    assert cv.segments_by_direction("cathodic") == [2, 4]


def test_anodic_and_cathodic_peak_analysis_workflow():
    cv = _make_realistic_heme_cv()

    # Anodic peak (Segment 3): raw extremum, smoothed, and post-peak linear baseline
    raw_anodic = cv.find_anodic_peak(segment=3)
    assert raw_anodic.segment == 3
    assert raw_anodic.potential_v == pytest.approx(0.026, abs=0.002)
    assert raw_anodic.raw_current_a < -4.0e-6

    smooth_anodic = cv.find_anodic_peak(segment=3, smooth_window_v=0.021)
    assert smooth_anodic.potential_v == pytest.approx(0.026, abs=0.003)

    net_anodic = cv.find_anodic_peak(
        segment=3,
        baseline_windows=(0.28, 0.35),
        smooth_window_v=0.021,
    )
    assert net_anodic.potential_v == pytest.approx(0.026, abs=0.003)
    assert net_anodic.net_current_a == pytest.approx(-1.12e-6, rel=0.08)
    assert net_anodic.baseline_current_a is not None

    # Cathodic peak (Segment 2 & 4): raw argmax hits boundary, two-sided baseline isolates wave
    raw_bound_e, _ = cv.get_peak_between(-0.5, 0.5, segment=2, kind="max")
    assert raw_bound_e == pytest.approx(-0.500, abs=0.002)

    cath2 = cv.find_cathodic_peak(
        segment=2,
        baseline_windows=[(0.10, 0.20), (-0.35, -0.25)],
    )
    cath4 = cv.find_cathodic_peak(
        segment=4,
        baseline_windows=[(0.10, 0.20), (-0.35, -0.25)],
    )
    assert cath2.potential_v == pytest.approx(-0.200, abs=0.004)
    assert cath2.net_current_a == pytest.approx(1.17e-6, rel=0.08)
    assert cath4.potential_v == pytest.approx(-0.198, abs=0.004)
    assert cath4.net_current_a == pytest.approx(1.16e-6, rel=0.08)

    # Derivative shoulder & inflection points
    d2_peak = cv.find_cathodic_peak(
        segment=2,
        potential_range=(-0.30, -0.05),
        method="d2",
    )
    d1_peak = cv.find_cathodic_peak(
        segment=2,
        potential_range=(-0.30, -0.05),
        method="d1",
    )
    # Shoulder bend (d2) and steepest slope (d1) sit on the rising flank above Epc (-0.200 V).
    assert -0.21 < d2_peak.potential_v < -0.14
    assert d2_peak.potential_v <= d1_peak.potential_v < -0.10

    # Redox couple cross-check (Delta Ep, E0', |Ipa/Ipc|)
    couple = cv.analyze_redox_couple(
        anodic_baseline=(0.28, 0.35),
        cathodic_baseline=[(0.10, 0.20), (-0.35, -0.25)],
        smooth_window_v=0.021,
    )
    assert couple.anodic.segment == 3  # full-span anodic segment auto-selected
    assert couple.cathodic.segment == 2  # full-span cathodic segment auto-selected
    assert couple.delta_ep_v == pytest.approx(0.226, abs=0.006)
    assert couple.delta_ep_mv == pytest.approx(226.0, abs=6.0)
    assert couple.formal_potential_v == pytest.approx(-0.087, abs=0.004)
    assert couple.net_current_ratio == pytest.approx(1.12 / 1.17, rel=0.10)


def test_subtract_control_and_collection_analysis_and_iupac():
    holo = _make_realistic_heme_cv("1016M304")
    # Control (apo) lacks the heme peaks and covers a slightly narrower potential window
    e3_ctrl = np.round(np.linspace(-0.400, 0.450, 426), 4)
    i3_ctrl = (
        1.4e-5 * np.exp(-(e3_ctrl + 0.500) / 0.07)
        - 3.30e-6
        + 0.4e-6 * (e3_ctrl - 0.0)
    )
    ctrl_df = pd.DataFrame(
        {
            "Potential (V)": e3_ctrl,
            "Current (A)": i3_ctrl,
            "Segment": np.full(len(e3_ctrl), 3, dtype=int),
        }
    )
    apo = Voltammegram(ctrl_df, name="1016M303")
    diff = holo.subtract_control(apo, segments=3)
    assert diff.segments == [3]
    assert diff.data["Potential (V)"].min() >= -0.400
    assert diff.data["Potential (V)"].max() <= 0.450
    diff_peak = diff.find_anodic_peak(segment=3)
    assert diff_peak.potential_v == pytest.approx(0.026, abs=0.003)
    assert diff_peak.net_current_a == pytest.approx(-1.12e-6, rel=0.05)

    # Collection-level summary DataFrames and peak overlay plotting
    col = VoltammegramCollection([holo], name="Heme CV")
    peaks_df = col.find_cv_peaks(
        kind="anodic",
        baseline_windows=(0.28, 0.35),
        smooth_window_v=0.021,
    )
    assert list(peaks_df.index) == ["1016M304"]
    assert peaks_df.loc["1016M304", "potential_v"] == pytest.approx(0.026, abs=0.003)

    couples_df = col.analyze_redox_couples(
        anodic_baseline=(0.28, 0.35),
        cathodic_baseline=[(0.10, 0.20), (-0.35, -0.25)],
        smooth_window_v=0.021,
    )
    assert list(couples_df.index) == ["1016M304"]
    assert couples_df.loc["1016M304", "delta_ep_mv"] == pytest.approx(226.0, abs=6.0)

    fig, ax = col.plot(mode=0)
    couple = holo.analyze_redox_couple(
        anodic_baseline=(0.28, 0.35),
        cathodic_baseline=[(0.10, 0.20), (-0.35, -0.25)],
    )
    artists = holo.plot_peak_result(ax, couple.cathodic, color="C3")
    assert len(artists) == 3  # baseline, drop line, point marker
    plt.close(fig)

    # IUPAC convention flips anodic/cathodic signs
    iupac_df = holo.data.copy()
    iupac_df.iloc[:, 1] = -iupac_df.iloc[:, 1]
    iupac_cv = Voltammegram(iupac_df, name="IUPAC")
    iupac_couple = iupac_cv.analyze_redox_couple(
        anodic_baseline=(0.28, 0.35),
        cathodic_baseline=[(0.10, 0.20), (-0.35, -0.25)],
        convention="iupac",
    )
    assert iupac_couple.anodic.net_current_a > 0
    assert iupac_couple.cathodic.net_current_a < 0
    assert iupac_couple.delta_ep_v == pytest.approx(0.226, abs=0.006)

