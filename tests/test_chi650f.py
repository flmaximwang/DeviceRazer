"""Synthetic-fixture unit tests for ``dvrazer.instruments.CH_Instruments.chi650f``."""

from __future__ import annotations

from pathlib import Path
import struct

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pytest

import dvrazer
from dvrazer.abstract.signal_1d import SegmentedSignal1D
from dvrazer.instruments import (
    CHI650FCV,
    CHI650FCVPlotArgs,
    CHI650FEIS,
    CHI650FImpedanceSpectrum,
    CHI650FVoltammegram,
    chi650f,
    chi650fCV,
    chi650fEIS,
)
from dvrazer.instruments.CH_Instruments.chi650f._bin import (
    CHI_BIN_MAGIC,
    assign_cv_segments,
    reconstruct_cv_potentials,
)


def _pack_chi_bin(
    *,
    short_tech: str,
    long_tech: str,
    tech_id: int,
    channel_index: int,
    n_points: int,
    dt: tuple[int, int, int, int, int, int],
    model_num: int,
    segments_int: int,
    payload: bytes,
    params_f32: dict[int, float],
    cycles: tuple[float, ...] = (1.0, 1.0, 1.0, 1.0, 1.0, 1.0),
    src_ref: str | None = None,
    software_version: str = "y1119",
    extra_shift_after_src: int = 0,
) -> bytes:
    header = bytearray()
    header += struct.pack("<I", CHI_BIN_MAGIC)
    header += struct.pack("<i", len(short_tech)) + short_tech.encode("ascii")
    header += struct.pack("<i", len(long_tech)) + long_tech.encode("ascii")
    pos = len(header)

    # Gap up to pos + 65, with software_version at pos + 28
    gap = bytearray(65)
    ver_bytes = software_version.encode("ascii")
    struct.pack_into("<i", gap, 28, len(ver_bytes))
    gap[32 : 32 + len(ver_bytes)] = ver_bytes
    header += gap

    if src_ref is not None:
        src_bytes = src_ref.encode("gbk")
        header += struct.pack("<ii", 1, len(src_bytes)) + src_bytes
    else:
        header += struct.pack("<i", 0)

    if extra_shift_after_src > 0:
        header += b"\x00" * extra_shift_after_src

    p = len(header)
    base = p - 98
    total_header = 1682 + base
    buf = bytearray(total_header)
    buf[: len(header)] = header

    struct.pack_into("<2i", buf, 586 + base, tech_id, channel_index)
    struct.pack_into("<i", buf, 606 + base, n_points)
    struct.pack_into("<i", buf, 614 + base, n_points)
    struct.pack_into("<6i", buf, 618 + base, *dt)
    struct.pack_into("<i", buf, 650 + base, model_num)
    struct.pack_into("<i", buf, 662 + base, segments_int)

    for rel_offset, value in params_f32.items():
        struct.pack_into("<f", buf, rel_offset + base, float(value))
    struct.pack_into("<6f", buf, 1178 + base, *cycles)

    return bytes(buf) + payload


def _make_eis_bin_and_txt(
    tmp_path: Path,
    stem: str = "eis_sample",
    *,
    src_ref: str | None = None,
    extra_shift: int = 0,
) -> tuple[Path, Path, np.ndarray]:
    freqs = np.geomspace(1e5, 0.1, 13)
    z_real = 12.0 + 45.0 / (1.0 + (freqs / 100.0) ** 2)
    z_imag = -45.0 * (freqs / 100.0) / (1.0 + (freqs / 100.0) ** 2)
    arr = np.column_stack([freqs, freqs, z_real, z_imag]).astype("<f4")

    bin_bytes = _pack_chi_bin(
        short_tech="IMP",
        long_tech="A.C. Impedance",
        tech_id=14,
        channel_index=5,
        n_points=len(freqs),
        dt=(2026, 12, 11, 18, 29, 49),
        model_num=650,
        segments_int=1,
        payload=arr.tobytes(),
        params_f32={
            1082: 0.21,
            1126: 2.0,
            1146: 0.005,
            1150: float(freqs[-1]),
            1166: 0.1,
            1170: 1e5,
        },
        cycles=(1.0, 1.0, 1.0, 1.0, 1.0, 1.0),
        src_ref=src_ref,
        extra_shift_after_src=extra_shift,
    )
    bin_path = tmp_path / f"{stem}.bin"
    bin_path.write_bytes(bin_bytes)

    lines = [
        "Dec. 11, 2026   18:29:49",
        "A.C. Impedance",
        f"File: {src_ref or ''}",
        "Instrument Model:  CHI650F",
        "Data Source:  Experiment",
        "Header: Sample EIS header",
        "Note: Sample note",
        "",
        "Init E (V) = 0.21",
        "High Frequency (Hz) = 1e+5",
        "Low Frequency (Hz) = 0.1",
        "Amplitude (V) = 0.005",
        "Quiet Time (sec) = 2",
        "Cycles (.1-1Hz) = 1",
        "Imp SF",
        "",
        'Freq/Hz, Z\'/ohm, Z"/ohm, Z/ohm, Phase/deg',
    ]
    for f_val, zr, zi in zip(freqs, z_real, z_imag):
        mag = float(np.hypot(zr, zi))
        phase = float(np.degrees(np.arctan2(zi, zr)))
        lines.append(f"{f_val:.4g}, {zr:.4g}, {zi:.4g}, {mag:.4g}, {phase:.4g}")

    txt_path = tmp_path / f"{stem}.txt"
    txt_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return bin_path, txt_path, arr.astype(float)


