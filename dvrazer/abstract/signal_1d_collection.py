"""
``dvrazer.abstract.signal_1d_collection`` --- 1D 信号集合
=============================================================================

该模块实现了 :class:`SignalCollection` 的一维信号集合子类:

- :class:`Signal1DCollection` : 容纳多个 ``Signal1D``, 支持:
  - ``from_folder`` / ``from_similar_signals`` : 便捷构造器
  - ``align_axes`` / ``align_values`` : 对齐坐标轴范围
  - ``plot`` : 三种绘图模式 (0=单图多线, 1=多轴对比, 2=分面绘图)
  - ``set_default_annotations`` : 自动推断各信号的范围和刻度

- :class:`ContinuousSignal1DCollection` : 只容纳 ``ContinuousSignal1D``,
  增加了 ``average_similar_signals`` 按名称分组求平均。
"""

from typing import Callable, Iterable, Literal, overload
from dataclasses import dataclass, field
from copy import deepcopy
from pathlib import Path
import numpy as np
import pandas as pd
from .signal import ContDescAnno, DiscDescAnno
from .signal_collection import SignalCollection
from .signal_1d import Signal1D, ContinuousSignal1D
from .display import (
    Signal1DPlotArgs,
    _DEFAULT_MARGIN_CM,
    _DEFAULT_WSPACE_CM,
    _DEFAULT_HSPACE_CM,
)
import matplotlib.pyplot as plt


