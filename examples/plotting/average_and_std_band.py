"""Replicate averaging with NaN pre-filtering and automatic +/-SD bands.

Tags: plotting, average, std-band, nan-filter

Demonstrates the canonical DVRazer replicate-averaging workflow:

1. Filter out corrupted replicates containing ``NaN`` values before calling
   ``ContinuousSignal1D.average()`` (which propagates ``NaN`` across the mean).
2. Assemble averaged signals into a ``ContinuousSignal1DCollection`` whose
   3rd ``Value_std`` column automatically drives ``+/-SD`` shading in ``plot()``.
3. Expand y-axis limits with ``collection.align_values([], y_lo, y_hi)`` after
   ``set_default_annotations()`` so the ``+/-Value_std`` bands are never clipped.

Note: Never pass ``marker=...`` to ``plot()`` when signals carry a
``Value_std`` column (matplotlib's ``FillBetweenPolyCollection`` rejects it).

Usage::

    python examples/plotting/average_and_std_band.py
    python examples/plotting/average_and_std_band.py -o /tmp/average_std.png
"""

from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from dvrazer.abstract.signal_1d import ContinuousSignal1D  # noqa: E402
from dvrazer.abstract.signal_1d_collection import (  # noqa: E402
    ContinuousSignal1DCollection,
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Average clean replicates and plot automatic +/-SD bands."
    )
    parser.add_argument(
        "-o",
        "--output",
        type=str,
        default=None,
        help="Output PNG path (default: <script dir>/average_and_std_band.png)",
    )
    return parser.parse_args(argv)


def _gaussian(x: np.ndarray, center: float, sigma: float, height: float) -> np.ndarray:
    return height * np.exp(-0.5 * ((x - center) / sigma) ** 2)


def _make_spectrum(
    wavelength: np.ndarray,
    values: np.ndarray,
    name: str,
) -> ContinuousSignal1D:
    df = pd.DataFrame({"Wavelength (nm)": wavelength, "Absorbance (OD)": values})
    return ContinuousSignal1D.from_data(
        df,
        axis_name="Wavelength",
        axis_unit="nm",
        value_name="Absorbance",
        value_unit="OD",
        name=name,
    )


def _is_clean_replicate(signal: ContinuousSignal1D) -> bool:
    """Return True only when all axis and value entries are finite."""
    axis_vals = np.asarray(signal.axis, dtype=float)
    y_vals = np.asarray(signal.value, dtype=float)
    return bool(np.all(np.isfinite(axis_vals)) and np.all(np.isfinite(y_vals)))


def build_synthetic_replicates() -> dict[str, list[ContinuousSignal1D]]:
    """Create synthetic replicate spectra, including one NaN-corrupted trace."""
    rng = np.random.default_rng(42)
    wavelength = np.linspace(260.0, 620.0, 181)

    control_base = (
        0.04
        + _gaussian(wavelength, 280.0, 14.0, 0.42)
        + _gaussian(wavelength, 410.0, 18.0, 0.85)
        + _gaussian(wavelength, 535.0, 22.0, 0.16)
    )
    treated_base = (
        0.04
        + _gaussian(wavelength, 280.0, 14.0, 0.43)
        + _gaussian(wavelength, 422.0, 19.0, 0.68)
        + _gaussian(wavelength, 550.0, 24.0, 0.24)
    )

    control_reps: list[ContinuousSignal1D] = []
    for idx in range(1, 4):
        scale = 1.0 + rng.normal(0.0, 0.045)
        noise = rng.normal(0.0, 0.015, size=wavelength.size)
        control_reps.append(
            _make_spectrum(wavelength, control_base * scale + noise, f"Control rep{idx}")
        )

    # Inject a corrupted replicate with NaN dropouts (e.g. bubble / detector glitch).
    corrupted_vals = control_base.copy()
    corrupted_vals[60:75] = np.nan
    control_reps.append(_make_spectrum(wavelength, corrupted_vals, "Control rep4"))

    treated_reps: list[ContinuousSignal1D] = []
    for idx in range(1, 4):
        scale = 1.0 + rng.normal(0.0, 0.05)
        noise = rng.normal(0.0, 0.015, size=wavelength.size)
        treated_reps.append(
            _make_spectrum(wavelength, treated_base * scale + noise, f"Treated rep{idx}")
        )

    return {"Control": control_reps, "Treated": treated_reps}


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    groups = build_synthetic_replicates()

    # 1. Pre-filter corrupted replicates before averaging (average() propagates NaNs).
    clean_signals: list[ContinuousSignal1D] = []
    averaged_signals: list[ContinuousSignal1D] = []
    averaged_names: list[str] = []

    for group_name, replicates in groups.items():
        clean_reps = [sig for sig in replicates if _is_clean_replicate(sig)]
        dropped = [sig.name for sig in replicates if not _is_clean_replicate(sig)]
        if dropped:
            print(f"Filtered out NaN-corrupted replicates from {group_name}: {dropped}")
        clean_signals.extend(clean_reps)

        avg = ContinuousSignal1D.average(clean_reps)
        avg.name = f"{group_name} (n={len(clean_reps)})"
        averaged_signals.append(avg)
        averaged_names.append(avg.name)

    # Equivalent collection-level shortcut when clean replicate names share a prefix:
    # clean_col = ContinuousSignal1DCollection.from_similar_signals(clean_signals)
    # avg_col = clean_col.average_similar_signals(lambda name: name.split()[0])
    assert len(clean_signals) == 6

    collection = ContinuousSignal1DCollection.from_similar_signals(
        averaged_signals,
        name="Replicate UV-Vis Spectra (Mean +/- SD)",
        signal_names=averaged_names,
    )

    # 2. Compute default annotations, then expand y-limits to enclose +/-Value_std.
    collection.set_default_annotations()
    y_lo = min(
        float(np.min(np.asarray(sig.value) - np.asarray(sig.value_std)))
        for sig in collection.signals
    )
    y_hi = max(
        float(np.max(np.asarray(sig.value) + np.asarray(sig.value_std)))
        for sig in collection.signals
    )
    pad = 0.08 * (y_hi - y_lo)
    collection.align_values([], y_lo - pad, y_hi + pad)
    collection.value_annotation.set_nice_ticks()

    # 3. Plot natively: the 3rd Value_std column automatically adds +/-SD shading.
    #    Do NOT pass marker=... here (FillBetweenPolyCollection does not support it).
    collection.plot_args.ax_size = (14.0, 9.0)
    collection.plot_args.cmap = ["#1f77b4", "#d62728"]
    fig, ax = collection.plot(mode=0, linewidth=1.8)

    for sig in collection.signals:
        print(f"{sig.name}: A410 = {sig[410.0]:.3f} +/- {sig.std[410.0]:.3f} OD")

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