def _make_cv_bin_and_txt(
    tmp_path: Path,
    stem: str = "cv_sample",
    *,
    init_pn: str = "P",
    n_points: int = 85,
) -> tuple[Path, Path, np.ndarray, np.ndarray]:
    init_e = 0.0
    high_e = 0.02
    low_e = -0.02
    step = 0.001
    potentials = reconstruct_cv_potentials(
        n_points=n_points,
        init_e=init_e,
        high_e=high_e,
        low_e=low_e,
        init_pn=init_pn,
        sample_interval=step,
    )
    currents = (1e-4 * np.sin(2.0 * np.pi * np.arange(n_points) / 40.0)).astype("<f4")

    bin_bytes = _pack_chi_bin(
        short_tech="CV",
        long_tech="Cyclic Voltammetry",
        tech_id=0,
        channel_index=2,
        n_points=n_points,
        dt=(2026, 5, 11, 19, 49, 40),
        model_num=650,
        segments_int=20,
        payload=currents.tobytes(),
        params_f32={
            1082: init_e,
            1090: high_e,
            1094: low_e,
            1098: 0.02,
            1106: 1.0 if init_pn == "P" else 0.0,
            1110: 20.0,
            1118: step,
            1122: 1e-3,
            1126: 2.0,
        },
    )
    bin_path = tmp_path / f"{stem}.bin"
    bin_path.write_bytes(bin_bytes)

    lines = [
        "May 11, 2026   19:49:40",
        "Cyclic Voltammetry",
        "File: ",
        "Instrument Model:  CHI650F",
        "Header:",
        "Note:",
        "",
        f"Init E (V) = {init_e}",
        f"High E (V) = {high_e}",
        f"Low E (V) = {low_e}",
        f"Init P/N = {init_pn}",
        "Scan Rate (V/s) = 0.02",
        "Segment = 20",
        f"Sample Interval (V) = {step}",
        "Quiet Time (sec) = 2",
        "Sensitivity (A/V) = 1e-3",
        "",
        "Potential/V, Current/A",
    ]
    for pot, cur in zip(potentials, currents):
        lines.append(f"{pot:.3f}, {float(cur):.4e}")

    txt_path = tmp_path / f"{stem}.txt"
    txt_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return bin_path, txt_path, potentials, currents.astype(float)


# Realistic two-signal CV data: potential sweeps over [-0.7, 0.5] V, currents
# in the microampere range but with clearly different magnitudes per signal.
_CV_FULL_RANGES = (
    (-8.7e-7, 4.8e-6),
    (-4.35e-6, 1.57e-5),
)
_CV_SEGMENT_RANGES = (
    ((-8.7e-7, 2e-6), (2e-6, 4.8e-6)),
    ((-4.35e-6, 6e-6), (6e-6, 1.57e-5)),
)


