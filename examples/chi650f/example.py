"""
CH Instruments CHI650F binary (.bin) and text (.txt) example
=============================================================

Generates synthetic CHI650F EIS (IMP) and CV (.bin) files in a temporary
directory, loads them via ``CHI650FEIS`` and ``CHI650FCV``, prints parameter
summaries, and saves Nyquist and CV plots next to this script.

Usage::

    python examples/chi650f/example.py
"""

from pathlib import Path
import struct
import tempfile

import matplotlib

matplotlib.use("Agg")
import numpy as np

from dvrazer.instruments import CHI650FCV, CHI650FEIS, chi650f
from dvrazer.instruments.CH_Instruments.chi650f._bin import (
    CHI_BIN_MAGIC,
    reconstruct_cv_potentials,
)


def _pack_chi_bin(
    *,
    short_tech: str,
    long_tech: str,
    tech_id: int,
    channel_index: int,
    n_points: int,
    model_num: int,
    segments_int: int,
    payload: bytes,
    params_f32: dict[int, float],
) -> bytes:
    header = bytearray()
    header += struct.pack("<I", CHI_BIN_MAGIC)
    header += struct.pack("<i", len(short_tech)) + short_tech.encode("ascii")
    header += struct.pack("<i", len(long_tech)) + long_tech.encode("ascii")

    gap = bytearray(65)
    ver = b"y1119"
    struct.pack_into("<i", gap, 28, len(ver))
    gap[32 : 32 + len(ver)] = ver
    header += gap
    header += struct.pack("<i", 0)  # has_src = 0

    base = len(header) - 98
    buf = bytearray(1682 + base)
    buf[: len(header)] = header

    struct.pack_into("<2i", buf, 586 + base, tech_id, channel_index)
    struct.pack_into("<i", buf, 606 + base, n_points)
    struct.pack_into("<i", buf, 614 + base, n_points)
    struct.pack_into("<6i", buf, 618 + base, 2026, 12, 11, 18, 30, 0)
    struct.pack_into("<i", buf, 650 + base, model_num)
    struct.pack_into("<i", buf, 662 + base, segments_int)

    for rel_offset, val in params_f32.items():
        struct.pack_into("<f", buf, rel_offset + base, float(val))
    struct.pack_into("<6f", buf, 1178 + base, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0)
    return bytes(buf) + payload


def _write_synthetic_files(workdir: Path) -> tuple[Path, Path]:
    freqs = np.geomspace(1e5, 0.1, 45)
    omega = 2.0 * np.pi * freqs
    z_total = 25.0 + 1.0 / (1.0 / 350.0 + 1j * omega * 1.5e-5)
    eis_arr = np.column_stack(
        [freqs, freqs, np.real(z_total), np.imag(z_total)]
    ).astype("<f4")
    eis_path = workdir / "randles_eis.bin"
    eis_path.write_bytes(
        _pack_chi_bin(
            short_tech="IMP",
            long_tech="A.C. Impedance",
            tech_id=14,
            channel_index=5,
            n_points=len(freqs),
            model_num=650,
            segments_int=1,
            payload=eis_arr.tobytes(),
            params_f32={
                1082: 0.21,
                1126: 2.0,
                1146: 0.005,
                1150: float(freqs[-1]),
                1166: 0.1,
                1170: 1e5,
            },
        )
    )

    n_cv = 400
    pots = reconstruct_cv_potentials(
        n_points=n_cv,
        init_e=0.0,
        high_e=0.1,
        low_e=-0.1,
        init_pn="P",
        sample_interval=0.001,
    )
    curs = (1e-4 * np.sin(2.0 * np.pi * pots / 0.2)).astype("<f4")
    cv_path = workdir / "synthetic_cv.bin"
    cv_path.write_bytes(
        _pack_chi_bin(
            short_tech="CV",
            long_tech="Cyclic Voltammetry",
            tech_id=0,
            channel_index=2,
            n_points=n_cv,
            model_num=650,
            segments_int=4,
            payload=curs.tobytes(),
            params_f32={
                1082: 0.0,
                1090: 0.1,
                1094: -0.1,
                1098: 0.02,
                1106: 1.0,
                1110: 4.0,
                1118: 0.001,
                1122: 1e-3,
                1126: 2.0,
            },
        )
    )
    return eis_path, cv_path


if __name__ == "__main__":
    out_dir = Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory() as tmp:
        eis_file, cv_file = _write_synthetic_files(Path(tmp))

        single = chi650f.read_file(eis_file)
        print(f"Loaded {single.name} ({single.technique}) at {single.timestamp}")

        eis = CHI650FEIS.from_bin([eis_file], name="CHI650F EIS")
        print(eis.summary())
        fig_eis, _ = eis.plot_nyquist()
        fig_eis.savefig(out_dir / "example_eis.png", dpi=150, bbox_inches="tight")

        cv = CHI650FCV.from_bin([cv_file], name="CHI650F CV")
        print(cv.summary())
        cv.set_active_segments([1, 2])
        fig_cv, _ = cv.plot(mode=0)
        fig_cv.savefig(out_dir / "example_cv.png", dpi=150, bbox_inches="tight")
