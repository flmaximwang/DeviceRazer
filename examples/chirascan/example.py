"""
Applied Photophysics Chirascan .dsx overview
============================================

Tags: cd, dsx, plot, spectrum, std-band

Read a native Chirascan ``.dsx`` binary scan with :class:`ChirascanScan`, print
instrument metadata and key wavelengths, convert raw ellipticity (``mdeg``) to
Mean Residue Ellipticity (MRE) with automatic ``SE`` error propagation, and save
a stacked ``CD (+/-SE) + HV`` figure using DVRazer's native ``mode=2`` layout.

Usage::

    # Run with a real Chirascan .dsx file
    python examples/chirascan/example.py /path/to/sample.dsx

    # Or run with no arguments to generate and plot a synthetic alpha-helical .dsx
    python examples/chirascan/example.py
"""

from __future__ import annotations

import argparse
from pathlib import Path
import struct
import tempfile

import matplotlib

matplotlib.use("Agg")
import numpy as np

from dvrazer.instruments import ChirascanScan


def _build_synthetic_dsx() -> bytes:
    """Create a compact, valid ProBinaryX .dsx payload resembling an alpha-helix."""
    wl = np.arange(260.0, 199.0, -1.0, dtype=np.float32)
    cd = (
        -22.5 * np.exp(-0.5 * ((wl - 222.0) / 8.0) ** 2)
        - 30.0 * np.exp(-0.5 * ((wl - 208.0) / 6.0) ** 2)
    ).astype(np.float32)
    hv = (390.0 + 340.0 * np.exp(-(wl - 200.0) / 18.0)).astype(np.float32)
    absorbance = (0.005 + 0.65 * np.exp(-(wl - 200.0) / 14.0)).astype(np.float32)
    se = (0.04 + 0.28 * np.exp(-(wl - 200.0) / 16.0)).astype(np.float32)
    temperature = np.full_like(wl, 25.0, dtype=np.float32)

    parts: list[bytes] = [
        b"ProBinaryX\nMon Sep 23 14:58:14 2024\x00",
        b"\x00\x01",
        b"{00000000-0000-0000-0000-000000000001}\x00",
        b"Mon Sep 23 14:58:14 2024\n\x00",
        b"\x00\x01\x01" + b"\x00" * 6 + struct.pack("<IIffII", 1, 0, 260.0, 200.0, 1, 0),
    ]
    meta = [
        "#User: Demo",
        "#Date: 2024/09/23",
        "#Instrument: 0602",
        "#DetectorType: LAAPD",
        "#Time per point: 0.5 s",
        "#Description: Synthetic Alpha-Helix",
        "#Concentration: 10 uM",
        "#Pathlength: 1 mm",
        "#Temperature: 25.0 C",
    ]
    parts.append(struct.pack("<I", len(meta)))
    parts.extend(line.encode("latin1") + b"\x00" for line in meta)
    parts.append(struct.pack("<I", 1) + b"Misc_AutoShutter:1\x00")

    channels = [
        "CircularDichroism -autopm -mdeg -autoabs -autoscale",
        "HV",
        "Absorbance",
        "SE",
        "Temperature",
    ]
    parts.append(struct.pack("<I", len(channels)))
    parts.extend(ch.encode("latin1") + b"\x00" for ch in channels)

    parts.append(struct.pack("<I", 1))
    parts.append(b"Wavelength -en 1.000000 -ex 1.000000 -iter -range\x00")
    parts.append(struct.pack("<I", len(wl)) + wl.tobytes())

    matrix = np.vstack([cd, hv, absorbance, se, temperature]).astype("<f4")
    payload = matrix.tobytes()
    parts.append(struct.pack("<I", len(payload)) + payload)

    parts.append(struct.pack("<I", 0))
    parts.append(b"\x00\x00\x00\x00")
    return b"".join(parts)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Read a Chirascan .dsx scan and plot CircularDichroism + HV."
    )
    parser.add_argument(
        "dsx",
        nargs="?",
        default=None,
        help="Path to a Chirascan .dsx file (omit to run on a synthetic scan)",
    )
    parser.add_argument(
        "-o",
        "--output",
        default=None,
        help="Output PNG path (default: <script dir>/chirascan_cd.png)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    if args.dsx is not None:
        scan = ChirascanScan.from_dsx(args.dsx)
    else:
        with tempfile.TemporaryDirectory() as tmpdir:
            demo_path = Path(tmpdir) / "synthetic_alpha_helix.dsx"
            demo_path.write_bytes(_build_synthetic_dsx())
            scan = ChirascanScan.from_dsx(demo_path)

    print(f"Scan: {scan.name}")
    print(f"Channels: {scan.channels}")
    print(
        f"Wavelength: {scan.wavelengths[0]:g}-{scan.wavelengths[-1]:g} nm "
        f"({len(scan.wavelengths)} points)"
    )
    print(
        f"Pathlength: {scan.pathlength_mm} mm, Temperature: {scan.temperature_c} C, "
        f"Bandwidth: {scan.bandwidth_nm} nm"
    )
    print(
        f"CD @ 222 nm: {float(scan.cd[222]):.2f} +/- {float(scan.cd.std[222]):.3f} mdeg"
    )

    mre = scan.cd.to_mre(
        concentration_m=scan.concentration_m or 1e-5,
        n_residues=100,
        pathlength_mm=scan.pathlength_mm or 10.0,
    )
    print(
        f"MRE @ 222 nm: {float(mre[222]):.1f} +/- {float(mre.std[222]):.1f} "
        f"{mre.value_annotation.unit}"
    )

    fig, axes = scan.plot()
    axes[0][0].set_title(f"{scan.name} — Circular Dichroism")
    axes[1][0].set_title("Detector High Voltage (HV)")

    output_path = (
        Path(args.output)
        if args.output
        else Path(__file__).resolve().parent / "chirascan_cd.png"
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=150, bbox_inches="tight")
    print(f"Saved: {output_path}")


if __name__ == "__main__":
    main()