def _make_cv_signal(name: str, segment_ranges) -> CHI650FVoltammegram:
    n_points = 40
    potential_up = np.linspace(-0.7, 0.5, n_points)
    potential_down = potential_up[::-1]
    currents = np.concatenate(
        [
            np.linspace(seg_range[0], seg_range[1], n_points)
            for seg_range in segment_ranges
        ]
    )
    data = pd.DataFrame(
        {
            "Potential (V)": np.concatenate([potential_up, potential_down]),
            "Current (A)": currents,
            "Segment": np.concatenate(
                [
                    np.full(n_points, 1, dtype=int),
                    np.full(n_points, 2, dtype=int),
                ]
            ),
        }
    )
    return CHI650FVoltammegram(data=data, name=name)


def _make_two_signal_cv(ax_size=(8, 6)) -> CHI650FCV:
    signals = [
        _make_cv_signal(f"cv_{i}", ranges)
        for i, ranges in enumerate(_CV_SEGMENT_RANGES, start=1)
    ]
    return CHI650FCV(
        signals=signals, plot_args=CHI650FCVPlotArgs(ax_size=ax_size)
    )


def _assert_distinct_uniform(positions) -> None:
    positions = np.asarray(positions, dtype=float)
    assert positions.size >= 2
    assert np.unique(np.round(positions, 12)).size == positions.size
    diffs = np.diff(positions)
    assert np.allclose(diffs, diffs[0])


def test_exports_and_aliases():
    assert dvrazer.chi650f is chi650f
    assert chi650fEIS is CHI650FEIS
    assert chi650fCV is CHI650FCV
    assert dvrazer.CHI650FEIS is CHI650FEIS
    assert dvrazer.CHI650FCV is CHI650FCV
    assert dvrazer.CHI650FImpedanceSpectrum is CHI650FImpedanceSpectrum
    assert dvrazer.CHI650FVoltammegram is CHI650FVoltammegram
    assert dvrazer.CHI650FCVPlotArgs is CHI650FCVPlotArgs


def test_eis_bin_and_txt_parity_and_metadata(tmp_path: Path):
    gbk_src = r"C:\Users\Lab\电化学数据\20261211\baseline.bin"
    bin_path, txt_path, expected = _make_eis_bin_and_txt(tmp_path, src_ref=gbk_src)

    sig_bin = chi650f.read_file(bin_path)
    sig_txt = chi650f.read_file(txt_path)

    assert isinstance(sig_bin, CHI650FImpedanceSpectrum)
    assert isinstance(sig_txt, CHI650FImpedanceSpectrum)
    assert sig_bin.technique == "EIS"
    assert sig_bin.timestamp == "2026-12-11T18:29:49"
    assert sig_bin.timestamp == sig_txt.timestamp
    assert sig_bin.instrument_model == "CHI650F"
    assert sig_bin.metadata["software_version"] == "y1119"
    assert sig_bin.source_ref == gbk_src
    assert sig_txt.metadata["header"] == "Sample EIS header"
    assert sig_txt.metadata["note"] == "Sample note"
    assert sig_txt.parameters["imp_sf"] is True
    assert sig_bin.parameters["init_e_v"] == pytest.approx(0.21)
    assert sig_bin.parameters["amplitude_v"] == pytest.approx(0.005)
    assert sig_bin.parameters["high_frequency_hz"] == pytest.approx(1e5)
    assert sig_bin.parameters["low_frequency_hz"] == pytest.approx(0.1)
    assert sig_bin.parameters["cycles"] == {".1-1Hz": 1}

    np.testing.assert_allclose(sig_bin.frequencies, expected[:, 0], rtol=1e-7)
    np.testing.assert_allclose(sig_bin.z_real, expected[:, 2], rtol=1e-7)
    np.testing.assert_allclose(sig_bin.z_imag, expected[:, 3], rtol=1e-7)
    np.testing.assert_allclose(sig_bin.impedance, expected[:, 2] + 1j * expected[:, 3], rtol=1e-7)
    np.testing.assert_allclose(sig_bin.magnitude, np.hypot(expected[:, 2], expected[:, 3]), rtol=1e-7)
    np.testing.assert_allclose(
        sig_bin.phase_deg, np.degrees(np.arctan2(expected[:, 3], expected[:, 2])), rtol=1e-7
    )

    df_derived = sig_bin.to_dataframe(include_derived=True)
    assert list(df_derived.columns) == [
        "Frequency (Hz)",
        "Z' (ohm)",
        'Z" (ohm)',
        "Z (ohm)",
        "Phase (deg)",
    ]

    # .txt uses 4-sig-fig scientific rounding
    np.testing.assert_allclose(sig_txt.z_real, sig_bin.z_real, rtol=1e-3)
    np.testing.assert_allclose(sig_txt.z_imag, sig_bin.z_imag, rtol=1e-3)