@dataclass
class Signal1DCollection(SignalCollection):

    signal_type: type = Signal1D
    signals: list[Signal1D] = field(default_factory=list)
    plot_args: Signal1DPlotArgs = field(default_factory=Signal1DPlotArgs)
    # display_modes = ["main_signal_axis", "all_axis", "separate", "denoted_axis"]

    # ==================== Properties for axis description ====================

    @property
    def axis_annotation(self):
        axis_annotation: ContDescAnno = self.description_annotations[0]
        return axis_annotation

    # ==================== Properties for value description ====================

    @property
    def value_annotation(self):
        return self.description_annotations[1]

    @value_annotation.setter
    def value_annotation(self, new_value_description):
        self.description_annotations[1] = new_value_description

    # ============================ Constructors ============================

    @classmethod
    def from_similar_signals(
        cls,
        signals: list[Signal1D],
        name="Untitled",
        signal_names: list[str] | None = None,
    ):
        """
        Quickly create a Signal1DCollection from a list of similar Signal1D.
        Similar signals are defined as the signals sharing the same axis and value annotations.
        The axis and value annotations of the collection will be inherited from the first signal in the list.

        Parameters
        ----------
        signals : list[Signal1D]
            The signals to be added to the collection. They are deep-copied
            before being added, so modifying the signals or their annotations
            in the collection will NOT affect the original signals.
        name : str
            The name of the collection.
        signal_names : list[str], optional
            If given, rename the copied signals accordingly.
            Must have the same length as *signals*.
        """

        axis_annotation = deepcopy(signals[0].axis_annotation)
        value_annotation = deepcopy(signals[0].value_annotation)

        copied_signals = [deepcopy(signal) for signal in signals]
        if signal_names is not None:
            if len(signal_names) != len(copied_signals):
                raise ValueError(
                    f"The length of signal_names ({len(signal_names)}) should be the same as "
                    f"the number of signals ({len(copied_signals)})."
                )
            for signal, signal_name in zip(copied_signals, signal_names):
                signal.name = signal_name

        result = cls(
            signals=copied_signals,
            description_annotations=[axis_annotation, value_annotation],
            visible_signal_names=[signal.name for signal in copied_signals],
            name=name,
        )
        return result

    @classmethod
    def merge(
        cls,
        signal_collections: list["Signal1DCollection"],
        name="Merged Signal1DCollection",
        signal_renaming=True,
    ) -> "Signal1DCollection":
        signals: list[Signal1D] = []
        signal_names: list[str] = []
        for signal_collection in signal_collections:
            for signal in signal_collection.signals:
                if signal_renaming:
                    signal_names.append(f"{signal_collection.name}_{signal.name}")
                else:
                    signal_names.append(signal.name)
                signals.append(signal)
        return cls.from_similar_signals(signals, name=name, signal_names=signal_names)

    def extend_signals(self, new_signals: list[Signal1D]) -> None:
        for signal in new_signals:
            if signal.name in self.signal_names:
                raise ValueError(
                    f"Signal name {signal.name} already exists in the collection"
                )
            self.signals.append(signal)
            self.visible_signal_names.append(signal.name)

    # ============================ Aligner ============================

    def align_axes(self, *axis_limit) -> None:
        """
        Align the axis limits of all signals in the collection to the same axis limits.
        """
        for signal in self.signals:
            signal.axis_annotation.limit = [*axis_limit]
        self.axis_annotation.limit = [*axis_limit]

    def align_values(self, signal_names: list[str], *value_limit) -> None:
        """
        Align the value limits of selected signals in the collection to the same value limits.
        """
        if not signal_names:
            # Align values for all continuous signals
            signal_names = []
            for signal in self.signals:
                if isinstance(signal, ContinuousSignal1D):
                    signal_names.append(signal.name)
        # Align selected signals
        for signal_name in signal_names:
            signal_value_annotation: ContDescAnno = self[signal_name].value_annotation
            signal_value_annotation.limit = [*value_limit]
        value_annotation: ContDescAnno = self.value_annotation
        value_annotation.limit = [*value_limit]

    @classmethod
    def from_folder(cls, folder: str | Path, **kwargs):
        """
        Import multiple .csv files from one folder
        """
        folder = Path(folder)
        signals = []
        for file in sorted(folder.glob("*.csv")):
            signal = cls.signal_type.from_csv(file, **kwargs)
            signals.append(signal)
        result = cls.from_similar_signals(signals)
        result.name = folder.name
        return result

    # ==================== Fixed-size Axes helper ====================

    @overload
    def _make_axes(
        self, nrows: Literal[1] = 1, ncols: Literal[1] = 1
    ) -> tuple[plt.Figure, plt.Axes]: ...

    @overload
    def _make_axes(
        self, nrows: int, ncols: int
    ) -> tuple[plt.Figure, list[list[plt.Axes]]]: ...

    def _make_axes(self, nrows=1, ncols=1):
        """
        Create a Figure and Axes with a fixed data-area size (*ax_size*).

        When ``self.plot_args.ax_size`` is set, the Axes data area (between
        spines, not including labels, ticks, or legend) is exactly *ax_size*
        **cm**.  The Figure is sized to accommodate the data area plus margins
        (``plot_args.margin``, in cm), and the Axes position is set
        explicitly — **tight_layout is NOT called**, so the data area
        dimensions are guaranteed identical across plots regardless of legend
        width or tick-label length.

        When ``ax_size`` is ``None``, falls back to :func:`plt.subplots` with
        default sizing (backward-compatible).

        In a multi-row / multi-column grid the data areas are separated by
        ``plot_args.hspace_cm`` / ``plot_args.wspace_cm`` (cm); a gap is
        only applied along an axis that actually has more than one
        subplot.  ``None`` falls back to the module defaults, so a fixed
        ``margin`` (no auto-measurement) still gets a sane gap.

        Parameters
        ----------
        nrows, ncols : int
            Grid dimensions.

        Returns
        -------
        ``(fig, ax)`` for 1\u00d71,
        ``(fig, axes_2d)`` for larger grids.
        ``axes_2d`` is ``list[list[plt.Axes]]``.
        """
        ax_size = self.plot_args.ax_size
        if ax_size is None:
            fig, a = plt.subplots(nrows, ncols)
            if nrows == 1 and ncols == 1:
                return fig, a
            # Normalise to list[list[Axes]]
            if nrows == 1:
                return fig, [list(a)]
            if ncols == 1:
                return fig, [[ax] for ax in a]
            return fig, a.tolist()

        # ---- fixed-size layout ------------------------------------------------
        # matplotlib uses inches internally; convert ax_size from cm.
        margin = self.plot_args.margin
        if margin is None:
            raise RuntimeError(
                "plot_args.margin is None — call plot() to auto-measure it, "
                "or set plot_args.margin explicitly"
            )
        aw = ax_size[0] / 2.54
        ah = ax_size[1] / 2.54

        ml, mr, mb, mt = margin  # cm
        ml, mr, mb, mt = ml / 2.54, mr / 2.54, mb / 2.54, mt / 2.54  # → inches

        wspace_cm = (
            self.plot_args.wspace_cm
            if self.plot_args.wspace_cm is not None
            else _DEFAULT_WSPACE_CM
        )
        hspace_cm = (
            self.plot_args.hspace_cm
            if self.plot_args.hspace_cm is not None
            else _DEFAULT_HSPACE_CM
        )
        wspace_in = (wspace_cm / 2.54) if ncols > 1 else 0.0
        hspace_in = (hspace_cm / 2.54) if nrows > 1 else 0.0

        fig_w = aw * ncols + wspace_in * max(0, ncols - 1) + ml + mr
        fig_h = ah * nrows + hspace_in * max(0, nrows - 1) + mb + mt

        fig = plt.figure(figsize=(fig_w, fig_h))

        axes_2d = []
        for row in range(nrows):
            row_axes = []
            for col in range(ncols):
                left = (ml + col * (aw + wspace_in)) / fig_w
                bottom = (mb + (nrows - 1 - row) * (ah + hspace_in)) / fig_h
                row_axes.append(
                    fig.add_axes(
                        (
                            left,
                            bottom,
                            aw / fig_w,
                            ah / fig_h,
                        )
                    )
                )
            axes_2d.append(row_axes)

        if nrows == 1 and ncols == 1:
            return fig, axes_2d[0][0]
        return fig, axes_2d

    # ==================== Auto-measured margins ====================

    def _auto_measure_margins(self, mode: int | None = None, **kwargs) -> None:
        """Draw a tentative figure, measure the label extents, and store the
        measured margins (cm) into ``plot_args.margin``.

        Called when ``plot_args.margin`` is ``None`` (the default): the
        fixed-size layout needs margins before the labels exist, so we
        first build with the default constants, measure how much space
        the labels really take, then rebuild with the measured values.
        The measured margins are cached in ``plot_args.margin``, so only
        the first :meth:`plot` call pays for the extra draw.

        Parameters
        ----------
        mode : int, optional
            Display mode used for the tentative figure.  Defaults to
            ``plot_args.mode``.  :meth:`plot` passes the mode it is about
            to draw, so that ``plot(mode=...)`` measures the margins of
            the requested layout instead of the configured one.
        """
        if mode is None:
            mode = self.plot_args.mode
        orig_wspace = self.plot_args.wspace_cm
        orig_hspace = self.plot_args.hspace_cm
        #: Gap values that end up in plot_args when this call returns: the
        #: measured ones for an unset gap in a multi-cell mode-2 grid, the
        #: original values otherwise.
        new_wspace, new_hspace = orig_wspace, orig_hspace

        self.plot_args.margin = _DEFAULT_MARGIN_CM
        if mode == 2:
            # Reserve a sane gap for the tentative grid: measuring the gap
            # from a layout whose columns already touch would be circular.
            # Explicitly configured gaps are kept as they are.
            if orig_wspace is None:
                self.plot_args.wspace_cm = _DEFAULT_WSPACE_CM
            if orig_hspace is None:
                self.plot_args.hspace_cm = _DEFAULT_HSPACE_CM
        try:
            if mode == 0:
                fig, axes = self.plot_with_collection_annotations(**kwargs)
            elif mode == 1:
                axis_shift = kwargs.pop("axis_shift", self.plot_args.axis_shift)
                fig, axes = self.plot_with_all_annotations(
                    axis_shift=axis_shift, **kwargs
                )
            elif mode == 2:
                fig, axes = self.plot_separately(**kwargs)
            else:
                raise ValueError(f"Unknown display mode: {mode!r}")
            fig.canvas.draw()
            measured = self._measure_label_margins(fig)
            if mode == 2 and isinstance(axes, list):
                measured_wspace, measured_hspace = self._measure_interior_spacing(
                    fig, axes
                )
                if orig_wspace is None:
                    new_wspace = measured_wspace
                if orig_hspace is None:
                    new_hspace = measured_hspace
            plt.close(fig)
            self.plot_args.margin = measured
            self.plot_args.wspace_cm = new_wspace
            self.plot_args.hspace_cm = new_hspace
        finally:
            # Never leak the temporary defaults (other modes, explicit gaps,
            # single-row / single-column grids, or an early failure).
            self.plot_args.wspace_cm = new_wspace
            self.plot_args.hspace_cm = new_hspace

    @staticmethod
    def _measure_label_margins(fig) -> tuple[float, float, float, float]:
        """Measure the space (cm) labels need around each Axes of *fig*.

        Returns ``(left, right, bottom, top)`` margins such that no label
        (tick labels, axis labels, titles, legends, shifted twin spines)
        sticks out of the figure, plus a small padding.  Requires the
        figure to be drawn already.
        """
        pad_in = 0.1  # inches of breathing room
        dpi = fig.dpi
        overhang = {"left": 0.0, "right": 0.0, "bottom": 0.0, "top": 0.0}
        for ax in fig.axes:
            if not ax.get_visible():
                continue
            ax_bb = ax.get_window_extent()
            artists = [ax.xaxis.label, ax.yaxis.label, ax.title]
            artists += list(ax.get_xticklabels()) + list(ax.get_yticklabels())
            if ax.legend_ is not None:
                artists.append(ax.legend_)
            for art in artists:
                try:
                    bb = art.get_window_extent()
                except Exception:
                    continue
                if bb.width == 0 and bb.height == 0:
                    continue
                overhang["left"] = max(overhang["left"], max(0.0, ax_bb.x0 - bb.x0))
                overhang["right"] = max(overhang["right"], max(0.0, bb.x1 - ax_bb.x1))
                overhang["bottom"] = max(overhang["bottom"], max(0.0, ax_bb.y0 - bb.y0))
                overhang["top"] = max(overhang["top"], max(0.0, bb.y1 - ax_bb.y1))
        return (
            (overhang["left"] / dpi + pad_in) * 2.54,
            (overhang["right"] / dpi + pad_in) * 2.54,
            (overhang["bottom"] / dpi + pad_in) * 2.54,
            (overhang["top"] / dpi + pad_in) * 2.54,
        )

    @staticmethod
    def _measure_interior_spacing(
        fig, axes
    ) -> tuple[float | None, float | None]:
        """Measure the gaps (cm) needed between subplot columns / rows.

        *axes* is the ``nrows x ncols`` grid of Axes of an already-drawn
        figure.  The horizontal gap is the largest label overhang on the
        right side of the axes in ``col < ncols - 1`` plus the largest
        overhang on the left side of the axes in ``col > 0`` plus a small
        padding: that way the y-labels / y-tick labels of column ``col``
        can never reach the data area of column ``col - 1``.  The vertical
        gap is the analogous sum for the bottom overhang of the rows above
        and the top overhang (title) of the rows below.

        Returns
        -------
        (wspace_cm, hspace_cm)
            ``None`` for an axis without adjacent subplots (single column
            or single row), so no artificial gap is stored.
        """
        nrows = len(axes)
        ncols = len(axes[0]) if nrows else 0
        if nrows == 0 or ncols == 0:
            return None, None

        dpi = fig.dpi
        pad_px = 0.1 * dpi  # inches of breathing room between columns/rows

        # Label overhang of every Axes, per side, in pixels.
        overhang: dict[tuple[int, int], dict[str, float]] = {}
        for row in range(nrows):
            for col in range(ncols):
                ax = axes[row][col]
                if not ax.get_visible():
                    continue
                ax_bb = ax.get_window_extent()
                sides = {"left": 0.0, "right": 0.0, "bottom": 0.0, "top": 0.0}
                artists = [ax.xaxis.label, ax.yaxis.label, ax.title]
                artists += list(ax.get_xticklabels()) + list(ax.get_yticklabels())
                if ax.legend_ is not None:
                    artists.append(ax.legend_)
                for art in artists:
                    try:
                        bb = art.get_window_extent()
                    except Exception:
                        continue
                    if bb.width == 0 and bb.height == 0:
                        continue
                    sides["left"] = max(sides["left"], max(0.0, ax_bb.x0 - bb.x0))
                    sides["right"] = max(sides["right"], max(0.0, bb.x1 - ax_bb.x1))
                    sides["bottom"] = max(
                        sides["bottom"], max(0.0, ax_bb.y0 - bb.y0)
                    )
                    sides["top"] = max(sides["top"], max(0.0, bb.y1 - ax_bb.y1))
                overhang[(row, col)] = sides

        def _cm(px: float) -> float:
            return px / dpi * 2.54

        wspace_cm: float | None = None
        if ncols > 1:
            right = max(
                (
                    overhang[(row, col)]["right"]
                    for row in range(nrows)
                    for col in range(ncols - 1)
                    if (row, col) in overhang
                ),
                default=0.0,
            )
            left = max(
                (
                    overhang[(row, col)]["left"]
                    for row in range(nrows)
                    for col in range(1, ncols)
                    if (row, col) in overhang
                ),
                default=0.0,
            )
            wspace_cm = max(0.5, _cm(right + left + pad_px))

        hspace_cm: float | None = None
        if nrows > 1:
            bottom = max(
                (
                    overhang[(row, col)]["bottom"]
                    for row in range(nrows - 1)
                    for col in range(ncols)
                    if (row, col) in overhang
                ),
                default=0.0,
            )
            top = max(
                (
                    overhang[(row, col)]["top"]
                    for row in range(1, nrows)
                    for col in range(ncols)
                    if (row, col) in overhang
                ),
                default=0.0,
            )
            hspace_cm = max(0.5, _cm(bottom + top + pad_px))

        return wspace_cm, hspace_cm

    def plot_with_collection_annotations(self, **kwargs) -> tuple[plt.Figure, plt.Axes]:

        fig, ax = self._make_axes(1, 1)
        self.plot_with_collection_annotations_at(ax, **kwargs)
        if self.plot_args.ax_size is None:
            fig.tight_layout()

        return fig, ax

    def _plot_signal_at_with_collection_limit(self, signal, ax: plt.Axes, **kwargs):
        """Plot *signal* on *ax*, borrowing the collection value scale (mode 0).

        Mode 0 draws every signal on the collection union scale, but the
        per-signal ``value_annotation.limit`` has to survive the call:
        modes 1 and 2 draw each signal with its own limit.  The limit is
        therefore swapped only around ``plot_at`` and restored in a
        ``finally`` block, so a failing line cannot corrupt the collection
        annotations either.

        With ``plot_args.align_value_limits is False`` the per-signal limit
        is used as-is, even in mode 0.
        """
        value_annotation = getattr(signal, "value_annotation", None)
        if (
            isinstance(value_annotation, ContDescAnno)
            and isinstance(self.value_annotation, ContDescAnno)
            and self.value_annotation.limit is not None
            and self.plot_args.align_value_limits is not False
        ):
            original_limit = value_annotation.limit
            value_annotation.limit = self.value_annotation.limit
            try:
                return signal.plot_at(ax, **kwargs)
            finally:
                value_annotation.limit = original_limit
        return signal.plot_at(ax, **kwargs)

    def plot_with_collection_annotations_at(self, ax: plt.Axes, **kwargs):

        cmap = self.plot_args.cmap
        cmap_limit = self.plot_args.cmap_limit
        legend_cols = self.plot_args.legend_cols
        legend_bbox_to_anchor = self.plot_args.legend_bbox_to_anchor
        legend_loc = self.plot_args.legend_loc

        handles = []

        if cmap is None:
            for i, signal_name in enumerate(self.visible_signal_names):
                signal: Signal1D = self[signal_name]
                handles.append(
                    self._plot_signal_at_with_collection_limit(
                        signal, ax, color=f"C{i}", **kwargs
                    )
                )
        elif isinstance(cmap, Callable):
            my_len = len(self.visible_signal_names)
            if my_len > 1:
                for i, signal_name in enumerate(self.visible_signal_names):
                    signal = self[signal_name]
                    handles.append(
                        self._plot_signal_at_with_collection_limit(
                            signal,
                            ax,
                            color=cmap(
                                i / (my_len - 1) * (cmap_limit[1] - cmap_limit[0])
                                + cmap_limit[0]
                            ),
                            **kwargs,
                        )
                    )
            else:
                signal = self[self.visible_signal_names[0]]
                handles.append(
                    self._plot_signal_at_with_collection_limit(
                        signal, ax, color=cmap(1.0), **kwargs
                    )
                )
        elif isinstance(cmap, Iterable):
            if len(cmap) != len(self.visible_signal_names):
                raise ValueError(
                    "The length of colormap should be the same as the number of visible signals"
                    f" (expected {len(self.visible_signal_names)}, got {len(cmap)})"
                )
            for i, signal_name in enumerate(self.visible_signal_names):
                signal = self[signal_name]
                handles.append(
                    self._plot_signal_at_with_collection_limit(
                        signal, ax, color=cmap[i], **kwargs
                    )
                )
        else:
            raise ValueError("Invalid colormap")
        xticks = self.axis_annotation.ticks
        xticklabels = self.axis_annotation.ticklabels
        ax.set_xticks(xticks)
        ax.set_xticklabels(xticklabels)
        minor_xticks = self.axis_annotation.ticks_minor
        if minor_xticks is not None and len(minor_xticks) > 0:
            ax.set_xticks(minor_xticks, minor=True)
        if isinstance(self.value_annotation, ContDescAnno):
            yticks = self.value_annotation.ticks
            yticklabels = self.value_annotation.ticklabels
            ax.set_yticks(yticks)
            ax.set_yticklabels(yticklabels)
            minor_yticks = self.value_annotation.ticks_minor
            if minor_yticks is not None and len(minor_yticks) > 0:
                ax.set_yticks(minor_yticks, minor=True)
        ax.set_xlim(0, 1)
        ax.set_ylim(0, 1)
        ax.set_xlabel(self.axis_annotation.label)
        ax.set_ylabel(self.value_annotation.label)
        ax.legend(
            handles=handles,
            ncols=legend_cols,
            bbox_to_anchor=legend_bbox_to_anchor,
            loc=legend_loc,
        )
        ax.set_title(self.name)

    def plot_with_all_annotations(
        self, axis_shift, **kwargs
    ) -> tuple[plt.Figure, list[plt.Axes]]:
        fig, ax = self._make_axes(1, 1)
        twins: list[plt.Axes] = []
        handles: list[plt.Line2D] = []
        legend_bbox_to_anchor = self.plot_args.legend_bbox_to_anchor
        legend_loc = self.plot_args.legend_loc

        counter = 0
        has_primary_continuous = False
        for i, signal_name in enumerate(self.visible_signal_names):
            signal = self[signal_name]
            if not isinstance(signal, ContinuousSignal1D):
                # Discrete signals (e.g. collected fractions) are drawn on the
                # primary Axes in the same [0, 1] coordinates and do not own a
                # y axis.  Drawing them here also keeps the shared x axis
                # available when a discrete signal is listed first.
                handles.append(signal.plot_at(ax, color=f"C{i}", **kwargs))
                continue
            if not has_primary_continuous:
                # The first continuous signal controls the shared x axis
                # (and provides the primary y axis annotations).
                ax_to_plot = ax
                has_primary_continuous = True
            else:  # Other continuous signals share the same x axis
                twins.append(ax.twinx())
                twins[-1].spines.right.set_position(("axes", 1 + axis_shift * counter))
                counter += 1
                ax_to_plot = twins[-1]
            handle = signal.plot_at(ax_to_plot, color=f"C{i}", **kwargs)
            ax_to_plot.tick_params(axis="y", colors=handle.get_color())
            ax_to_plot.yaxis.label.set_color(handle.get_color())
            ax_to_plot.set_ylim([0, 1])
            ax_to_plot.set_ylabel(signal.value_annotation.label)
            ax_to_plot.set_yticks(signal.value_annotation.ticks)
            ax_to_plot.set_yticklabels(signal.value_annotation.ticklabels)
            minor_yticks = signal.value_annotation.ticks_minor
            if minor_yticks is not None and len(minor_yticks) > 0:
                ax_to_plot.set_yticks(minor_yticks, minor=True)

            handles.append(handle)

        if not has_primary_continuous:
            plt.close(fig)
            raise TypeError(
                "Mode 1 needs at least one ContinuousSignal1D to label the "
                "shared x axis; none of the visible signals is continuous."
            )

        ax.set_xlabel(self.axis_annotation.label)
        ax.set_xticks(self.axis_annotation.ticks)
        ax.set_xticklabels(self.axis_annotation.ticklabels)
        minor_xticks = self.axis_annotation.ticks_minor
        if minor_xticks is not None and len(minor_xticks) > 0:
            ax.set_xticks(minor_xticks, minor=True)
        ax.set_xlim(0, 1)
        ax.legend(handles=handles, loc=legend_loc, bbox_to_anchor=legend_bbox_to_anchor)
        ax.set_title(self.name)
        if self.plot_args.ax_size is None:
            fig.tight_layout()
            fig.subplots_adjust(right=1 - axis_shift * counter)
        return fig, [ax] + twins

    def plot_separately(self, **kwargs) -> tuple[plt.Figure, list[list[plt.Axes]]]:
        row_num = kwargs.pop("row", 0)
        col_num = kwargs.pop("col", 0)
        if row_num == 0 and col_num == 0:
            # 尽可能按照正方形进行 plot
            row_num = (
                int(np.sqrt(len(self.visible_signal_names))) + 1
                if np.sqrt(len(self.visible_signal_names)) % 1 != 0
                else int(np.sqrt(len(self.visible_signal_names)))
            )
            col_num = (
                len(self.visible_signal_names) // row_num + 1
                if len(self.visible_signal_names) % row_num != 0
                else len(self.visible_signal_names) // row_num
            )
        elif row_num == 0:
            # 按照 col_num 调整 row_num
            row_num = (
                len(self.visible_signal_names) // col_num + 1
                if len(self.visible_signal_names) % col_num != 0
                else len(self.visible_signal_names) // col_num
            )
        elif col_num == 0:
            # 按照 row_num 调整 col_num
            col_num = (
                len(self.visible_signal_names) // row_num + 1
                if len(self.visible_signal_names) % row_num != 0
                else len(self.visible_signal_names) // row_num
            )

        if row_num * col_num < len(self.visible_signal_names):
            raise ValueError(
                f"{row_num} rows and {col_num} columns are not enough to plot {len(self.visible_signal_names)} signals."
            )

        fig, axes = self._make_axes(row_num, col_num)

        for i, signal_name in enumerate(self.visible_signal_names):
            signal = self[signal_name]
            row_index = i // col_num
            col_index = i % col_num
            signal.plot_at(axes[row_index][col_index], **kwargs)
            axes[row_index][col_index].set_title(signal_name)
            axes[row_index][col_index].set_xlabel(self.axis_annotation.label)
            axes[row_index][col_index].set_ylabel(signal.value_annotation.label)
            xticks, xticklabels = (
                signal.axis_annotation.ticks,
                signal.axis_annotation.ticklabels,
            )
            axes[row_index][col_index].set_xticks(xticks)
            axes[row_index][col_index].set_xticklabels(xticklabels)
            minor_xticks = signal.axis_annotation.ticks_minor
            if minor_xticks is not None and len(minor_xticks) > 0:
                axes[row_index][col_index].set_xticks(minor_xticks, minor=True)
            value_annotation = signal.value_annotation
            if hasattr(value_annotation, "ticks") and hasattr(
                value_annotation, "ticklabels"
            ):
                # Continuous value annotations carry real tick positions.
                axes[row_index][col_index].set_yticks(value_annotation.ticks)
                axes[row_index][col_index].set_yticklabels(
                    value_annotation.ticklabels
                )
                minor_yticks = getattr(value_annotation, "ticks_minor", None)
                if minor_yticks is not None and len(minor_yticks) > 0:
                    axes[row_index][col_index].set_yticks(minor_yticks, minor=True)
            else:
                # Discrete signals (e.g. a collected-fraction log) use a plain
                # DescAnno for their value, which has no tick positions: they
                # are drawn in [0, 1] coordinates, so leave the y axis bare.
                axes[row_index][col_index].set_yticks([])
            axes[row_index][col_index].set_xlim(0, 1)
            axes[row_index][col_index].set_ylim(0, 1)
        if self.plot_args.ax_size is None:
            fig.tight_layout()
        return fig, axes

    def plot(self, **kwargs):
        """Plot the collection.

        ``mode`` can be passed as a keyword argument to override
        ``plot_args.mode`` for this call only; ``plot_args.mode`` itself is
        left unchanged::

            col.plot_args.mode = 0
            fig, ax = col.plot(mode=1)     # draws with mode 1
            assert col.plot_args.mode == 0 # unchanged

        Parameters
        ----------
        mode : int, optional
            0: plot with collection annotations (one Axes);
            1: plot with all value labels (shared x, one twin y-axis per
            continuous signal);
            2: plot separately (one subplot per visible signal).
            Defaults to ``plot_args.mode``.
        legend_cols : int, default 1, number of columns in the legend
        **kwargs
            Forwarded to the underlying ``plot_*`` method and then to the
            signals' ``plot_at`` (Line2D kwargs such as ``linewidth``,
            ``alpha``, ``linestyle``, ``marker``).
        """
        mode = kwargs.pop("mode", self.plot_args.mode)
        if mode not in (0, 1, 2):
            raise ValueError(f"Unknown display mode: {mode!r}")
        if self.plot_args.ax_size is not None and self.plot_args.margin is None:
            self._auto_measure_margins(mode=mode, **kwargs)
        if mode == 0:
            # Axes containing only 1 subplot
            fig, ax = self.plot_with_collection_annotations(**kwargs)
            ax.set_title(self.name)
            return fig, ax
        if mode == 1:
            # Axes containing multiple shared-x subplots
            axis_shift = kwargs.pop("axis_shift", self.plot_args.axis_shift)
            fig, axes = self.plot_with_all_annotations(axis_shift=axis_shift, **kwargs)
            axes[0].set_title(self.name)
            return fig, axes
        # mode == 2: Axes containing multiple subplots
        fig, axes = self.plot_separately(**kwargs)
        return fig, axes

    def _copy_collection_value_ticks_to_signals(self) -> None:
        """Copy the collection value annotation's ticks to every continuous signal.

        Used when ``plot_args.align_value_limits is True``: the per-signal
        value limits were aligned to the collection union, so their tick
        floor / spacing must be aligned too.
        """
        value_annotation = self.value_annotation
        if not isinstance(value_annotation, ContDescAnno):
            return
        for signal in self.signals:
            if not isinstance(signal, ContinuousSignal1D):
                continue
            signal.value_annotation.ticklabel_floor = value_annotation.ticklabel_floor
            signal.value_annotation.ticklabel_space_major = (
                value_annotation.ticklabel_space_major
            )
            signal.value_annotation.ticklabel_space_minor = (
                value_annotation.ticklabel_space_minor
            )

    def set_default_annotations(self):
        axis_limit = None
        for signal in self.signals:
            axis_data = signal.data.iloc[:, 0]
            axis_min = min(axis_data)
            axis_max = max(axis_data)
            axis_limit = (
                (axis_min, axis_max)
                if axis_limit is None
                else (min(axis_limit[0], axis_min), max(axis_limit[1], axis_max))
            )
        if axis_limit[1] == axis_limit[0]:
            raise ValueError("All signals have the same axis data.")
        self.align_axes(*axis_limit)
        # 1/2/5 "nice" ticks for the shared x axis.  Modes 1 and 2 draw the
        # per-signal annotations, so the tick floor / spacings have to be
        # copied down to every signal as well (the limits were already
        # aligned by align_axes above).
        self.axis_annotation.set_nice_ticks()
        for signal in self.signals:
            signal.axis_annotation.ticklabel_floor = (
                self.axis_annotation.ticklabel_floor
            )
            signal.axis_annotation.ticklabel_space_major = (
                self.axis_annotation.ticklabel_space_major
            )
            signal.axis_annotation.ticklabel_space_minor = (
                self.axis_annotation.ticklabel_space_minor
            )

        collection_value_max = None
        collection_value_min = None
        for signal in self.signals:
            if isinstance(signal, ContinuousSignal1D):
                value_data = signal.data.iloc[:, 1]
                value_min = float(min(value_data))
                value_max = float(max(value_data))
                collection_value_min = (
                    value_min
                    if collection_value_min is None
                    else min(value_min, collection_value_min)
                )
                collection_value_max = (
                    value_max
                    if collection_value_max is None
                    else max(value_max, collection_value_max)
                )
                # By default every signal keeps its own value scale; mode 0
                # borrows the collection scale only while drawing (see
                # plot_with_collection_annotations_at).
                signal.value_annotation.limit = (value_min, value_max)
                signal.value_annotation.set_nice_ticks()
        if collection_value_min is not None:
            self.value_annotation.limit = (collection_value_min, collection_value_max)
            if isinstance(self.value_annotation, ContDescAnno):
                self.value_annotation.set_nice_ticks()
        if (
            self.plot_args.align_value_limits is True
            and collection_value_min is not None
        ):
            self.align_values(
                self.signal_names, collection_value_min, collection_value_max
            )
            self._copy_collection_value_ticks_to_signals()


