"""Difference spectra with propagated +/-SD bands and native peak annotations.

Tags: plotting, diff-spectrum, std-band, peak, annotation

Demonstrates:

1. Native signal subtraction ``diff = sig_a - sig_b`` with automatic quadrature
   error propagation (``sqrt(sd_a^2 + sd_b^2)``) preserved in ``Value_std``.
2. Mode 0 coordinate alignment for ``plot_peak_at()``: set
   ``collection.plot_args.align_value_limits = True`` before
   ``set_default_annotations()`` and expand limits with ``align_values()`` so
   each signal's ``value_annotation.limit`` matches the collection y-scale.
3. Peak callouts using both ``type="vline"`` (shared kwargs like ``color`` and
   ``linestyle`` only; never ``fontsize`` or ``linewidth``) and
   ``type="annotation"``.

Usage::

    python examples/plotting/diff_spectrum_with_peaks.py
    python examples/plotting/diff_spectrum_with_peaks.py -o /tmp/diff_peaks.png
"""

from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from dvrazer.abstract.signal import Signal  # noqa: E402
from dvrazer.abstract.signal_1d import ContinuousSignal1D  # noqa: E402
from dvrazer.abstract.signal_1d_collection import (  # noqa: E402
    ContinuousSignal1DCollection,
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Compute difference spectra with +/-SD bands and peak callouts."
    )
    parser.add_argument(
        "-o",
        "--output",
        type=str,
        default=None,
        help="Output PNG path (default: <script dir>/diff_spectrum_with_peaks.png)",
    )
    return parser.parse_args(argv)


def _gaussian(x: np.ndarray, center: float, sigma: float, height: float) -> np.ndarray:
    return height * np.exp(-0.5 * ((x - center) / sigma) ** 2)


def _make_avg_spectrum(
    wavelength: np.ndarray,
    base: np.ndarray,
    rng: np.random.Generator,
    name: str,
    n_reps: int = 4,
    noise_sd: float = 0.012,
) -> ContinuousSignal1D:
    reps = []
    for idx in range(n_reps):
        scale = 1.0 + rng.normal(0.0, 0.025)
        vals = base * scale + rng.normal(0.0, noise_sd, size=wavelength.size)
        df = pd.DataFrame({"Wavelength (nm)": wavelength, "Absorbance (OD)": vals})
        reps.append(
            ContinuousSignal1D.from_data(
                df,
                axis_name="Wavelength",
                axis_unit="nm",
                value_name="Absorbance",
                value_unit="OD",
                name=f"{name}_rep{idx + 1}",
            )
        )
    avg = ContinuousSignal1D.average(reps)
    avg.name = name
    return avg


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    rng = np.random.default_rng(7)
    wavelength = np.linspace(340.0, 620.0, 281)

    # Free enzyme reference vs. ligand-bound spectra at two pH conditions.
    free_base = (
        0.05
        + _gaussian(wavelength, 408.0, 14.0, 0.82)
        + _gaussian(wavelength, 530.0, 18.0, 0.14)
    )
    bound_ph74_base = (
        0.05
        + _gaussian(wavelength, 408.0, 14.0, 0.34)
        + _gaussian(wavelength, 428.0, 14.0, 0.78)
        + _gaussian(wavelength, 554.0, 18.0, 0.28)
    )
    bound_ph60_base = (
        0.05
        + _gaussian(wavelength, 408.0, 14.0, 0.52)
        + _gaussian(wavelength, 428.0, 14.0, 0.50)
        + _gaussian(wavelength, 554.0, 18.0, 0.20)
    )

    free_avg = _make_avg_spectrum(wavelength, free_base, rng, "Free")
    bound_ph74 = _make_avg_spectrum(wavelength, bound_ph74_base, rng, "Bound pH 7.4")
    bound_ph60 = _make_avg_spectrum(wavelength, bound_ph60_base, rng, "Bound pH 6.0")

    # Native subtraction preserves Value_std via quadrature: sqrt(sd1^2 + sd2^2).
    diff_ph74 = bound_ph74 - free_avg
    diff_ph60 = bound_ph60 - free_avg

    expected_sd = np.hypot(
        np.asarray(bound_ph74.value_std, dtype=float),
        np.asarray(free_avg.value_std, dtype=float),
    )
    assert np.allclose(np.asarray(diff_ph74.value_std, dtype=float), expected_sd)

    collection = ContinuousSignal1DCollection.from_similar_signals(
        [diff_ph74, diff_ph60],
        name="Ligand-Binding Difference Spectra (Bound - Free)",
        signal_names=["pH 7.4 (Bound - Free)", "pH 6.0 (Bound - Free)"],
    )

    # Mode 0 coordinate alignment: align per-signal value limits to the
    # collection scale so plot_peak_at() places markers on the exact plotted curve.
    collection.plot_args.align_value_limits = True
    collection.set_default_annotations()

    # Expand y-limits so +/-SD bands and peak labels have clear headroom.
    y_lo = min(
        float(np.min(np.asarray(sig.value) - np.asarray(sig.value_std)))
        for sig in collection.signals
    )
    y_hi = max(
        float(np.max(np.asarray(sig.value) + np.asarray(sig.value_std)))
        for sig in collection.signals
    )
    pad = 0.14 * (y_hi - y_lo)
    collection.align_values([], y_lo - pad, y_hi + pad)
    collection.value_annotation.set_nice_ticks()

    collection.plot_args.ax_size = (15.0, 9.5)
    collection.plot_args.cmap = ["#1f77b4", "#ff7f0e"]
    fig, ax = collection.plot(mode=0, linewidth=1.8)

    # Reference zero-difference baseline in normalized [0, 1] y coordinates.
    y_zero = float(
        Signal.rescale(
            0.0,
            collection.value_annotation.limit,
            collection.value_annotation.margin,
        )
    )
    ax.axhline(y_zero, color="0.55", linestyle=":", linewidth=1.0, zorder=1)

    primary = collection["pH 7.4 (Bound - Free)"]

    # Primary positive difference peak with type="vline".
    # Only pass kwargs accepted by BOTH ax.vlines and ax.annotate (e.g. color, linestyle).
    primary.plot_peak_at(
        ax,
        418.0,
        450.0,
        type="vline",
        text_shift=(0.02, 0.03),
        text_digits=1,
        color="#1f77b4",
        linestyle="--",
    )

    # Secondary Q-band difference peak with type="annotation" (annotate-only kwargs allowed).
    primary.plot_peak_at(
        ax,
        530.0,
        585.0,
        type="annotation",
        text_shift=(0.03, 0.12),
        color="#1f77b4",
        fontsize=9,
        arrowprops={"arrowstyle": "->", "color": "#1f77b4", "lw": 1.0},
    )

    peak_wl, peak_od = primary.get_peak_between(418.0, 450.0)
    print(
        f"Primary difference peak: {peak_wl:.1f} nm, "
        f"delta_A = {peak_od:+.3f} +/- {primary.std[peak_wl]:.3f} OD"
    )

    output_path = (
        Path(args.output)
        if args.output
        else Path(__file__).resolve().parent / f"{Path(__file__).stem}.png"
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {output_path}")


if __name__ == "__main__":
    main()