def test_cv_bin_and_txt_parity_both_directions(tmp_path: Path):
    for direction in ("P", "N"):
        bin_path, txt_path, pots, curs = _make_cv_bin_and_txt(
            tmp_path, stem=f"cv_{direction}", init_pn=direction, n_points=85
        )
        sig_bin = CHI650FVoltammegram.from_bin(bin_path)
        sig_txt = CHI650FVoltammegram.from_txt(txt_path)

        assert sig_bin.technique == "CV"
        assert sig_bin.timestamp == "2026-05-11T19:49:40"
        assert sig_bin.timestamp == sig_txt.timestamp
        assert sig_bin.parameters["init_pn"] == direction
        assert sig_bin.segments_configured == 20
        assert sig_bin.n_segments < 20
        assert sig_bin.segments == sig_txt.segments

        np.testing.assert_allclose(sig_bin.potentials, pots, atol=1e-9)
        np.testing.assert_allclose(sig_bin.potentials, sig_txt.potentials, atol=1e-9)
        np.testing.assert_allclose(sig_bin.currents, curs, rtol=1e-7)
        np.testing.assert_allclose(sig_txt.currents, curs, rtol=1e-3)
        np.testing.assert_array_equal(
            sig_bin.data["Segment"].to_numpy(),
            assign_cv_segments(pots),
        )

        seg2 = sig_bin.segment_data(2)
        assert not seg2.empty
        assert set(seg2["Segment"].unique()) == {2}
        with pytest.raises(KeyError):
            sig_bin.segment_data(999)


def test_shifted_header_resync_warning(tmp_path: Path):
    bin_path, _, expected = _make_eis_bin_and_txt(
        tmp_path, stem="shifted_eis", extra_shift=24
    )
    with pytest.warns(UserWarning, match="resynchronized"):
        sig = CHI650FImpedanceSpectrum.from_bin(bin_path)
    np.testing.assert_allclose(sig.z_real, expected[:, 2], rtol=1e-7)


def test_collections_mixed_inputs_folder_and_plotting(tmp_path: Path):
    eis_dir = tmp_path / "run_dir"
    eis_dir.mkdir()
    eis_bin, eis_txt, _ = _make_eis_bin_and_txt(eis_dir, stem="cell_a")
    cv_bin, cv_txt, _, _ = _make_cv_bin_and_txt(eis_dir, stem="cell_b")

    # Mixed .bin + .txt with duplicate stem deduplication
    eis_mixed = CHI650FEIS.from_exported_files([eis_bin, eis_txt, eis_bin])
    assert eis_mixed.signal_names == ["cell_a", "cell_a(1)", "cell_a(2)"]
    assert len(eis_mixed.metadata) == 3
    summary_df = eis_mixed.summary()
    assert list(summary_df["source_format"]) == ["bin", "txt", "bin"]

    # Dict mapping with custom labels
    eis_dict = CHI650FEIS.from_files({eis_bin: "Raw", eis_txt: "Exported"}, name="Compare")
    assert eis_dict.name == "Compare"
    assert eis_dict.signal_names == ["Raw", "Exported"]

    # Folder scanning skips mismatched techniques cleanly
    eis_folder = CHI650FEIS.from_folder(eis_dir, pattern="*.bin")
    assert eis_folder.signal_names == ["cell_a"]
    cv_folder = CHI650FCV.from_folder(eis_dir, pattern="*.bin")
    assert cv_folder.signal_names == ["cell_b"]

    with pytest.raises(ValueError, match="EIS"):
        CHI650FEIS.from_folder(eis_dir, pattern="*.bin", only_matching_technique=False)

    # Plotting EIS
    fig, _ = eis_mixed.plot_nyquist()
    plt.close(fig)
    fig, _ = eis_mixed.plot_bode()
    plt.close(fig)

    # Plotting CV & active segments
    cv_mixed = CHI650FCV.from_exported_files([cv_bin, cv_txt])
    cv_mixed.set_active_segments([1, 2])
    for mode in (0, 1, 2):
        fig, _ = cv_mixed.plot(mode=mode)
        plt.close(fig)

    # Empty collection should not crash
    empty_cv = CHI650FCV()
    assert empty_cv.summary().empty


