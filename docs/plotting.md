# Plotting

Build figures with DVRazer's native plotting API (`Signal1DCollection.plot()`,
`plot_with_collection_annotations_at()`, or `plot_at()`) first, then add any
custom reference lines, annotations, zoomed insets, or legends directly onto the
returned `(fig, axes)`. That keeps automatic axis scaling, physical tick
formatting, fixed-size layouts, and `±Value_std` error bands intact without
redrawing curves with raw `matplotlib` `ax.plot()`.

## Quick decision table & recipes

| Goal | Native DVRazer API | Runnable recipe |
|------|--------------------|-----------------|
| Overlay same-unit signals | `col.plot(mode=0)` | — |
| Compare different scales/units on one x axis | `col.plot(mode=1)` | — |
| One subplot per signal (faceted grid) | `col.plot(mode=2)` | — |
| Replicate averaging + `±SD` error bands | `ContinuousSignal1D.average()` / `average_similar_signals()` + `col.align_values()` | [average_and_std_band.py](../examples/plotting/average_and_std_band.py) |
| Difference spectra + error propagation + peak markers | `sig_a - sig_b` + `align_value_limits = True` + `plot_peak_at()` | [diff_spectrum_with_peaks.py](../examples/plotting/diff_spectrum_with_peaks.py) |
| Native base plot + reference lines/bands + zoomed inset | `Signal.rescale()` + `ax.inset_axes()` + `plot_with_collection_annotations_at()` | [native_plot_with_overlays.py](../examples/plotting/native_plot_with_overlays.py) |
| Orthogonal `color × linestyle` styling + two-dimension legend | `col.plot_args.cmap` + `ax.lines` + `Line2D` proxy handles | [multi_series_styles.py](../examples/plotting/multi_series_styles.py) |

From any directory with the `dvrazer` CLI installed, you can list, inspect, or
copy these recipes directly:

```bash
dvrazer examples plotting
dvrazer examples --tag plot
dvrazer examples plotting/average_and_std_band.py --copy-to ./work
```

## Collection plotting modes & `plot_args`

`Signal1DCollection` supports three plotting modes:

| Mode | Layout | Return value | When to use it |
|------|--------|--------------|----------------|
| `0` | Shared axes, all visible signals overlaid | `(fig, ax)` | Compare signals sharing the same unit |
| `1` | Shared x axis, one twin y axis per continuous signal | `(fig, [ax, *twins])` | Signals with different scales / units (e.g. UV + Cond + pH) |
| `2` | Faceted grid, one subplot per visible signal | `(fig, axes_2d)` | Dense signals easier to inspect separately |

Mode `1` requires at least one visible `ContinuousSignal1D` (discrete signals
such as `FractionSignal` are drawn on the primary axis in `[0, 1]` coordinates).
Call `collection.set_default_annotations()` before plotting so axis limits and
major/minor tick spacings are populated for both the collection and each signal.

```python
collection.set_default_annotations()

collection.plot_args.mode = 1               # default mode for collection.plot()
collection.plot_args.ax_size = (25, 10)     # Axes data area in cm (not whole Figure)
collection.plot_args.legend_cols = 2
collection.plot_args.cmap = "viridis"       # str, Colormap, callable, or list of colors

# margin defaults to None: the first plot() measures label extents and caches
# (left, right, bottom, top) in cm.
collection.plot_args.margin = (1.9, 2.0, 1.5, 1.0)  # manual margins (cm)
collection.plot_args.margin_right = 2.5             # override a single side (cm)
collection.plot_args.margin = None                  # restore automatic measurement

fig, axes = collection.plot()
```

Override the mode for a single call without mutating `plot_args.mode` (passing
anything other than `0`, `1`, or `2` raises `ValueError`):

```python
fig, axes = collection.plot(mode=2, row=2, col=2)  # plot_args.mode is unchanged
```

### `Signal1DPlotArgs` reference

