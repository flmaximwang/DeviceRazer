"""Native Mode 0 plot with rescaled overlays and a native zoomed inset.

Tags: plotting, overlay, rescale, inset, annotation

Demonstrates the canonical L2 customization pattern on top of DVRazer's native
plotting engine without redrawing any curves with raw ``ax.plot()``:

1. Render the main plot via ``fig, ax = collection.plot(mode=0)``.
2. Convert raw physical coordinates into DVRazer's normalized ``[0, 1]`` axes
   coordinates via ``Signal.rescale(raw_val, annotation.limit, annotation.margin)``
   for reference vertical lines, shaded regions, and text callouts.
3. Populate a zoomed inset (``ax.inset_axes([...])``) using a zoomed
   ``ContinuousSignal1DCollection`` with ``align_axes()``, ``align_values()``,
   and ``plot_with_collection_annotations_at(ax_inset)``.

Usage::

    python examples/plotting/native_plot_with_overlays.py
    python examples/plotting/native_plot_with_overlays.py -o /tmp/native_overlays.png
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
        description="Customize a native DVRazer Mode 0 plot with overlays and a zoomed inset."
    )
    parser.add_argument(
        "-o",
        "--output",
        type=str,
        default=None,
        help="Output PNG path (default: <script dir>/native_plot_with_overlays.png)",
    )
    return parser.parse_args(argv)


def _gaussian(x: np.ndarray, center: float, sigma: float, height: float) -> np.ndarray:
    return height * np.exp(-0.5 * ((x - center) / sigma) ** 2)


def _make_spectrum(wavelength: np.ndarray, values: np.ndarray, name: str) -> ContinuousSignal1D:
    df = pd.DataFrame({"Wavelength (nm)": wavelength, "Absorbance (OD)": values})
    return ContinuousSignal1D.from_data(
        df,
        axis_name="Wavelength",
        axis_unit="nm",
        value_name="Absorbance",
        value_unit="OD",
        name=name,
    )


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    wavelength = np.linspace(300.0, 680.0, 381)

    oxidized = (
        0.02
        + _gaussian(wavelength, 409.0, 12.0, 1.15)
        + _gaussian(wavelength, 532.0, 15.0, 0.14)
        + _gaussian(wavelength, 562.0, 14.0, 0.09)
    )
    reduced = (
        0.02
        + _gaussian(wavelength, 422.0, 13.0, 1.05)
        + _gaussian(wavelength, 524.0, 10.0, 0.17)
        + _gaussian(wavelength, 554.0, 9.0, 0.28)
    )

    collection = ContinuousSignal1DCollection.from_similar_signals(
        [
            _make_spectrum(wavelength, oxidized, "Oxidized (Fe3+)"),
            _make_spectrum(wavelength, reduced, "Reduced (Fe2+)"),
        ],
        name="Heme Protein UV-Vis Spectrum (Native Overlays + Inset)",
    )

    palette = ["#1f77b4", "#d62728"]
    collection.set_default_annotations()
    collection.align_values([], 0.0, 1.35)
    collection.value_annotation.set_nice_ticks()
    collection.plot_args.ax_size = (16.0, 10.0)
    collection.plot_args.cmap = palette
    collection.plot_args.legend_loc = "upper left"

    # 1. Native L2 base plot (no raw ax.plot redrawing).
    fig, ax = collection.plot(mode=0, linewidth=1.8)

    # 2. Convert physical coordinates to normalized [0, 1] axes coordinates via Signal.rescale.
    x_lim = collection.axis_annotation.limit
    x_margin = collection.axis_annotation.margin
    y_lim = collection.value_annotation.limit
    y_margin = collection.value_annotation.margin

    soret_wl = 409.0
    x_soret = float(Signal.rescale(soret_wl, x_lim, x_margin))
    y_soret = float(Signal.rescale(float(collection["Oxidized (Fe3+)"][soret_wl]), y_lim, y_margin))
    ax.axvline(x_soret, color="0.4", linestyle="--", linewidth=1.0, zorder=1)
    ax.annotate(
        "Soret (409 nm)",
        xy=(x_soret, y_soret),
        xytext=(x_soret + 0.05, min(0.95, y_soret + 0.03)),
        fontsize=9,
        color="0.2",
        arrowprops={"arrowstyle": "->", "color": "0.4", "lw": 0.9},
    )

    zoom_x0, zoom_x1 = 500.0, 600.0
    zoom_y0, zoom_y1 = 0.0, 0.34
    x_band_lo, x_band_hi = Signal.rescale(
        np.array([zoom_x0, zoom_x1], dtype=float), x_lim, x_margin
    )
    ax.axvspan(float(x_band_lo), float(x_band_hi), color="#ff7f0e", alpha=0.10, zorder=0)

    # 3. Native zoomed inset rendered via a zoomed ContinuousSignal1DCollection.
    zoom_col = ContinuousSignal1DCollection.from_similar_signals(
        collection.signals,
        name="Q-band Zoom",
    )
    zoom_col.plot_args.cmap = palette
    zoom_col.set_default_annotations()
    zoom_col.align_axes(zoom_x0, zoom_x1)
    zoom_col.align_values([], zoom_y0, zoom_y1)
    zoom_col.axis_annotation.set_nice_ticks(target_ticks=4)
    zoom_col.value_annotation.set_nice_ticks(target_ticks=4)

    ax_inset = ax.inset_axes([0.55, 0.44, 0.41, 0.46])
    zoom_col.plot_with_collection_annotations_at(ax_inset, linewidth=1.5)
    if ax_inset.legend_ is not None:
        ax_inset.legend_.remove()
    ax_inset.set_xlabel("")
    ax_inset.set_ylabel("")
    ax_inset.set_title("Q-band Zoom (500-600 nm)", fontsize=8.5)
    ax_inset.tick_params(labelsize=7.5)

    # Mark the reduced alpha-band peak inside the zoomed inset using zoom_col's scale.
    alpha_wl = 554.0
    x_alpha_inset = float(
        Signal.rescale(
            alpha_wl,
            zoom_col.axis_annotation.limit,
            zoom_col.axis_annotation.margin,
        )
    )
    ax_inset.axvline(x_alpha_inset, color="#d62728", linestyle=":", linewidth=1.0)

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