def test_error_handling_and_validation(tmp_path: Path):
    eis_bin, eis_txt, _ = _make_eis_bin_and_txt(tmp_path, stem="eis_only")
    cv_bin, _, _, _ = _make_cv_bin_and_txt(tmp_path, stem="cv_only")

    with pytest.raises(ValueError, match="does not exist"):
        chi650f.read_file(tmp_path / "missing.bin")

    bad_ext = tmp_path / "data.csv"
    bad_ext.write_text("a,b\n1,2\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Unsupported CHI650F file extension"):
        chi650f.read_file(bad_ext)

    bad_magic = tmp_path / "bad_magic.bin"
    bad_magic.write_bytes(b"\x00" * 2000)
    with pytest.raises(ValueError, match="magic"):
        chi650f.read_bin(bad_magic)

    corrupted = tmp_path / "corrupted.bin"
    raw = bytearray(eis_bin.read_bytes())
    raw = raw[:-4]  # break payload length invariant
    corrupted.write_bytes(bytes(raw))
    with pytest.raises(ValueError, match="self-check failed"):
        chi650f.read_bin(corrupted)

    with pytest.raises(ValueError, match="expected 'CV'"):
        CHI650FVoltammegram.from_file(eis_bin)
    with pytest.raises(ValueError, match="expected 'EIS'"):
        CHI650FImpedanceSpectrum.from_file(cv_bin)
    with pytest.raises(ValueError, match="Expected a .bin file"):
        CHI650FEIS.from_bin(eis_txt)
    with pytest.raises(ValueError, match="Expected a .txt file"):
        CHI650FEIS.from_txt(eis_bin)


def test_cv_set_active_segments_all_restores_value_limits():
    cv = _make_two_signal_cv()
    sig_a, sig_b = cv.signals
    full_limits = (sig_a.value_annotation.limit, sig_b.value_annotation.limit)
    full_collection_limit = cv.value_annotation.limit
    assert full_limits[0] == pytest.approx(_CV_FULL_RANGES[0])
    assert full_limits[1] == pytest.approx(_CV_FULL_RANGES[1])
    assert full_collection_limit == pytest.approx((-4.35e-6, 1.57e-5))

    # int -> [1]: every signal narrows to its first segment and no TypeError.
    cv.set_active_segments(1)
    for sig in cv.signals:
        assert sig.active_segments == [1]
    assert sig_a.value_annotation.limit == pytest.approx(_CV_SEGMENT_RANGES[0][0])
    assert sig_b.value_annotation.limit == pytest.approx(_CV_SEGMENT_RANGES[1][0])
    assert cv.value_annotation.limit == pytest.approx((-4.35e-6, 6e-6))

    # "all" must restore the full limits.
    cv.set_active_segments("all")
    for sig, full_limit in zip(cv.signals, full_limits):
        assert sig.active_segments == "all"
        assert sig.value_annotation.limit == pytest.approx(full_limit)
    assert cv.value_annotation.limit == pytest.approx(full_collection_limit)

    # A mixed sequence: [1, 2] -> "all" -> 2 -> "all".
    cv.set_active_segments([1, 2])
    for sig, full_limit in zip(cv.signals, full_limits):
        assert sig.active_segments == [1, 2]
        assert sig.value_annotation.limit == pytest.approx(full_limit)

    cv.set_active_segments("all")
    for sig, full_limit in zip(cv.signals, full_limits):
        assert sig.active_segments == "all"
        assert sig.value_annotation.limit == pytest.approx(full_limit)

    cv.set_active_segments(2)
    for sig in cv.signals:
        assert sig.active_segments == [2]
    assert sig_a.value_annotation.limit == pytest.approx(_CV_SEGMENT_RANGES[0][1])
    assert sig_b.value_annotation.limit == pytest.approx(_CV_SEGMENT_RANGES[1][1])

    cv.set_active_segments("all")
    for sig, full_limit in zip(cv.signals, full_limits):
        assert sig.active_segments == "all"
        assert sig.value_annotation.limit == pytest.approx(full_limit)


def test_cv_set_active_segments_rejects_invalid_values():
    cv = _make_two_signal_cv()
    for bad_segments in ("none", "ALL", True, None, ["a"], [1.0], object()):
        with pytest.raises(ValueError):
            cv.set_active_segments(bad_segments)
    # Failed calls must not corrupt the active selection.
    cv.set_active_segments("all")
    for sig in cv.signals:
        assert sig.active_segments == "all"