@dataclass
class ContinuousSignal1DCollection(Signal1DCollection):
    """
    ContinuousSignal1DCollection is a collection of only ContinuousSignal1D
    """

    signal_type = ContinuousSignal1D
    signals: list[ContinuousSignal1D] = field(default_factory=list)

    @property
    def value_annotation(self) -> ContDescAnno:
        value_description: ContDescAnno = self.description_annotations[1]
        return value_description

    @value_annotation.setter
    def value_annotation(self, new_value_description: ContDescAnno):
        self.description_annotations[1] = new_value_description

    @classmethod
    def merge(
        cls,
        signal_collections: list["ContinuousSignal1DCollection"],
        name="Merged ContinuousSignal1DCollection",
    ):
        signals = []
        for signal_collection in signal_collections:
            for signal in signal_collection.signals:
                signals.append(signal)
        return cls(signals, name=name)

    def average_similar_signals(
        self, func_to_define_similarity=lambda x: x.split()[0]
    ) -> "ContinuousSignal1DCollection":
        """
        Average the signals with similar names in the collection

        Details
        -------
        - Similar names are defined as the names sharing the name.split()[0] part.
        """
        name_dict = {}
        for signal in self.signals:
            base_name = func_to_define_similarity(signal.name)
            if base_name not in name_dict:
                name_dict[base_name] = []
            name_dict[base_name].append(signal)
        new_signals = []
        new_signal_names = []
        for base_name, signal_list in name_dict.items():
            if len(signal_list) == 1:
                new_signals.append(signal_list[0])
            else:
                new_signals.append(type(self.signals[0]).average(signal_list))
            new_signal_names.append(base_name)

        result = type(self).from_similar_signals(
            new_signals, name=self.name, signal_names=new_signal_names
        )
        return result

    def set_default_annotations(self):
        axis_limit = None
        for signal in self.signals:
            axis_data = signal.data.iloc[:, 0]
            axis_min = min(axis_data)
            axis_max = max(axis_data)
            axis_limit = (
                (axis_min, axis_max)
                if axis_limit is None
                else (min(axis_limit[0], axis_min), max(axis_limit[1], axis_max))
            )
        if axis_limit[1] == axis_limit[0]:
            raise ValueError("All signals have the same axis data.")
        self.align_axes(*axis_limit)
        # 1/2/5 "nice" ticks for the shared x axis; modes 1 and 2 draw the
        # per-signal annotations, so the floor / spacings are copied down
        # (limits are aligned by align_axes above).
        self.axis_annotation.set_nice_ticks()
        for signal in self.signals:
            signal.axis_annotation.ticklabel_floor = (
                self.axis_annotation.ticklabel_floor
            )
            signal.axis_annotation.ticklabel_space_major = (
                self.axis_annotation.ticklabel_space_major
            )
            signal.axis_annotation.ticklabel_space_minor = (
                self.axis_annotation.ticklabel_space_minor
            )

        value_limit = None
        for signal in self.signals:
            value_data = signal.data.iloc[:, 1]
            value_min = float(min(value_data))
            value_max = float(max(value_data))
            value_limit = (
                (value_min, value_max)
                if value_limit is None
                else (min(value_limit[0], value_min), max(value_limit[1], value_max))
            )
            # Each signal keeps its own value scale by default; mode 0
            # borrows the collection scale only while drawing.
            signal.value_annotation.limit = (value_min, value_max)
            signal.value_annotation.set_nice_ticks()
        self.value_annotation.limit = value_limit
        self.value_annotation.set_nice_ticks()
        if self.plot_args.align_value_limits is True:
            self.align_values(self.signal_names, *value_limit)
            self._copy_collection_value_ticks_to_signals()
