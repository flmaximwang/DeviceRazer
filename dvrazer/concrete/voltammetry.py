"""
``dvrazer.concrete.voltammetry`` --- 伏安法数据
====================================================================

电化学伏安法相关的具体信号类型:

- :class:`Voltammegram` : 循环伏安图
  - 继承 :class:`SegmentedContinuousSignal1D`
  - 电位 (Potential, V) 作为轴, 电流 (Current, A) 作为值
  - 数据按扫描段 (Segment) 组织
  - 绘制时默认在当前激活段的起点绘制实心圆点、终点绘制空心圆环

- :class:`VoltammegramPlotArgs` : 伏安法通用绘图参数
- :class:`VoltammegramCollection` : 伏安图集合

数据格式约定:
  ============  ============  =========  ========
  Sequence      Potential (V) Current(A) Segment
  ============  ============  =========  ========
  0             0.2           0.2        1
  1             0.22          0.3        1
  ...           ...           ...        ...
  10            0.4           0.4        1
  11            0.38          0.38       2
  ...           ...           ...        ...
  ============  ============  =========  ========
"""

from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Literal

import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
import numpy as np
import pandas as pd

from dvrazer.abstract.signal_1d import ContinuousSignal1D
from ..abstract.display import Signal1DPlotArgs
from ..abstract.signal_1d import SegmentedContinuousSignal1D
from ..abstract.signal_1d_collection import (
    Signal1DCollection,
    ContinuousSignal1DCollection,
)
from ..abstract import DescAnno, ContDescAnno


def _normalize_endpoint_mode(
    value: Any,
) -> Literal["both", "start", "end"] | Literal[False]:
    if isinstance(value, bool):
        return "both" if value else False
    if value is None:
        return False
    if value in ("both", "start", "end"):
        return value
    raise ValueError(
        f"show_endpoints must be 'both', 'start', 'end', or bool, got {value!r}"
    )


@dataclass(slots=True)
class VoltammegramPlotArgs(Signal1DPlotArgs):
    """伏安图集合通用绘图参数。"""

    show_endpoints: Literal["both", "start", "end"] | bool = "both"
    show_endpoints_legend: bool = True
    show_direction: bool = False
    invert_y: bool = True