def test_segmented_signal_set_active_segments_accepts_iterables():
    data = pd.DataFrame(
        {
            "Axis": np.arange(10.0),
            "Value": np.arange(10.0),
            "Segment": [1] * 5 + [2] * 5,
        }
    )
    sig = SegmentedSignal1D(data=data, name="raw")

    sig.set_active_segments((1, 2))
    assert sig.active_segments == [1, 2]

    sig.set_active_segments(np.array([2]))
    assert sig.active_segments == [2]

    sig.set_active_segments("all")
    assert sig.active_segments == "all"

    # Non-integer elements must be rejected with ValueError, not TypeError.
    with pytest.raises(ValueError):
        sig.set_active_segments(["a"])
    with pytest.raises(ValueError):
        sig.set_active_segments("none")
    with pytest.raises(ValueError):
        sig.set_active_segments(True)


def test_cv_two_signal_ticks_and_separate_layout():
    # A roomy axes keeps tick labels from colliding at label-rendering level.
    cv = _make_two_signal_cv(ax_size=(16, 12))
    cv.set_active_segments("all")
    sig_a, sig_b = cv.signals
    assert sig_a.value_annotation.limit == pytest.approx(_CV_FULL_RANGES[0])
    assert sig_b.value_annotation.limit == pytest.approx(_CV_FULL_RANGES[1])

    # Mode 0 uses the collection annotations for both axes.
    fig, ax = cv.plot(mode=0)
    _assert_distinct_uniform(ax.get_xticks())
    _assert_distinct_uniform(ax.get_yticks())
    ylabels = [tick.get_text() for tick in ax.get_yticklabels()]
    assert len(set(ylabels)) == len(ylabels)
    assert not any(label == "0.0000" for label in ylabels)
    plt.close(fig)

    # Mode 2 draws each signal with its own value annotation (ticks + labels).
    fig, axes = cv.plot(mode=2)
    used_axes = [ax for row in axes for ax in row if ax.lines]
    assert len(used_axes) == 2
    for ax, sig in zip(used_axes, cv.signals):
        _assert_distinct_uniform(ax.get_xticks())
        _assert_distinct_uniform(ax.get_yticks())
        ylabels = [tick.get_text() for tick in ax.get_yticklabels()]
        assert ylabels == sig.value_annotation.ticklabels
        assert len(set(ylabels)) == len(ylabels)
        assert not any(label == "0.0000" for label in ylabels)

    # Subplots must not overlap.
    rects = [ax.get_position() for ax in used_axes]
    for i in range(len(rects)):
        for j in range(i + 1, len(rects)):
            p, q = rects[i], rects[j]
            overlaps = not (
                p.x1 <= q.x0 or q.x1 <= p.x0 or p.y1 <= q.y0 or q.y1 <= p.y0
            )
            assert not overlaps

    # Rendered tick labels must not overlap either.
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    tick_boxes = []
    for ax in used_axes:
        for tick in list(ax.get_xticklabels()) + list(ax.get_yticklabels()):
            box = tick.get_window_extent(renderer=renderer)
            if box.width > 0 and box.height > 0:
                tick_boxes.append(box)
    for i in range(len(tick_boxes)):
        for j in range(i + 1, len(tick_boxes)):
            p, q = tick_boxes[i], tick_boxes[j]
            overlaps = not (
                p.x1 <= q.x0 or q.x1 <= p.x0 or p.y1 <= q.y0 or q.y1 <= p.y0
            )
            assert not overlaps
    plt.close(fig)