| Attribute | Default | Notes |
|-----------|---------|-------|
| `mode` | `0` | `0` overlaid, `1` twin y-axes, `2` faceted grid |
| `ax_size` | `None` | Axes data area `(width, height)` in **cm**. The resulting Figure is `ax_size + margins`. `None` uses Matplotlib's default sizing + `tight_layout()`. |
| `margin` | `None` | `(left, right, bottom, top)` in **cm** when `ax_size` is set. `None` auto-measures on the first `plot()` call and caches the result; assign `None` to re-measure. Also accepts a single number or per-side `margin_left` / `margin_right` / `margin_bottom` / `margin_top`. |
| `wspace_cm`, `hspace_cm` | `None` | Interior gaps (cm) between subplot columns/rows in mode `2`; auto-measured alongside `margin` when `None`. |
| `cmap` | `None` | Mode `0` colors: Matplotlib colormap name (`str`), `Colormap`, callable, or an iterable of exact length `len(visible_signal_names)`. `None` uses `C0`, `C1`, …. |
| `cmap_limit` | `(0, 1)` | Sub-range sampled when `cmap` is a callable colormap. |
| `legend_cols`, `legend_loc`, `legend_bbox_to_anchor` | `1`, `"upper right"`, `None` | Forwarded to `ax.legend(...)`. |
| `axis_shift` | `0.2` | Normalized spacing between right-side twin y spines in mode `1`. |
| `align_value_limits` | `None` | Controls per-signal value limits: `None` keeps each signal's own limit (mode `0` temporarily borrows the collection union scale while drawing); `True` writes the collection union limit and ticks onto every continuous signal during `set_default_annotations()`; `False` always uses per-signal limits even in mode `0`. |

## Single-signal `plot_at()` & embedding on existing Axes

Every `ContinuousSignal1D` implements `sig.plot_at(ax, **kwargs)`:

- Requires `axis_annotation` and `value_annotation` limits and margins to be set.
- Rescales `axis` and `value` into `[margin[0], margin[1]]` (default `[0, 1]`),
  draws the curve on `ax`, shades `±value_std` automatically when present, and
  returns the `Line2D` handle.
- Does **not** configure `xlim`/`ylim`, ticks, axis labels, or a legend.

To render a complete, fully annotated plot into an Axes you already created
(such as a custom `GridSpec` panel or a zoomed inset), wrap the signals in a
`Signal1DCollection` and call `collection.plot_with_collection_annotations_at(ax, **kwargs)`:

```python
fig, (ax_left, ax_right) = plt.subplots(1, 2, figsize=(10, 4))
col_a.plot_with_collection_annotations_at(ax_left)
col_b.plot_with_collection_annotations_at(ax_right)
```

## Replicate averaging & automatic `±SD` error bands

Use `ContinuousSignal1D.average(signals)` to combine replicate traces, or
`ContinuousSignal1DCollection.average_similar_signals()` to group and average
replicates by name:

- Both merge all replicate axes into a sorted union, linearly interpolate each
  signal (`signal[x]`), and compute the mean and **population standard
  deviation (`ddof=0`)** into a 3rd DataFrame column named `Value_std`
  (accessible via `sig.value_std` or interpolated via `sig.std[x]`).
- `average_similar_signals(func_to_define_similarity=lambda x: x.split()[0])`
  groups signals sharing the same key, averages groups of 2+ signals, and keeps
  single-member groups unchanged.
- Whenever `sig.value_std is not None`, `plot_at()` (and therefore
  `collection.plot()`) **automatically** shades `value ± value_std` with
  `ax.fill_between()` using the curve's color at 25% of the line's alpha.

```python
# 1. Clean NaN rows (or drop corrupted replicates) BEFORE averaging.
clean_reps = []
for rep in replicates:
    rep.data = rep.data.dropna().reset_index(drop=True)
    if len(rep.data) > 0:
        clean_reps.append(rep)

avg = ContinuousSignal1D.average(clean_reps)
avg.name = "Sample A"

col = ContinuousSignal1DCollection.from_similar_signals([avg], name="Replicate mean ± SD")
col.set_default_annotations()

# 2. Pad y limits to include ±Value_std so error bands are not clipped.
y_lo = min((s.value - s.value_std).min() if s.value_std is not None else s.value.min() for s in col.signals)
y_hi = max((s.value + s.value_std).max() if s.value_std is not None else s.value.max() for s in col.signals)
pad = 0.05 * (y_hi - y_lo)
col.align_values([], y_lo - pad, y_hi + pad)
col.value_annotation.set_nice_ticks()

fig, ax = col.plot(mode=0)
```

### Averaging & error-band gotchas

- **Filter `NaN` values before averaging**: `average()` evaluates `np.interp`,
  `np.mean`, and `np.std`, so a single `NaN` in any replicate propagates into
  both mean and `Value_std`, and `set_default_annotations()` breaks when
  computing limits and ticks on `NaN`. Drop `NaN` rows with `dropna()` (or
  exclude bad replicates) first.