class Voltammegram(SegmentedContinuousSignal1D):

    def __init__(self, data: pd.DataFrame, name: str = "Voltammegram"):
        """
        A voltammetry signal should looks like\n
        Sequence,Potential (V),Current (A),Segment\n
        0,0.2,0.2,1\n
        1,0.22,0.3,1\n
        ...\n
        10,0.4,0.4,1\n
        11,0.38,0.38,2\n
        ...\n
        """
        axis_anno = ContDescAnno(name="Potential", unit="V")
        value_anno = ContDescAnno(name="Current", unit="A")
        super().__init__(
            data=data,
            name=name,
            description_annotations=[axis_anno, value_anno],
        )
        self.active_segments = "all"
        self._plot_endpoint_defaults: tuple[
            Literal["both", "start", "end"] | Literal[False], bool
        ] | None = None

    def get_current_limit(self):
        return self.get_axis_limit()

    def get_voltage_limit(self):
        return self.get_value_limit()

    def plot_at(self, ax: plt.Axes, **kwargs):
        default_endpoints, default_direction = (
            self._plot_endpoint_defaults
            if self._plot_endpoint_defaults is not None
            else ("both", False)
        )
        endpoint_mode = _normalize_endpoint_mode(
            kwargs.pop("show_endpoints", default_endpoints)
        )
        show_direction = bool(kwargs.pop("show_direction", default_direction))

        handle = super().plot_at(ax, **kwargs)
        x = np.asarray(handle.get_xdata(), dtype=float)
        y = np.asarray(handle.get_ydata(), dtype=float)

        line_color = handle.get_color()
        lw = float(handle.get_linewidth() or 1.5)
        base_z = float(handle.get_zorder())

        endpoint_artists: list[Line2D] = []
        if endpoint_mode and len(x) > 0:
            # Draw hollow outer End ring below solid inner Start dot so that
            # closed cycles where Start == End render as a concentric bullseye.
            if endpoint_mode in ("both", "end"):
                (end_marker,) = ax.plot(
                    [x[-1]],
                    [y[-1]],
                    linestyle="none",
                    marker="o",
                    markersize=max(7.5, lw * 4.8),
                    markerfacecolor="white",
                    markeredgecolor=line_color,
                    markeredgewidth=max(1.4, lw * 0.95),
                    zorder=base_z + 1.0,
                    label="_nolegend_",
                )
                endpoint_artists.append(end_marker)
            if endpoint_mode in ("both", "start"):
                (start_marker,) = ax.plot(
                    [x[0]],
                    [y[0]],
                    linestyle="none",
                    marker="o",
                    markersize=max(5.0, lw * 3.1),
                    markerfacecolor=line_color,
                    markeredgecolor="white",
                    markeredgewidth=max(0.8, lw * 0.5),
                    zorder=base_z + 2.0,
                    label="_nolegend_",
                )
                endpoint_artists.append(start_marker)

        direction_artists: list[Any] = []
        if show_direction:
            seg_data = self.get_data_for_active_segments()
            if not seg_data.empty:
                axis_limit = self.get_axis_limit()
                axis_margin = self.get_axis_margin()
                value_limit = self.get_value_limit()
                value_margin = self.get_value_margin()
                for _, seg_df in seg_data.groupby("Segment", sort=False):
                    if len(seg_df) < 3:
                        continue
                    x_seg = np.asarray(
                        self.rescale(seg_df.iloc[:, 0], axis_limit, axis_margin),
                        dtype=float,
                    )
                    y_seg = np.asarray(
                        self.rescale(seg_df.iloc[:, 1], value_limit, value_margin),
                        dtype=float,
                    )
                    ds = np.hypot(np.diff(x_seg), np.diff(y_seg))
                    arc = np.concatenate(([0.0], np.cumsum(ds)))
                    total_len = float(arc[-1])
                    if total_len <= 1e-3:
                        continue
                    idx = int(np.searchsorted(arc, 0.25 * total_len))
                    idx = max(1, min(len(x_seg) - 2, idx))
                    lo = max(0, idx - 2)
                    hi = min(len(x_seg) - 1, idx + 2)
                    dx = float(x_seg[hi] - x_seg[lo])
                    dy = float(y_seg[hi] - y_seg[lo])
                    norm = float(np.hypot(dx, dy))
                    if norm <= 1e-6:
                        continue
                    ux, uy = dx / norm, dy / norm
                    step = min(0.015, 0.2 * total_len)
                    cx, cy = float(x_seg[idx]), float(y_seg[idx])
                    arrow = ax.annotate(
                        "",
                        xy=(cx + step * ux, cy + step * uy),
                        xytext=(cx - step * ux, cy - step * uy),
                        arrowprops=dict(
                            arrowstyle="-|>,head_width=0.28,head_length=0.45",
                            color=line_color,
                            lw=max(1.0, lw * 0.85),
                            shrinkA=0,
                            shrinkB=0,
                        ),
                        zorder=base_z + 1.5,
                    )
                    direction_artists.append(arrow)

        handle._dvrazer_endpoint_artists = tuple(endpoint_artists)
        handle._dvrazer_direction_artists = tuple(direction_artists)
        return handle


