"""
``dvrazer.concrete.voltammetry`` --- 伏安法数据与电化学分析
====================================================================

电化学伏安法相关的具体信号类型与分析工具:

- :class:`Voltammegram` : 循环伏安图
  - 继承 :class:`SegmentedContinuousSignal1D`
  - 电位 (Potential, V) 作为轴, 电流 (Current, A) 作为值
  - 数据按扫描段 (Segment) 组织
  - 支持按扫描方向识别峰极性 (默认极谱/美式约定: 负电流为氧化峰、正电流为还原峰)
  - 内置 Savitzky-Golay 平滑、单/双侧线性基线扣除、一/二阶导数肩峰识别、对照扣除与氧化还原对分析
  - 绘制时默认在当前激活段的起点绘制实心圆点、终点绘制空心圆环

- :class:`VoltammegramPlotArgs` : 伏安法通用绘图参数 (默认 ``invert_y=True`` 负电流在上方)
- :class:`VoltammegramCollection` : 伏安图集合 (支持批量峰分析与氧化还原对汇总)
- :class:`CVPeakResult` / :class:`CVRedoxCoupleResult` : 单峰与氧化还原对定量结果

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

from collections.abc import Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Literal

import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
import numpy as np
import pandas as pd
from scipy.signal import savgol_filter

from dvrazer.abstract.signal_1d import ContinuousSignal1D
from ..abstract.display import Signal1DPlotArgs
from ..abstract.signal_1d import SegmentedContinuousSignal1D
from ..abstract.signal_1d_collection import (
    Signal1DCollection,
    ContinuousSignal1DCollection,
)
from ..abstract import DescAnno, ContDescAnno

CVConvention = Literal["polarographic", "iupac"]
CVPeakKind = Literal["anodic", "cathodic"]
CVPeakMethod = Literal["extremum", "d1", "d2"]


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


def _normalize_convention(convention: str) -> CVConvention:
    if convention not in ("polarographic", "iupac"):
        raise ValueError(
            f"convention must be 'polarographic' or 'iupac', got {convention!r}"
        )
    return convention


def _normalize_peak_kind(kind: str) -> CVPeakKind:
    if kind not in ("anodic", "cathodic"):
        raise ValueError(f"kind must be 'anodic' or 'cathodic', got {kind!r}")
    return kind


def _normalize_peak_method(method: str) -> CVPeakMethod:
    if method not in ("extremum", "d1", "d2"):
        raise ValueError(
            f"method must be 'extremum', 'd1', or 'd2', got {method!r}"
        )
    return method


def _normalize_windows(
    windows: tuple[float, float] | Sequence[tuple[float, float]] | None,
) -> tuple[tuple[float, float], ...]:
    if windows is None:
        return ()
    if (
        isinstance(windows, Sequence)
        and len(windows) == 2
        and isinstance(windows[0], (int, float, np.number))
        and isinstance(windows[1], (int, float, np.number))
    ):
        lo, hi = float(windows[0]), float(windows[1])
        return ((min(lo, hi), max(lo, hi)),)
    normalized: list[tuple[float, float]] = []
    for item in windows:
        if not isinstance(item, Sequence) or len(item) != 2:
            raise ValueError(
                f"Each baseline window must be a (low, high) pair, got {item!r}"
            )
        lo, hi = float(item[0]), float(item[1])
        normalized.append((min(lo, hi), max(lo, hi)))
    if not normalized:
        raise ValueError("baseline windows must not be empty when specified")
    return tuple(normalized)


def _smooth_array(
    potentials: np.ndarray,
    currents: np.ndarray,
    window_v: float | None,
    polyorder: int = 3,
) -> np.ndarray:
    if window_v is None or window_v <= 0 or len(currents) < 3:
        return currents.copy()
    diffs = np.abs(np.diff(potentials))
    nonzero_diffs = diffs[diffs > 0]
    if len(nonzero_diffs) == 0:
        return currents.copy()
    step_v = float(np.median(nonzero_diffs))
    win = int(round(float(window_v) / step_v))
    if win % 2 == 0:
        win += 1
    max_odd = len(currents) if len(currents) % 2 == 1 else len(currents) - 1
    win = min(win, max_odd)
    poly = min(int(polyorder), win - 1)
    if win < 3 or poly < 1 or win <= poly:
        return currents.copy()
    return np.asarray(
        savgol_filter(currents, window_length=win, polyorder=poly, mode="interp"),
        dtype=float,
    )


def _peak_polarity(kind: CVPeakKind, convention: CVConvention) -> int:
    """Return +1 if the peak points positive (maxima), -1 if negative (minima)."""
    if convention == "polarographic":
        return -1 if kind == "anodic" else 1
    return 1 if kind == "anodic" else -1


@dataclass(slots=True)
class CVPeakResult:
    """单个 CV 氧化或还原峰的定量分析结果。"""

    kind: CVPeakKind
    segment: int
    method: CVPeakMethod
    convention: CVConvention
    potential_v: float
    raw_current_a: float
    net_current_a: float
    baseline_current_a: float | None = None
    baseline_slope: float | None = None
    baseline_intercept: float | None = None
    smooth_window_v: float | None = None
    baseline_windows: tuple[tuple[float, float], ...] = ()
    potential_range: tuple[float, float] | None = None
    signal_name: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "signal": self.signal_name,
            "kind": self.kind,
            "segment": self.segment,
            "method": self.method,
            "convention": self.convention,
            "potential_v": self.potential_v,
            "raw_current_a": self.raw_current_a,
            "net_current_a": self.net_current_a,
            "baseline_current_a": self.baseline_current_a,
            "baseline_slope": self.baseline_slope,
            "baseline_intercept": self.baseline_intercept,
            "smooth_window_v": self.smooth_window_v,
            "baseline_windows": self.baseline_windows,
            "potential_range": self.potential_range,
        }


@dataclass(slots=True)
class CVRedoxCoupleResult:
    """一组配对氧化/还原峰的电化学定量参数结果。"""

    anodic: CVPeakResult
    cathodic: CVPeakResult
    delta_ep_v: float
    formal_potential_v: float
    net_current_ratio: float
    raw_current_ratio: float
    signal_name: str | None = None

    @property
    def delta_ep_mv(self) -> float:
        return self.delta_ep_v * 1000.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "signal": self.signal_name,
            "anodic_segment": self.anodic.segment,
            "cathodic_segment": self.cathodic.segment,
            "anodic_method": self.anodic.method,
            "cathodic_method": self.cathodic.method,
            "convention": self.anodic.convention,
            "e_pa_v": self.anodic.potential_v,
            "i_pa_raw_a": self.anodic.raw_current_a,
            "i_pa_net_a": self.anodic.net_current_a,
            "e_pc_v": self.cathodic.potential_v,
            "i_pc_raw_a": self.cathodic.raw_current_a,
            "i_pc_net_a": self.cathodic.net_current_a,
            "delta_ep_v": self.delta_ep_v,
            "delta_ep_mv": self.delta_ep_mv,
            "e_formal_v": self.formal_potential_v,
            "i_pa_i_pc_ratio": self.net_current_ratio,
            "i_pa_i_pc_raw_ratio": self.raw_current_ratio,
        }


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

    def _ordered_segments(self, active_only: bool = False) -> list[int]:
        all_segs = list(dict.fromkeys(int(s) for s in self.data["Segment"].tolist()))
        if not active_only or self.active_segments == "all":
            return all_segs
        if isinstance(self.active_segments, int):
            return [int(self.active_segments)] if int(self.active_segments) in all_segs else []
        if isinstance(self.active_segments, Sequence):
            wanted = {int(s) for s in self.active_segments}
            return [s for s in all_segs if s in wanted]
        return all_segs

    @property
    def segments(self) -> list[int]:
        """数据中包含的所有扫描段 (Segment) 编号。"""
        return self._ordered_segments(active_only=False)

    def segment_data(self, segment: int) -> pd.DataFrame:
        """返回指定扫描段 (Segment) 的数据副本。"""
        subset = self.data[self.data["Segment"] == segment]
        if subset.empty:
            available = sorted(int(s) for s in self.data["Segment"].unique())
            raise KeyError(
                f"Segment {segment} not found in {self.name!r}; available segments: {available}."
            )
        return subset.copy()

    def segment_direction(
        self, segment: int
    ) -> Literal["anodic", "cathodic", "flat"]:
        """判断指定扫描段的电位扫描方向（正扫 ``'anodic'`` / 负扫 ``'cathodic'``）。"""
        seg_df = self.segment_data(segment)
        e = seg_df.iloc[:, 0].to_numpy(dtype=float)
        if len(e) < 2:
            return "flat"
        delta = float(e[-1] - e[0])
        if delta > 0:
            return "anodic"
        if delta < 0:
            return "cathodic"
        return "flat"

    def segments_by_direction(
        self,
        direction: CVPeakKind,
        active_only: bool = True,
    ) -> list[int]:
        """按扫描方向筛选扫描段编号。"""
        _normalize_peak_kind(direction)
        return [
            seg
            for seg in self._ordered_segments(active_only=active_only)
            if self.segment_direction(seg) == direction
        ]

    def _default_segment_for_kind(self, kind: CVPeakKind) -> int:
        candidates = self.segments_by_direction(kind, active_only=True)
        if not candidates:
            candidates = self.segments_by_direction(kind, active_only=False)
        if not candidates:
            available = [
                (seg, self.segment_direction(seg))
                for seg in self._ordered_segments(active_only=False)
            ]
            raise ValueError(
                f"No {kind} segment found in {self.name!r}; segments: {available}."
            )
        # Prefer the full-span cyclic segment over shorter initial/final segments.
        def _span(seg: int) -> float:
            e = self.segment_data(seg).iloc[:, 0].to_numpy(dtype=float)
            return float(np.ptp(e)) if len(e) > 0 else 0.0

        return max(candidates, key=_span)

    def smooth_segment(
        self,
        segment: int,
        window_v: float = 0.021,
        polyorder: int = 3,
    ) -> pd.DataFrame:
        """对指定扫描段执行 Savitzky-Golay 电位窗口平滑并返回新 DataFrame。"""
        seg_df = self.segment_data(segment)
        e = seg_df.iloc[:, 0].to_numpy(dtype=float)
        i_raw = seg_df.iloc[:, 1].to_numpy(dtype=float)
        seg_df.iloc[:, 1] = _smooth_array(e, i_raw, window_v=window_v, polyorder=polyorder)
        return seg_df

    def fit_segment_baseline(
        self,
        segment: int,
        windows: tuple[float, float] | Sequence[tuple[float, float]],
        *,
        smooth_window_v: float | None = None,
        polyorder: int = 3,
    ) -> tuple[float, float]:
        """在给定电位窗口（支持单侧平台或双侧前后窗口）上拟合线性背景 ``I_bg = slope * E + intercept``。"""
        norm_windows = _normalize_windows(windows)
        seg_df = self.segment_data(segment)
        e = seg_df.iloc[:, 0].to_numpy(dtype=float)
        i_vals = _smooth_array(
            e,
            seg_df.iloc[:, 1].to_numpy(dtype=float),
            window_v=smooth_window_v,
            polyorder=polyorder,
        )
        mask = np.zeros(len(e), dtype=bool)
        for lo, hi in norm_windows:
            mask |= (e >= lo) & (e <= hi)
        if int(np.count_nonzero(mask)) < 2 or float(np.ptp(e[mask])) == 0.0:
            raise ValueError(
                f"Baseline windows {norm_windows} in segment {segment} of {self.name!r} "
                "must contain at least 2 distinct potential points."
            )
        slope, intercept = np.polyfit(e[mask], i_vals[mask], 1)
        return float(slope), float(intercept)

    def find_cv_peak(
        self,
        segment: int | None = None,
        kind: CVPeakKind = "anodic",
        *,
        potential_range: tuple[float, float] | None = None,
        baseline_windows: tuple[float, float] | Sequence[tuple[float, float]] | None = None,
        smooth_window_v: float | None = None,
        polyorder: int = 3,
        method: CVPeakMethod = "extremum",
        convention: CVConvention = "polarographic",
    ) -> CVPeakResult:
        """在指定（或自动匹配的）扫描段上识别 CV 氧化或还原峰。

        Parameters
        ----------
        segment : int | None
            扫描段编号；为 ``None`` 时按 ``kind`` 匹配对应方向的完整扫描段。
        kind : {"anodic", "cathodic"}
            ``"anodic"`` 氧化峰（正扫段），``"cathodic"`` 还原峰（负扫段）。
        potential_range : tuple[float, float] | None
            限定寻峰的电位窗口 ``(E_low, E_high)``。若未指定且提供了 2 个及以上
            ``baseline_windows``，默认限定在这些基线窗口的外包区间内，避免端点背景干扰。
        baseline_windows : tuple[float, float] | Sequence[tuple[float, float]] | None
            线性基线拟合窗口，支持单区间（如峰后平台）或双侧多区间（波前 + 波后）。
        smooth_window_v : float | None
            Savitzky-Golay 平滑窗口宽度（单位 V，如 ``0.021`` 表示 21 mV）。
            当 ``method`` 为 ``"d1"`` 或 ``"d2"`` 且未显式指定时默认使用 ``0.021`` V。
        polyorder : int, default 3
            Savitzky-Golay 多项式阶数。
        method : {"extremum", "d1", "d2"}, default "extremum"
            - ``"extremum"``: 按电流极性取局部极值（净电流 ``argmax`` 或 ``argmin``）；
            - ``"d1"``: 一阶导绝对值极大处（拐点 / 近似 ``E_{1/2}``）；
            - ``"d2"``: 二阶导肩峰转折点（正向还原波取 ``min d²I/dE²``，负向氧化波取 ``max d²I/dE²``）。
        convention : {"polarographic", "iupac"}, default "polarographic"
            ``"polarographic"``（美式/极谱约定，默认）：氧化电流为负、还原电流为正；
            ``"iupac"``：氧化电流为正、还原电流为负。
        """
        kind = _normalize_peak_kind(kind)
        method = _normalize_peak_method(method)
        convention = _normalize_convention(convention)

        if segment is None:
            segment = self._default_segment_for_kind(kind)
        else:
            segment = int(segment)

        seg_df = self.segment_data(segment)
        e_raw = seg_df.iloc[:, 0].to_numpy(dtype=float)
        i_raw = seg_df.iloc[:, 1].to_numpy(dtype=float)
        if len(e_raw) == 0:
            raise ValueError(f"Segment {segment} in {self.name!r} is empty")

        effective_smooth = (
            0.021 if (smooth_window_v is None and method in ("d1", "d2")) else smooth_window_v
        )
        i_eval = _smooth_array(
            e_raw,
            i_raw,
            window_v=effective_smooth,
            polyorder=polyorder,
        )

        norm_windows = _normalize_windows(baseline_windows)
        slope: float | None = None
        intercept: float | None = None
        if norm_windows:
            slope, intercept = self.fit_segment_baseline(
                segment,
                norm_windows,
                smooth_window_v=effective_smooth,
                polyorder=polyorder,
            )
            i_bg = slope * e_raw + intercept
            i_net = i_eval - i_bg
        else:
            i_bg = None
            i_net = i_eval

        if potential_range is not None:
            p_lo, p_hi = min(float(potential_range[0]), float(potential_range[1])), max(
                float(potential_range[0]), float(potential_range[1])
            )
        elif len(norm_windows) >= 2:
            p_lo = min(lo for lo, _ in norm_windows)
            p_hi = max(hi for _, hi in norm_windows)
        else:
            p_lo = float(np.min(e_raw))
            p_hi = float(np.max(e_raw))

        mask = (e_raw >= p_lo) & (e_raw <= p_hi)
        indices = np.flatnonzero(mask)
        if len(indices) == 0:
            raise ValueError(
                f"No points in potential range ({p_lo}, {p_hi}) for segment {segment} of {self.name!r}"
            )

        polarity = _peak_polarity(kind, convention)

        if method == "extremum":
            sub = i_net[indices]
            local_pos = int(np.argmin(sub) if polarity < 0 else np.argmax(sub))
            best_idx = int(indices[local_pos])
            pot_v = float(e_raw[best_idx])
            raw_a = float(i_raw[best_idx])
            net_a = float(i_net[best_idx])
            bg_a = float(i_bg[best_idx]) if i_bg is not None else None
        else:
            # Sort ascending in E and collapse duplicate potentials so np.gradient is well-defined.
            order = np.argsort(e_raw)
            e_sorted = e_raw[order]
            i_target_sorted = i_net[order]
            unique_e, inverse = np.unique(e_sorted, return_inverse=True)
            if len(unique_e) < 3:
                raise ValueError(
                    f"Need at least 3 distinct potential points for derivative analysis in segment {segment}"
                )
            counts = np.bincount(inverse)
            unique_i = np.bincount(inverse, weights=i_target_sorted) / counts

            d1 = np.gradient(unique_i, unique_e)
            d2 = np.gradient(d1, unique_e)
            u_mask = (unique_e >= p_lo) & (unique_e <= p_hi)
            u_indices = np.flatnonzero(u_mask)
            if len(u_indices) == 0:
                raise ValueError(
                    f"No points in potential range ({p_lo}, {p_hi}) for segment {segment}"
                )
            if method == "d1":
                u_pos = int(np.argmax(np.abs(d1[u_indices])))
            else:
                # Shoulder bend point: concave-down (min d2) for positive wave, concave-up (max d2) for negative wave.
                u_pos = int(
                    np.argmin(d2[u_indices])
                    if polarity > 0
                    else np.argmax(d2[u_indices])
                )
            pot_v = float(unique_e[u_indices[u_pos]])
            best_idx = int(indices[int(np.argmin(np.abs(e_raw[indices] - pot_v)))])
            raw_a = float(i_raw[best_idx])
            net_a = float(i_net[best_idx])
            bg_a = float(i_bg[best_idx]) if i_bg is not None else None

        return CVPeakResult(
            kind=kind,
            segment=segment,
            method=method,
            convention=convention,
            potential_v=pot_v,
            raw_current_a=raw_a,
            net_current_a=net_a,
            baseline_current_a=bg_a,
            baseline_slope=slope,
            baseline_intercept=intercept,
            smooth_window_v=effective_smooth,
            baseline_windows=norm_windows,
            potential_range=(p_lo, p_hi),
            signal_name=self.name,
        )

    def find_anodic_peak(
        self,
        segment: int | None = None,
        *,
        potential_range: tuple[float, float] | None = None,
        baseline_windows: tuple[float, float] | Sequence[tuple[float, float]] | None = None,
        smooth_window_v: float | None = None,
        polyorder: int = 3,
        method: CVPeakMethod = "extremum",
        convention: CVConvention = "polarographic",
    ) -> CVPeakResult:
        """识别正扫氧化峰（``kind='anodic'`` 的快捷封装）。"""
        return self.find_cv_peak(
            segment=segment,
            kind="anodic",
            potential_range=potential_range,
            baseline_windows=baseline_windows,
            smooth_window_v=smooth_window_v,
            polyorder=polyorder,
            method=method,
            convention=convention,
        )

    def find_cathodic_peak(
        self,
        segment: int | None = None,
        *,
        potential_range: tuple[float, float] | None = None,
        baseline_windows: tuple[float, float] | Sequence[tuple[float, float]] | None = None,
        smooth_window_v: float | None = None,
        polyorder: int = 3,
        method: CVPeakMethod = "extremum",
        convention: CVConvention = "polarographic",
    ) -> CVPeakResult:
        """识别负扫还原峰（``kind='cathodic'`` 的快捷封装）。"""
        return self.find_cv_peak(
            segment=segment,
            kind="cathodic",
            potential_range=potential_range,
            baseline_windows=baseline_windows,
            smooth_window_v=smooth_window_v,
            polyorder=polyorder,
            method=method,
            convention=convention,
        )

    def analyze_redox_couple(
        self,
        *,
        anodic_segment: int | None = None,
        cathodic_segment: int | None = None,
        anodic_range: tuple[float, float] | None = None,
        cathodic_range: tuple[float, float] | None = None,
        anodic_baseline: tuple[float, float] | Sequence[tuple[float, float]] | None = None,
        cathodic_baseline: tuple[float, float] | Sequence[tuple[float, float]] | None = None,
        smooth_window_v: float | None = None,
        polyorder: int = 3,
        anodic_method: CVPeakMethod = "extremum",
        cathodic_method: CVPeakMethod = "extremum",
        convention: CVConvention = "polarographic",
    ) -> CVRedoxCoupleResult:
        """联合定量氧化峰与还原峰，计算 ``ΔEp``、表观式电位 ``E°'`` 及峰电流比 ``|Ipa/Ipc|``。"""
        anodic = self.find_anodic_peak(
            segment=anodic_segment,
            potential_range=anodic_range,
            baseline_windows=anodic_baseline,
            smooth_window_v=smooth_window_v,
            polyorder=polyorder,
            method=anodic_method,
            convention=convention,
        )
        cathodic = self.find_cathodic_peak(
            segment=cathodic_segment,
            potential_range=cathodic_range,
            baseline_windows=cathodic_baseline,
            smooth_window_v=smooth_window_v,
            polyorder=polyorder,
            method=cathodic_method,
            convention=convention,
        )
        delta_ep = anodic.potential_v - cathodic.potential_v
        formal_e = 0.5 * (anodic.potential_v + cathodic.potential_v)
        net_ratio = (
            abs(anodic.net_current_a / cathodic.net_current_a)
            if cathodic.net_current_a != 0.0
            else float("nan")
        )
        raw_ratio = (
            abs(anodic.raw_current_a / cathodic.raw_current_a)
            if cathodic.raw_current_a != 0.0
            else float("nan")
        )
        return CVRedoxCoupleResult(
            anodic=anodic,
            cathodic=cathodic,
            delta_ep_v=delta_ep,
            formal_potential_v=formal_e,
            net_current_ratio=net_ratio,
            raw_current_ratio=raw_ratio,
            signal_name=self.name,
        )

    def subtract_control(
        self,
        control: "Voltammegram",
        segments: int | Sequence[int] | Literal["all"] = "all",
        name: str | None = None,
    ) -> "Voltammegram":
        """按扫描段 (Segment) 在重叠电位区间内扣除对照/空白伏安图，返回新 ``Voltammegram``。"""
        if not isinstance(control, Voltammegram):
            raise TypeError(
                f"control must be a Voltammegram, got {type(control).__name__}"
            )
        self_segs = self._ordered_segments(active_only=False)
        ctrl_segs = set(control._ordered_segments(active_only=False))
        if segments == "all":
            target_segs = [seg for seg in self_segs if seg in ctrl_segs]
        elif isinstance(segments, int):
            target_segs = [int(segments)]
        else:
            target_segs = [int(s) for s in segments]

        if not target_segs:
            raise ValueError(
                f"No overlapping segments between {self.name!r} and {control.name!r}"
            )

        pieces: list[pd.DataFrame] = []
        for seg in target_segs:
            if seg not in ctrl_segs:
                raise KeyError(
                    f"Segment {seg} not found in control {control.name!r}"
                )
            df_self = self.segment_data(seg)
            df_ctrl = control.segment_data(seg)
            e_self = df_self.iloc[:, 0].to_numpy(dtype=float)
            i_self = df_self.iloc[:, 1].to_numpy(dtype=float)
            e_ctrl = df_ctrl.iloc[:, 0].to_numpy(dtype=float)
            i_ctrl = df_ctrl.iloc[:, 1].to_numpy(dtype=float)

            overlap_lo = max(float(np.min(e_self)), float(np.min(e_ctrl)))
            overlap_hi = min(float(np.max(e_self)), float(np.max(e_ctrl)))
            if overlap_lo >= overlap_hi:
                continue

            order = np.argsort(e_ctrl)
            unique_e_ctrl, inverse = np.unique(e_ctrl[order], return_inverse=True)
            unique_i_ctrl = np.bincount(inverse, weights=i_ctrl[order]) / np.bincount(inverse)

            mask = (e_self >= overlap_lo) & (e_self <= overlap_hi)
            if not np.any(mask):
                continue
            sub_df = df_self.loc[mask].copy()
            i_ctrl_interp = np.interp(e_self[mask], unique_e_ctrl, unique_i_ctrl)
            sub_df.iloc[:, 1] = i_self[mask] - i_ctrl_interp
            pieces.append(sub_df)

        if not pieces:
            raise ValueError(
                f"No overlapping potential range in segments {target_segs} between "
                f"{self.name!r} and {control.name!r}"
            )
        diff_df = pd.concat(pieces, ignore_index=True)
        out_name = name if name is not None else f"{self.name} - {control.name}"
        return type(self)(data=diff_df, name=out_name)

    def get_peak_between(
        self,
        axis_left: float,
        axis_right: float,
        *,
        kind: Literal["max", "min", "anodic", "cathodic"] = "max",
        segment: int | None = None,
        baseline_windows: tuple[float, float] | Sequence[tuple[float, float]] | None = None,
        smooth_window_v: float | None = None,
        convention: CVConvention = "polarographic",
    ) -> tuple[float, float]:
        """在指定电位区间内取峰 ``(Potential, Current)``；指定 ``kind='anodic'|'cathodic'`` 时按扫描段与约定寻峰。"""
        if kind in ("anodic", "cathodic"):
            res = self.find_cv_peak(
                segment=segment,
                kind=kind,
                potential_range=(axis_left, axis_right),
                baseline_windows=baseline_windows,
                smooth_window_v=smooth_window_v,
                convention=convention,
            )
            return (res.potential_v, res.net_current_a)
        if kind in ("max", "min"):
            seg_df = (
                self.segment_data(segment)
                if segment is not None
                else self.get_data_for_active_segments()
            )
            lo, hi = min(float(axis_left), float(axis_right)), max(
                float(axis_left), float(axis_right)
            )
            e = seg_df.iloc[:, 0].to_numpy(dtype=float)
            i_vals = seg_df.iloc[:, 1].to_numpy(dtype=float)
            mask = (e >= lo) & (e <= hi)
            if not np.any(mask):
                raise ValueError("No data in the given range")
            idx = int(
                np.argmax(i_vals[mask])
                if kind == "max"
                else np.argmin(i_vals[mask])
            )
            return (float(e[mask][idx]), float(i_vals[mask][idx]))
        raise ValueError(
            f"kind must be 'max', 'min', 'anodic', or 'cathodic', got {kind!r}"
        )

    def plot_peak_result(
        self,
        ax: plt.Axes,
        peak: CVPeakResult,
        *,
        color: str | None = None,
        show_baseline: bool = True,
        show_drop: bool = True,
        label: str | None = None,
        marker: str = "D",
        markersize: float = 6.0,
    ) -> list[Any]:
        """在已归一化的伏安图 ``Axes`` 上叠加绘制峰位置、线性基线及净峰高垂线。"""
        axis_limit = self.get_axis_limit()
        axis_margin = self.get_axis_margin()
        value_limit = self.get_value_limit()
        value_margin = self.get_value_margin()

        artists: list[Any] = []
        x_p = float(self.rescale(np.array([peak.potential_v]), axis_limit, axis_margin)[0])
        y_p_raw = float(
            self.rescale(np.array([peak.raw_current_a]), value_limit, value_margin)[0]
        )

        if (
            show_baseline
            and peak.baseline_slope is not None
            and peak.baseline_intercept is not None
        ):
            e_pts = [peak.potential_v]
            for lo, hi in peak.baseline_windows:
                e_pts.extend([lo, hi])
            e_line = np.array([min(e_pts), max(e_pts)], dtype=float)
            i_line = peak.baseline_slope * e_line + peak.baseline_intercept
            x_line = self.rescale(e_line, axis_limit, axis_margin)
            y_line = self.rescale(i_line, value_limit, value_margin)
            (base_line,) = ax.plot(
                x_line,
                y_line,
                linestyle="--",
                linewidth=1.1,
                color=color or "0.35",
                alpha=0.85,
                label="_nolegend_",
            )
            artists.append(base_line)

        if show_drop and peak.baseline_current_a is not None:
            y_p_bg = float(
                self.rescale(
                    np.array([peak.baseline_current_a]), value_limit, value_margin
                )[0]
            )
            (drop_line,) = ax.plot(
                [x_p, x_p],
                [y_p_bg, y_p_raw],
                linestyle=":",
                linewidth=1.4,
                color=color or "0.2",
                label="_nolegend_",
            )
            artists.append(drop_line)

        (pt_artist,) = ax.plot(
            [x_p],
            [y_p_raw],
            linestyle="none",
            marker=marker,
            markersize=markersize,
            color=color,
            label=label if label is not None else "_nolegend_",
            zorder=5.0,
        )
        artists.append(pt_artist)
        return artists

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

    def find_cv_peaks(
        self,
        *,
        segment: int | None = None,
        kind: CVPeakKind = "anodic",
        potential_range: tuple[float, float] | None = None,
        baseline_windows: tuple[float, float] | Sequence[tuple[float, float]] | None = None,
        smooth_window_v: float | None = None,
        polyorder: int = 3,
        method: CVPeakMethod = "extremum",
        convention: CVConvention = "polarographic",
        visible_only: bool = True,
    ) -> pd.DataFrame:
        """批量对集合中的伏安图执行单峰分析并返回汇总 ``DataFrame``。"""
        names = (
            list(self.visible_signal_names)
            if visible_only
            else [sig.name for sig in self.signals]
        )
        rows = [
            self[name]
            .find_cv_peak(
                segment=segment,
                kind=kind,
                potential_range=potential_range,
                baseline_windows=baseline_windows,
                smooth_window_v=smooth_window_v,
                polyorder=polyorder,
                method=method,
                convention=convention,
            )
            .to_dict()
            for name in names
        ]
        if not rows:
            return pd.DataFrame()
        return pd.DataFrame(rows).set_index("signal")

    def analyze_redox_couples(
        self,
        *,
        anodic_segment: int | None = None,
        cathodic_segment: int | None = None,
        anodic_range: tuple[float, float] | None = None,
        cathodic_range: tuple[float, float] | None = None,
        anodic_baseline: tuple[float, float] | Sequence[tuple[float, float]] | None = None,
        cathodic_baseline: tuple[float, float] | Sequence[tuple[float, float]] | None = None,
        smooth_window_v: float | None = None,
        polyorder: int = 3,
        anodic_method: CVPeakMethod = "extremum",
        cathodic_method: CVPeakMethod = "extremum",
        convention: CVConvention = "polarographic",
        visible_only: bool = True,
    ) -> pd.DataFrame:
        """批量对集合中的伏安图执行氧化还原对配对分析并返回汇总 ``DataFrame``。"""
        names = (
            list(self.visible_signal_names)
            if visible_only
            else [sig.name for sig in self.signals]
        )
        rows = [
            self[name]
            .analyze_redox_couple(
                anodic_segment=anodic_segment,
                cathodic_segment=cathodic_segment,
                anodic_range=anodic_range,
                cathodic_range=cathodic_range,
                anodic_baseline=anodic_baseline,
                cathodic_baseline=cathodic_baseline,
                smooth_window_v=smooth_window_v,
                polyorder=polyorder,
                anodic_method=anodic_method,
                cathodic_method=cathodic_method,
                convention=convention,
            )
            .to_dict()
            for name in names
        ]
        if not rows:
            return pd.DataFrame()
        return pd.DataFrame(rows).set_index("signal")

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