- **Error bands can clip without `align_values()`**: `set_default_annotations()`
  derives `value_annotation.limit` from column 1 (the mean) only. Call
  `col.align_values([], y_lo, y_hi)` followed by
  `col.value_annotation.set_nice_ticks()` to leave headroom for `±Value_std`.
- **Do not pass `marker=...` on signals with `Value_std`**: `plot_at()` forwards
  extra `**kwargs` to `ax.fill_between()`, whose `PolyCollection` rejects
  `marker` with `AttributeError`. If you need point markers on an averaged
  signal, set them after plotting via `line.set_marker("o")` on `ax.lines`.

Full runnable example:
[average_and_std_band.py](../examples/plotting/average_and_std_band.py).

## Difference spectra & peak annotation (`plot_peak_at`)

Subtracting two `ContinuousSignal1D` objects (`diff = sig_a - sig_b`, or
`sig_a.blank_with(sig_b, name=...)`) aligns them on their union axis and
automatically propagates `Value_std` via `np.hypot(sa, sb)` (a missing
`Value_std` on one operand is treated as exact, `0`).

To mark a peak within `[axis_left, axis_right]` directly on a DVRazer Axes, call
`sig.plot_peak_at(ax, axis_left, axis_right, type="vline", text_shift=(0, 0), text_digits=2, **kwargs)`:

- `type="vline"` draws a vertical line from `y = 0` to the peak height (default
  `linestyle="dashed"`) and annotates `f"{peak_axis:.{text_digits}f} {unit}: {peak_value:.{text_digits}f}"`
  shifted by `text_shift` in normalized `[0, 1]` Axes coordinates.
- `type="annotation"` draws only the text label `f"{peak_axis:.2f} {unit}"`
  (`text_digits` applies only to `type="vline"`).

```python
diff = holo_avg - apo_avg
diff.name = "Holo - Apo"

col = ContinuousSignal1DCollection.from_similar_signals(
    [holo_avg, apo_avg, diff], name="Difference spectrum"
)
# Required so each signal's value_annotation.limit matches the mode-0 y axis.
col.plot_args.align_value_limits = True
col.set_default_annotations()

fig, ax = col.plot(mode=0)
col["Holo - Apo"].plot_peak_at(
    ax, 400, 440, type="vline", text_shift=(0.02, 0.04), text_digits=1,
    color="crimson", linestyle="--",
)
```

### `plot_peak_at()` gotchas

- **Mode 0 vertical alignment**: When `align_value_limits` is left at its
  default (`None`), mode `0` temporarily borrows the collection union scale
  during `plot()` and then restores each signal's own `value_annotation.limit`.
  Calling `plot_peak_at()` afterwards uses the signal's individual limit and
  places the marker at the wrong height. Set
  `col.plot_args.align_value_limits = True` **before**
  `col.set_default_annotations()`, or call `col.align_values([], y_lo, y_hi)`
  before `plot_peak_at()`. Always invoke `plot_peak_at()` on `col[name]` (the
  copied signal inside the collection), not the original object.
- **`type="vline"` forwards `**kwargs` to both `vlines` and `annotate`**: Only
  `linestyle` is popped for `ax.vlines()`. Pass kwargs accepted by both artists
  (`color`, `alpha`, `zorder`, plus `linestyle`); do **not** pass `fontsize`
  (fails on `vlines`) or `linewidth` (fails on `annotate`). For text-only kwargs
  (`fontsize`, `ha`, `va`, `arrowprops`), use `type="annotation"` or build a
  custom overlay with `Signal.rescale()`.

Full runnable example:
[diff_spectrum_with_peaks.py](../examples/plotting/diff_spectrum_with_peaks.py).

## Normalized `[0, 1]` Axes coordinates & native overlays

DVRazer plots every continuous dimension in **normalized `[0, 1]` Axes
coordinates**: `Signal.rescale(array, limit, margin)` linearly maps
`[limit[0], limit[1]]` into `[margin[0], margin[1]]` (default `(0.0, 1.0)`),
locks `ax.set_xlim(0, 1)` and `ax.set_ylim(0, 1)`, and places physical values
solely on the tick labels.

Passing a raw physical coordinate such as `ax.axvline(410)` therefore draws far
outside the visible `[0, 1]` frame. Convert physical values with
`Signal.rescale()` first:

```python
import numpy as np
from dvrazer import Signal

fig, ax = col.plot(mode=0)

x_lim, x_mar = col.axis_annotation.limit, col.axis_annotation.margin
y_lim, y_mar = col.value_annotation.limit, col.value_annotation.margin

# Reference lines and shaded region from physical coordinates.
x_ref = Signal.rescale(410.0, x_lim, x_mar)
y_zero = Signal.rescale(0.0, y_lim, y_mar)
x0, x1 = Signal.rescale(np.array([500.0, 560.0]), x_lim, x_mar)

ax.axvline(x_ref, color="gray", linestyle="--", linewidth=1.0)
ax.axhline(y_zero, color="black", linestyle=":", linewidth=0.8)
ax.axvspan(x0, x1, color="gold", alpha=0.15, label="Q-band window")
ax.annotate(
    "410 nm",
    xy=(x_ref, Signal.rescale(0.8, y_lim, y_mar)),
    xytext=(x_ref + 0.05, 0.85),
    arrowprops={"arrowstyle": "->", "color": "gray"},
)
```

In mode `1` (twin y-axes), use `col.axis_annotation` for x and each signal's own
`sig.value_annotation.limit` / `margin` on that signal's Axes (`axes[i]`).

### Native zoomed inset

Rather than redrawing zoomed curves with raw `ax.plot()`, build a sliced
collection for the zoom window and draw it natively onto `ax.inset_axes()` with
`plot_with_collection_annotations_at()` (or `sig.plot_at(ax_inset)` for a single
bare curve):

```python
x_lo, x_hi = 500.0, 620.0
zoom_signals = [
    ContinuousSignal1D.from_data(
        sig.data[(sig.axis >= x_lo) & (sig.axis <= x_hi)].reset_index(drop=True),
        axis_name=sig.axis_annotation.name, axis_unit=sig.axis_annotation.unit,
        value_name=sig.value_annotation.name, value_unit=sig.value_annotation.unit,
        name=sig.name,
    )
    for sig in col.signals
]
zoom_col = ContinuousSignal1DCollection.from_similar_signals(zoom_signals, name="")
zoom_col.plot_args.cmap = col.plot_args.cmap
zoom_col.set_default_annotations()
zoom_col.align_axes(x_lo, x_hi)
zoom_col.axis_annotation.set_nice_ticks(target_ticks=4)
zoom_col.value_annotation.set_nice_ticks(target_ticks=4)

ax_inset = ax.inset_axes([0.52, 0.48, 0.44, 0.44])
zoom_col.plot_with_collection_annotations_at(ax_inset)
if ax_inset.legend_ is not None:
    ax_inset.legend_.remove()
ax_inset.set(title="", xlabel="", ylabel="")
ax_inset.tick_params(labelsize=8)
```

Full runnable example:
[native_plot_with_overlays.py](../examples/plotting/native_plot_with_overlays.py).

## Multi-series orthogonal styling (`color × linestyle`)

When comparing two experimental factors at once (e.g. sample condition encoded
by **color** and treatment/state encoded by **linestyle**), pass the per-series
color list through `plot_args.cmap`, let `col.plot(mode=0)` draw the base figure
(including any `±Value_std` bands), restyle `ax.lines` in `visible_signal_names`
order, and replace the legend with `Line2D` proxy handles:

```python
from matplotlib.lines import Line2D

# Order matches col.visible_signal_names:
# ["WT - control", "WT - treated", "Mutant - control", "Mutant - treated"]
col.plot_args.cmap = ["#1f77b4", "#1f77b4", "#d62728", "#d62728"]
linestyles = ["-", "--", "-", "--"]

fig, ax = col.plot(mode=0)
for line, ls in zip(ax.lines, linestyles):
    line.set_linestyle(ls)

color_handles = [
    Line2D([0], [0], color="#1f77b4", lw=2, label="WT"),
    Line2D([0], [0], color="#d62728", lw=2, label="Mutant"),
]
style_handles = [
    Line2D([0], [0], color="black", lw=2, linestyle="-", label="Control"),
    Line2D([0], [0], color="black", lw=2, linestyle="--", label="Treated"),
]
leg_color = ax.legend(handles=color_handles, title="Variant", loc="upper right")
ax.add_artist(leg_color)
ax.legend(handles=style_handles, title="Condition", loc="lower right")
```

Full runnable example:
[multi_series_styles.py](../examples/plotting/multi_series_styles.py).

## See also

- [Signal collections](concepts/signal-collection.md) — creating, indexing, and
  aligning collections.
- [Signal1D](concepts/signal-1d.md) — interpolation, arithmetic, error
  propagation, and peak detection.
- [Description annotations](concepts/desc-anno.md) — `ContDescAnno` limits,
  margins, and tick formatting.
- [Getting started](getting-started.md) — running bundled examples and CLI
  discovery.