class VoltammegramCollection(ContinuousSignal1DCollection):

    def __init__(
        self,
        signals: list[Voltammegram] = None,
        name: str = "Default Voltammegram Collection",
        visible_signal_names: list[str] = None,
        figsize=None,
        description_annotations: list[ContDescAnno] = None,
        plot_args: VoltammegramPlotArgs = None,
    ):
        if signals is None:
            signals = []
        if description_annotations is None:
            axis_anno = ContDescAnno(
                name="Potential",
                unit="V",
                limit=(0, 0),
                margin=(0.1, 0.9),
            )
            value_anno = ContDescAnno(
                name="Current",
                unit="A",
                limit=(0, 0),
                margin=(0.1, 0.9),
            )
            description_annotations = [axis_anno, value_anno]
        if visible_signal_names is None:
            visible_signal_names = [sig.name for sig in signals]
        super().__init__(
            signals=signals,
            name=name,
            description_annotations=description_annotations,
            visible_signal_names=visible_signal_names,
            plot_args=plot_args if plot_args is not None else VoltammegramPlotArgs(),
        )
        self._runtime_marker_opts: tuple[
            Literal["both", "start", "end"] | Literal[False], bool, bool, bool
        ] | None = None
        self.set_default_annotations()

    def set_default_annotations(self):
        if not self.signals:
            return
        super().set_default_annotations()

    def __getitem__(self, key: str):
        res: Voltammegram = super().__getitem__(key)
        return res

    @contextmanager
    def _endpoint_plot_context(
        self,
        show_endpoints: Any,
        show_direction: bool,
        show_endpoints_legend: bool,
        invert_y: bool,
    ):
        endpoint_mode = _normalize_endpoint_mode(show_endpoints)
        opts = (endpoint_mode, bool(show_direction))
        prev_runtime = self._runtime_marker_opts
        prev_sig_defaults = [
            getattr(sig, "_plot_endpoint_defaults", None) for sig in self.signals
        ]
        self._runtime_marker_opts = (
            endpoint_mode,
            bool(show_direction),
            bool(show_endpoints_legend),
            bool(invert_y),
        )
        for sig in self.signals:
            if isinstance(sig, Voltammegram):
                sig._plot_endpoint_defaults = opts
        try:
            yield self._runtime_marker_opts
        finally:
            self._runtime_marker_opts = prev_runtime
            for sig, prev in zip(self.signals, prev_sig_defaults):
                if isinstance(sig, Voltammegram):
                    sig._plot_endpoint_defaults = prev

    def _current_marker_opts(
        self,
    ) -> tuple[Literal["both", "start", "end"] | Literal[False], bool, bool, bool]:
        if self._runtime_marker_opts is not None:
            return self._runtime_marker_opts
        return (
            _normalize_endpoint_mode(
                getattr(self.plot_args, "show_endpoints", "both")
            ),
            bool(getattr(self.plot_args, "show_direction", False)),
            bool(getattr(self.plot_args, "show_endpoints_legend", True)),
            bool(getattr(self.plot_args, "invert_y", True)),
        )

    @staticmethod
    def _apply_axis_inversion(ax: plt.Axes, invert_y: bool) -> None:
        if invert_y:
            ax.set_ylim(1, 0)
        else:
            ax.set_ylim(0, 1)

    def _append_endpoint_legend(
        self,
        ax: plt.Axes,
        endpoint_mode: Literal["both", "start", "end"] | Literal[False],
        show_endpoints_legend: bool,
    ) -> None:
        if not endpoint_mode or not show_endpoints_legend:
            return
        leg = ax.get_legend()
        if leg is None:
            return
        handles = list(leg.legend_handles)
        labels = [text.get_text() for text in leg.get_texts()]
        if endpoint_mode in ("both", "start"):
            handles.append(
                Line2D(
                    [],
                    [],
                    linestyle="none",
                    marker="o",
                    markersize=5.5,
                    markerfacecolor="0.25",
                    markeredgecolor="white",
                    markeredgewidth=0.8,
                )
            )
            labels.append("Start")
        if endpoint_mode in ("both", "end"):
            handles.append(
                Line2D(
                    [],
                    [],
                    linestyle="none",
                    marker="o",
                    markersize=7.5,
                    markerfacecolor="white",
                    markeredgecolor="0.25",
                    markeredgewidth=1.4,
                )
            )
            labels.append("End")
        ax.legend(
            handles=handles,
            labels=labels,
            ncols=self.plot_args.legend_cols,
            bbox_to_anchor=self.plot_args.legend_bbox_to_anchor,
            loc=self.plot_args.legend_loc,
        )

    def plot_with_collection_annotations_at(self, ax: plt.Axes, **kwargs):
        endpoint_mode, show_direction, show_legend, invert_y = (
            self._current_marker_opts()
        )
        with self._endpoint_plot_context(
            endpoint_mode, show_direction, show_legend, invert_y
        ):
            super().plot_with_collection_annotations_at(ax, **kwargs)
        self._apply_axis_inversion(ax, invert_y)
        self._append_endpoint_legend(ax, endpoint_mode, show_legend)

    def plot_with_all_annotations(self, axis_shift, **kwargs):
        endpoint_mode, show_direction, show_legend, invert_y = (
            self._current_marker_opts()
        )
        with self._endpoint_plot_context(
            endpoint_mode, show_direction, show_legend, invert_y
        ):
            fig, axes = super().plot_with_all_annotations(axis_shift, **kwargs)
        for ax_i in axes:
            self._apply_axis_inversion(ax_i, invert_y)
        if axes:
            self._append_endpoint_legend(axes[0], endpoint_mode, show_legend)
        return fig, axes

    def plot_separately(self, **kwargs):
        endpoint_mode, show_direction, show_legend, invert_y = (
            self._current_marker_opts()
        )
        with self._endpoint_plot_context(
            endpoint_mode, show_direction, show_legend, invert_y
        ):
            fig, axes = super().plot_separately(**kwargs)
        if isinstance(axes, plt.Axes):
            self._apply_axis_inversion(axes, invert_y)
        else:
            for row in axes:
                for ax_i in row:
                    self._apply_axis_inversion(ax_i, invert_y)
        return fig, axes

    def plot(self, **kwargs):
        show_endpoints = kwargs.pop(
            "show_endpoints", getattr(self.plot_args, "show_endpoints", "both")
        )
        show_direction = kwargs.pop(
            "show_direction", getattr(self.plot_args, "show_direction", False)
        )
        show_endpoints_legend = kwargs.pop(
            "show_endpoints_legend",
            getattr(self.plot_args, "show_endpoints_legend", True),
        )
        invert_y = kwargs.pop(
            "invert_y", getattr(self.plot_args, "invert_y", True)
        )
        with self._endpoint_plot_context(
            show_endpoints, show_direction, show_endpoints_legend, invert_y
        ):
            return super().plot(**kwargs)
