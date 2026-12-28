"""Tests for Applied Photophysics Chirascan ``.dsx`` parsing and ``CDSpectrum``."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import struct

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pytest

from dvrazer import AbsorbSpec, CDSpectrum, CDSpectrumCollection, Spectrum
from dvrazer.instruments import ChirascanScan, ChirascanScanPlotArgs, chirascan
from dvrazer.instruments.AppliedPhotophysics.chirascan import (
    load_cd_collection,
    parse_dsx,
    parse_dsx_bytes,
    read_dsx,
    read_file,
)

REAL_DSX = Path("/Users/maxim/Downloads/8DH2-0Zn00001.dsx")


def _build_dsx(
    *,
    channels: list[str] | None = None,
    axes: list[tuple[str, np.ndarray]] | None = None,
    data: np.ndarray | None = None,
    metadata: list[str] | None = None,
    misc: list[str] | None = None,
    extra_pre_meta: bytes = b"",
    include_log: bool = True,
    trailer: bytes = b"\x6d\x91\x15\x84",
) -> bytes:
    """Serialize a valid ``ProBinaryX`` ``.dsx`` binary payload for tests."""
    if channels is None:
        channels = [
            "CircularDichroism -autopm -mdeg -autoabs -autoscale",
            "HV",
            "Absorbance",
            "SE",
            "Temperature",
        ]
    if axes is None:
        wl = np.array([260.0, 240.0, 222.0, 208.0, 200.0], dtype=np.float32)
        axes = [("Wavelength -en 1.000000 -ex 1.000000 -iter -range", wl)]
    if data is None:
        data = np.array(
            [
                [-0.5, -3.5, -22.5, -32.0, -10.0],  # CircularDichroism (mdeg)
                [395.0, 392.0, 456.0, 550.0, 720.0],  # HV (V)
                [0.01, 0.02, 0.20, 0.34, 0.66],  # Absorbance
                [0.05, 0.04, 0.08, 0.11, 0.30],  # SE (mdeg)
                [24.6, 24.6, 24.6, 24.6, 24.6],  # Temperature (C)
            ],
            dtype=np.float32,
        )
    if metadata is None:
        metadata = [
            "#User: CD",
            "#Date: 2024/09/23",
            "#Instrument: 0602",
            "#DetectorType: LAAPD",
            "#Time per point: 0.5 s",
            "#Description: Synthetic Sample",
            "#Concentration: 10 uM",
            "#Pathlength: 1 mm",
            "#Temperature: 24.61 C",
        ]
    if misc is None:
        misc = ["Misc_AutoShutter:1"]

    parts: list[bytes] = [
        b"ProBinaryX\nMon Sep 23 14:58:14 2024\x00",
        b"\x00\x01",
        b"{F4380A17-A7F1-4ba4-AB49-B23E6972377F}\x00",
        b"Mon Sep 23 14:58:14 2024\n\x00",
    ]
    pre_meta = (
        b"\x00\x01\x01"
        + b"\x00" * 6
        + struct.pack("<IIffII", 1, 0, float(axes[-1][1][0]), float(axes[-1][1][-1]), 1, 0)
        + extra_pre_meta
    )
    parts.append(pre_meta)

    parts.append(struct.pack("<I", len(metadata)))
    parts.extend(line.encode("latin1") + b"\x00" for line in metadata)

    parts.append(struct.pack("<I", len(misc)))
    parts.extend(line.encode("latin1") + b"\x00" for line in misc)

    parts.append(struct.pack("<I", len(channels)))
    parts.extend(ch.encode("latin1") + b"\x00" for ch in channels)

    parts.append(struct.pack("<I", len(axes)))
    for ax_spec, coords in axes:
        arr = np.asarray(coords, dtype="<f4")
        parts.append(ax_spec.encode("latin1") + b"\x00")
        parts.append(struct.pack("<I", len(arr)) + arr.tobytes())

    payload = np.asarray(data, dtype="<f4").tobytes()
    parts.append(struct.pack("<I", len(payload)) + payload)

    if include_log:
        parts.append(struct.pack("<I", 1))
        parts.append(b"\x00")
        parts.append(b"DataStore initialized :\x00")
        parts.append(b"DataStore created and initialized for data acquisition.\r\n\x00")
        parts.append(struct.pack("<9i", 124, 8, 23, 14, 58, 14, 0, 1, 266))
        parts.append(b"CD\x00")
    else:
        parts.append(struct.pack("<I", 0))

    parts.append(trailer)
    return b"".join(parts)


# ---------------------------------------------------------------------------
# Low-level binary parser tests
# ---------------------------------------------------------------------------


def test_parse_synthetic_dsx_1d():
    raw = _build_dsx()
    parsed = parse_dsx_bytes(raw)

    assert parsed.file_timestamp == "Mon Sep 23 14:58:14 2024"
    assert parsed.guid == "{F4380A17-A7F1-4ba4-AB49-B23E6972377F}"
    assert parsed.creation_timestamp == "Mon Sep 23 14:58:14 2024"
    assert parsed.metadata["Instrument"] == "0602"
    assert parsed.metadata["DetectorType"] == "LAAPD"
    assert parsed.misc == {"Misc_AutoShutter": "1"}
    assert parsed.channel_names == [
        "CircularDichroism",
        "HV",
        "Absorbance",
        "SE",
        "Temperature",
    ]
    assert parsed.channels[0].unit == "mdeg"
    assert parsed.channels[0].flags["autopm"] is True
    assert parsed.channels[1].unit == "V"
    assert parsed.channels[3].unit == "mdeg"
    assert parsed.axis_names == ["Wavelength"]
    assert parsed.axes[0].unit == "nm"
    assert parsed.axes[0].flags["en"] == "1.000000"
    assert parsed.shape == (5, 5)
    assert len(parsed.logs) == 1
    assert parsed.logs[0].timestamp == datetime(2024, 9, 23, 14, 58, 14)
    assert parsed.logs[0].user == "CD"
    assert parsed.trailer == b"\x6d\x91\x15\x84"


def test_parse_dsx_resilient_header_fallback():
    raw = _build_dsx(extra_pre_meta=b"ExtraHeaderNote\x00\x01\x02")
    parsed = parse_dsx_bytes(raw)
    assert parsed.channel_names[0] == "CircularDichroism"
    assert parsed.shape == (5, 5)


def test_parse_dsx_multidimensional_axes():
    repeats = np.array([1.0, 2.0], dtype=np.float32)
    wl = np.array([260.0, 222.0, 200.0], dtype=np.float32)
    # shape: (n_channels=2, n_repeats=2, n_wl=3)
    cube = np.array(
        [
            [[-1.0, -20.0, -10.0], [-1.2, -21.0, -10.5]],
            [[400.0, 450.0, 700.0], [401.0, 452.0, 705.0]],
        ],
        dtype=np.float32,
    )
    raw = _build_dsx(
        channels=["CircularDichroism -mdeg", "HV"],
        axes=[("Repeats", repeats), ("Wavelength -en 1.0 -ex 1.0", wl)],
        data=cube,
    )
    parsed = parse_dsx_bytes(raw)
    assert parsed.shape == (2, 2, 3)
    assert parsed.axis_names == ["Repeats", "Wavelength"]

    # Slicing out repeat 1 produces a standard 1D ChirascanScan on ascending wavelength.
    scan = ChirascanScan.from_parsed(parsed, name="rep2", slice_index=(1,))
    assert list(scan.wavelengths) == [200.0, 222.0, 260.0]
    assert np.isclose(float(scan.cd[222.0]), -21.0, atol=1e-4)

    # Omitting slice_index raises a helpful error.
    with pytest.raises(ValueError, match="Multi-dimensional .dsx"):
        ChirascanScan.from_parsed(parsed)


def test_parse_dsx_error_cases():
    with pytest.raises(ValueError, match="ProBinaryX"):
        parse_dsx_bytes(b"NOT_A_DSX_FILE")

    with pytest.raises(ValueError, match="Failed to parse"):
        parse_dsx_bytes(b"ProBinaryX\nMon Sep 23 14:58:14 2024\x00\x00\x01{}\x00ts\x00")


# ---------------------------------------------------------------------------
# ChirascanScan & CDSpectrum tests
# ---------------------------------------------------------------------------


def test_chirascan_scan_from_dsx_and_plotting(tmp_path: Path):
    dsx_path = tmp_path / "sample1.dsx"
    dsx_path.write_bytes(_build_dsx())

    scan = ChirascanScan.from_dsx(dsx_path)
    assert scan.name == "sample1"
    assert isinstance(scan.plot_args, ChirascanScanPlotArgs)
    assert scan.plot_args.mode == 2
    assert scan.visible_signal_names == ["CircularDichroism", "HV"]

    # Wavelength axis is sorted ascending (200 -> 260 nm).
    assert list(scan.wavelengths) == [200.0, 208.0, 222.0, 240.0, 260.0]
    assert isinstance(scan.cd, CDSpectrum)
    assert isinstance(scan.absorbance, AbsorbSpec)
    assert isinstance(scan.hv, Spectrum)

    # SE is attached to CircularDichroism as value_std by default.
    assert scan.cd.value_std is not None
    assert np.isclose(float(scan.cd[222.0]), -22.5, atol=1e-4)
    assert np.isclose(float(scan.cd.std[222.0]), 0.08, atol=1e-4)
    assert np.isclose(float(scan.hv[200.0]), 720.0, atol=1e-3)
    assert np.isclose(float(scan.absorbance[200.0]), 0.66, atol=1e-4)

    # Structured numeric metadata conveniences.
    assert scan.pathlength_mm == pytest.approx(1.0)
    assert scan.concentration_m == pytest.approx(1e-5)
    assert scan.temperature_c == pytest.approx(24.61)
    assert scan.time_per_point_s == pytest.approx(0.5)
    assert scan.bandwidth_nm == pytest.approx(1.0)

    # DataFrame export has ascending wavelength and all 5 channels.
    df = scan.to_dataframe()
    assert list(df.columns) == [
        "Wavelength (nm)",
        "CircularDichroism",
        "HV",
        "Absorbance",
        "SE",
        "Temperature",
    ]
    assert df.iloc[0, 0] == pytest.approx(200.0)
    assert df.iloc[-1, 0] == pytest.approx(260.0)

    # Default mode=2 plot stacks CD and HV vertically (2 rows x 1 col).
    fig2, axes2 = scan.plot()
    assert len(axes2) == 2 and len(axes2[0]) == 1
    plt.close(fig2)

    # mode=1 and mode=0 also work cleanly.
    fig1, axes1 = scan.plot(mode=1)
    assert len(axes1) == 2
    plt.close(fig1)

    # attach_se=False omits value_std on cd.
    scan_no_se = read_dsx(dsx_path, attach_se=False)
    assert scan_no_se.cd.value_std is None

    # read_file rejects non-.dsx suffix.
    with pytest.raises(ValueError, match="Unsupported Chirascan file extension"):
        read_file(tmp_path / "wrong.csv")


def test_cd_spectrum_unit_conversions_and_error_propagation(tmp_path: Path):
    dsx_path = tmp_path / "helix.dsx"
    dsx_path.write_bytes(_build_dsx())
    scan = ChirascanScan.from_dsx(dsx_path)
    cd = scan.cd

    # Molar ellipticity: [theta] = theta_mdeg / (c_M * l_mm)
    # At 222 nm: -22.5 / (1e-5 * 1.0) = -2.25e6 deg cm^2 dmol^-1
    molar = cd.to_molar_ellipticity(concentration_m=1e-5, pathlength_mm=1.0)
    assert isinstance(molar, CDSpectrum)
    assert np.isclose(float(molar[222.0]), -2.25e6, rtol=1e-4)
    assert np.isclose(float(molar.std[222.0]), 0.08 / 1e-5, rtol=1e-4)
    assert molar.value_annotation.unit == "deg·cm²·dmol⁻¹"

    # MRE (molar concentration + residue count): -2.25e6 / 100 = -22500
    mre = cd.to_mre(concentration_m=1e-5, n_residues=100, pathlength_mm=1.0)
    assert np.isclose(float(mre[222.0]), -22500.0, rtol=1e-4)
    assert np.isclose(float(mre.std[222.0]), 80.0, rtol=1e-4)

    # MRE (mass concentration + MRW): 10 uM * 100 res * 110 Da = 0.11 mg/mL
    mre_mass = cd.to_mre(concentration_mg_ml=0.11, mrw=110.0, pathlength_mm=1.0)
    assert np.isclose(float(mre_mass[222.0]), -22500.0, rtol=1e-4)
    assert np.isclose(float(mre_mass.std[222.0]), 80.0, rtol=1e-4)

    # Delta epsilon: MRE / 3298.2
    de = cd.to_delta_epsilon(concentration_m=1e-5, pathlength_mm=1.0, n_residues=100)
    assert np.isclose(float(de[222.0]), -22500.0 / 3298.2, rtol=1e-4)
    assert np.isclose(float(de.std[222.0]), 80.0 / 3298.2, rtol=1e-4)
    assert de.value_annotation.unit == "M⁻¹·cm⁻¹"

    # Double conversion is rejected cleanly.
    with pytest.raises(ValueError, match="mdeg"):
        mre.to_mre(concentration_m=1e-5, n_residues=100)

    # Buffer subtraction propagates SE via Gaussian quadrature: sqrt(0.08^2 + 0.08^2)
    diff = cd - cd
    assert isinstance(diff, CDSpectrum)
    assert np.isclose(float(diff[222.0]), 0.0, atol=1e-6)
    assert np.isclose(float(diff.std[222.0]), np.sqrt(2) * 0.08, rtol=1e-4)


def test_load_cd_collection_from_folder_and_list(tmp_path: Path):
    for idx, shift in enumerate((0.0, -1.0)):
        data = np.array(
            [
                [-0.5 + shift, -3.5 + shift, -22.5 + shift, -32.0 + shift, -10.0 + shift],
                [395.0, 392.0, 456.0, 550.0, 720.0],
                [0.01, 0.02, 0.20, 0.34, 0.66],
                [0.05, 0.04, 0.08, 0.11, 0.30],
                [24.6, 24.6, 24.6, 24.6, 24.6],
            ],
            dtype=np.float32,
        )
        (tmp_path / f"run_{idx + 1}.dsx").write_bytes(_build_dsx(data=data))

    col = load_cd_collection(tmp_path)
    assert isinstance(col, CDSpectrumCollection)
    assert col.signal_names == ["run_1", "run_2"]
    assert np.isclose(float(col["run_1"][222.0]), -22.5, atol=1e-4)
    assert np.isclose(float(col["run_2"][222.0]), -23.5, atol=1e-4)

    avg = col.average_similar_signals(lambda name: name.split("_")[0])
    assert avg.signal_names == ["run"]
    assert np.isclose(float(avg["run"][222.0]), -23.0, atol=1e-4)

    hv_col = chirascan.load_cd_collection(
        [tmp_path / "run_1.dsx", tmp_path / "run_2.dsx"],
        channel="HV",
    )
    assert not isinstance(hv_col, CDSpectrumCollection)
    assert hv_col.signal_names == ["run_1", "run_2"]


# ---------------------------------------------------------------------------
# Real file verification (skipped if local sample is absent)
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not REAL_DSX.exists(), reason="real .dsx sample not present")
def test_real_chirascan_dsx():
    parsed = parse_dsx(REAL_DSX)
    assert parsed.guid == "{F4380A17-A7F1-4ba4-AB49-B23E6972377F}"
    assert parsed.channel_names == [
        "CircularDichroism",
        "HV",
        "Absorbance",
        "Voltage",
        "Count",
        "SE",
        "Temperature",
    ]
    assert parsed.shape == (7, 61)
    assert len(parsed.logs) == 1
    assert parsed.logs[0].timestamp == datetime(2024, 9, 23, 14, 58, 14)
    assert parsed.logs[0].user == "CD"

    scan = ChirascanScan.from_dsx(REAL_DSX)
    assert scan.wavelengths[0] == pytest.approx(200.0)
    assert scan.wavelengths[-1] == pytest.approx(260.0)
    assert len(scan.wavelengths) == 61
    assert scan.metadata["Instrument"] == "0602"
    assert scan.metadata["DetectorType"] == "LAAPD"
    assert scan.pathlength_mm == pytest.approx(10.0)
    assert scan.temperature_c == pytest.approx(24.61)
    assert scan.time_per_point_s == pytest.approx(0.5)
    assert scan.bandwidth_nm == pytest.approx(1.0)
    assert float(scan.cd[222.0]) == pytest.approx(-22.5610, abs=1e-3)
    assert float(scan.cd.std[222.0]) == pytest.approx(0.0835, abs=1e-3)
    assert float(scan.cd[208.0]) == pytest.approx(-31.8914, abs=1e-3)
    assert float(scan.hv[200.0]) == pytest.approx(729.1565, abs=1e-2)
    assert float(scan.absorbance[200.0]) == pytest.approx(0.6673, abs=1e-3)

    fig, axes = scan.plot()
    assert len(axes) == 2 and len(axes[0]) == 1
    plt.close(fig)