def test_cv_endpoint_markers_and_legend_modes():
    cv = _make_two_signal_cv(ax_size=(12, 9))

    # Mode 0: Start (filled) + End (hollow) on both signals, plus one Start/End legend pair.
    fig, ax = cv.plot(mode=0)
    # 2 main curves + 2 * 2 endpoint markers = 6 lines
    assert len(ax.lines) == 6
    legend_texts = [t.get_text() for t in ax.get_legend().get_texts()]
    assert legend_texts == ["cv_1", "cv_2", "Start", "End"]

    # Main curves are at indices where _dvrazer_endpoint_artists exists.
    curve_handles = [
        line for line in ax.lines if hasattr(line, "_dvrazer_endpoint_artists")
    ]
    assert len(curve_handles) == 2
    for curve in curve_handles:
        end_m, start_m = curve._dvrazer_endpoint_artists
        xdata = curve.get_xdata()
        ydata = curve.get_ydata()
        assert end_m.get_xdata()[0] == pytest.approx(xdata[-1])
        assert end_m.get_ydata()[0] == pytest.approx(ydata[-1])
        assert start_m.get_xdata()[0] == pytest.approx(xdata[0])
        assert start_m.get_ydata()[0] == pytest.approx(ydata[0])
        assert end_m.get_markerfacecolor() == "white"
        assert end_m.get_markeredgecolor() == curve.get_color()
        assert start_m.get_markerfacecolor() == curve.get_color()
        assert start_m.get_markersize() < end_m.get_markersize()
        assert start_m.get_zorder() > end_m.get_zorder()
    plt.close(fig)

    # Mode 1: legend on primary axes also gets Start / End proxy entries.
    fig1, axes1 = cv.plot(mode=1)
    assert [t.get_text() for t in axes1[0].get_legend().get_texts()] == [
        "cv_1",
        "cv_2",
        "Start",
        "End",
    ]
    assert sum(len(ax_i.lines) for ax_i in axes1) == 6
    plt.close(fig1)

    # Mode 2: each subplot gets its own main curve + Start + End markers.
    fig2, axes2 = cv.plot(mode=2)
    used_axes = [ax_i for row in axes2 for ax_i in row if ax_i.lines]
    assert len(used_axes) == 2
    for ax_i in used_axes:
        assert len(ax_i.lines) == 3
    plt.close(fig2)


def test_cv_endpoint_markers_follow_active_segments_and_options():
    cv = _make_two_signal_cv(ax_size=(12, 9))
    cv.set_active_segments(2)

    fig, ax = cv.plot(mode=0, show_direction=True)
    curve_handles = [
        line for line in ax.lines if hasattr(line, "_dvrazer_endpoint_artists")
    ]
    assert len(curve_handles) == 2
    for sig, curve in zip(cv.signals, curve_handles):
        seg2 = sig.segment_data(2)
        expected_x0 = float(
            sig.rescale(
                np.array([seg2["Potential (V)"].iloc[0]]),
                sig.get_axis_limit(),
                sig.get_axis_margin(),
            )[0]
        )
        expected_x1 = float(
            sig.rescale(
                np.array([seg2["Potential (V)"].iloc[-1]]),
                sig.get_axis_limit(),
                sig.get_axis_margin(),
            )[0]
        )
        end_m, start_m = curve._dvrazer_endpoint_artists
        assert start_m.get_xdata()[0] == pytest.approx(expected_x0)
        assert end_m.get_xdata()[0] == pytest.approx(expected_x1)
        # Only Segment 2 is active -> 1 direction arrow per curve.
        assert len(curve._dvrazer_direction_artists) == 1
    plt.close(fig)

    # All segments with show_direction=True -> 2 direction arrows per 2-segment curve.
    cv.set_active_segments("all")
    fig_dir, ax_dir = cv.plot(mode=0, show_direction=True)
    for curve in [
        line for line in ax_dir.lines if hasattr(line, "_dvrazer_endpoint_artists")
    ]:
        assert len(curve._dvrazer_direction_artists) == 2
    plt.close(fig_dir)

    # show_endpoints="start", "end", False, and show_endpoints_legend=False
    fig_start, ax_start = cv.plot(mode=0, show_endpoints="start")
    assert len(ax_start.lines) == 4
    assert [t.get_text() for t in ax_start.get_legend().get_texts()] == [
        "cv_1",
        "cv_2",
        "Start",
    ]
    plt.close(fig_start)

    fig_end, ax_end = cv.plot(mode=0, show_endpoints="end", show_endpoints_legend=False)
    assert len(ax_end.lines) == 4
    assert [t.get_text() for t in ax_end.get_legend().get_texts()] == [
        "cv_1",
        "cv_2",
    ]
    plt.close(fig_end)

    fig_off, ax_off = cv.plot(mode=0, show_endpoints=False)
    assert len(ax_off.lines) == 2
    assert [t.get_text() for t in ax_off.get_legend().get_texts()] == [
        "cv_1",
        "cv_2",
    ]
    plt.close(fig_off)

    with pytest.raises(ValueError):
        cv.plot(mode=0, show_endpoints="middle")

