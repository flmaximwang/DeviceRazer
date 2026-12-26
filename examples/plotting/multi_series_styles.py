"""Multi-series orthogonal encoding (color = sample, linestyle = state) on native Mode 0 plots.

Tags: plotting, multi-series, linestyle, legend, std-band

Demonstrates encoding two experimental factors cleanly on top of DVRazer's
native ``collection.plot(mode=0)``:

1. Assign per-sample colors via ``collection.plot_args.cmap = [...]`` and call
   ``fig, ax = collection.plot(mode=0)`` to keep native ticks, cm sizing,
   auto-measured margins, and automatic ``+/-SD`` bands.
2. Apply per-state linestyles (``":"``, ``"--"``, ``"-"``) directly to
   ``ax.lines`` after plotting.
3. Replace the flat legend with a clean two-dimension legend (color = sample,
   linestyle = state) built from ``matplotlib.lines.Line2D`` proxy handles.

Usage::

    python examples/plotting/multi_series_styles.py
    python examples/plotting/multi_series_styles.py -o /tmp/multi_series.png
"""

from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

from matplotlib.lines import Line2D  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from dvrazer.abstract.signal_1d import ContinuousSignal1D  # noqa: E402
from dvrazer.abstract.signal_1d_collection import (  # noqa: E402
    ContinuousSignal1DCollection,
)

SAMPLE_COLORS: dict[str, str] = {
    "Wild-Type": "#1f77b4",
    "Mutant A": "#d62728",
    "Mutant B": "#2ca02c",
}

STATE_STYLES: dict[str, str] = {
    "Baseline (0 min)": ":",
    "Intermediate (15 min)": "--",
    "Final (60 min)": "-",
}


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Plot multi-factor spectra with orthogonal color and linestyle encoding."
    )
    parser.add_argument(
        "-o",
        "--output",
        type=str,
        default=None,
        help="Output PNG path (default: <script dir>/multi_series_styles.png)",
    )
    return parser.parse_args(argv)


def _gaussian(x: np.ndarray, center: float, sigma: float, height: float) -> np.ndarray:
    return height * np.exp(-0.5 * ((x - center) / sigma) ** 2)


def _averaged_series(
    wavelength: np.ndarray,
    base: np.ndarray,
    rng: np.random.Generator,
    name: str,
    n_reps: int = 3,
) -> ContinuousSignal1D:
    reps = []
    for idx in range(n_reps):
        scale = 1.0 + rng.normal(0.0, 0.03)
        vals = base * scale + rng.normal(0.0, 0.008, size=wavelength.size)
        df = pd.DataFrame({"Wavelength (nm)": wavelength, "Absorbance (OD)": vals})
        reps.append(
            ContinuousSignal1D.from_data(
                df,
                axis_name="Wavelength",
                axis_unit="nm",
                value_name="Absorbance",
                value_unit="OD",
                name=f"{name}_r{idx + 1}",
            )
        )
    avg = ContinuousSignal1D.average(reps)
    avg.name = name
    return avg


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    rng = np.random.default_rng(123)
    wavelength = np.linspace(340.0, 560.0, 221)

    sample_centers = {
        "Wild-Type": 412.0,
        "Mutant A": 424.0,
        "Mutant B": 438.0,
    }
    state_heights = {
        "Baseline (0 min)": 0.35,
        "Intermediate (15 min)": 0.65,
        "Final (60 min)": 0.95,
    }

    signals: list[ContinuousSignal1D] = []
    series_meta: list[tuple[str, str]] = []
    for sample, center in sample_centers.items():
        for state, height in state_heights.items():
            base = (
                0.03
                + _gaussian(wavelength, center, 16.0, height)
                + _gaussian(wavelength, center + 68.0, 22.0, 0.22 * height)
            )
            label = f"{sample} | {state}"
            signals.append(_averaged_series(wavelength, base, rng, label))
            series_meta.append((sample, state))

    collection = ContinuousSignal1DCollection.from_similar_signals(
        signals,
        name="Time-Course Spectra by Sample (Color) and State (Linestyle)",
    )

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

    # 1. Assign per-sample colors via cmap and render natively with Mode 0.
    collection.plot_args.ax_size = (15.0, 9.5)
    collection.plot_args.cmap = [SAMPLE_COLORS[sample] for sample, _ in series_meta]
    collection.plot_args.legend_bbox_to_anchor = (1.02, 1.0)
    collection.plot_args.legend_loc = "upper left"

    fig, ax = collection.plot(mode=0, linewidth=1.7)

    # 2. Apply per-state linestyles directly onto ax.lines.
    for line, (_, state) in zip(ax.lines, series_meta):
        line.set_linestyle(STATE_STYLES[state])

    # 3. Rebuild a clean two-dimension legend with Line2D proxy handles.
    sample_handles = [
        Line2D([0], [0], color=color, linestyle="-", linewidth=2.0, label=sample)
        for sample, color in SAMPLE_COLORS.items()
    ]
    state_handles = [
        Line2D([0], [0], color="0.25", linestyle=style, linewidth=2.0, label=state)
        for state, style in STATE_STYLES.items()
    ]

    sample_legend = ax.legend(
        handles=sample_handles,
        title="Sample (Color)",
        loc="upper left",
        bbox_to_anchor=(1.02, 1.0),
        frameon=True,
    )
    ax.add_artist(sample_legend)
    ax.legend(
        handles=state_handles,
        title="State (Linestyle)",
        loc="upper left",
        bbox_to_anchor=(1.02, 0.56),
        frameon=True,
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
