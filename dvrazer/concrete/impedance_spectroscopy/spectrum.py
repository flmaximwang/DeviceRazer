"""
``dvrazer.concrete.impedance_spectroscopy.spectrum`` --- 阻抗谱信号与集合
=========================================================================

电化学阻抗谱 (EIS) 信号与集合类:

- :class:`ImpedancePlotArgs` : 阻抗谱基础绘图参数
- :class:`ImpedanceSpectrum` : 单条阻抗谱信号, 提供基础 Nyquist/Bode 绘制,
  以及到 ``pyimpspec`` (电路拟合、Kramers-Kronig 检验、DRT、Z-HIT) 的无缝接入
- :class:`ImpedanceSpectrumCollection` : 阻抗谱集合, 支持批量 Nyquist/Bode 绘制、
  内嵌等效电路图以及批量 ``pyimpspec`` 分析
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pyimpspec
from pyimpspec import (
    Circuit,
    DRTResult,
    DataSet,
    FitResult,
    KramersKronigResult,
    ZHITResult,
)
from pyimpspec.analysis.kramers_kronig import (
    evaluate_log_F_ext,
    suggest_num_RC,
    suggest_representation,
)
import pyimpspec.plot.mpl as _imp_mpl

from ...abstract import DescAnno, Signal, SignalCollection
from ...abstract.display import SignalPlotArgs
from .circuit import EquivalentCircuit, parse_circuit
from .draw import inset_circuit


@dataclass(slots=True)
class ImpedancePlotArgs(SignalPlotArgs):
    """阻抗谱基础绘图参数。"""

    fmt: str = ".-"
    figsize: tuple[float, float] | None = None
    cmap: str | list[str] | None = "default"
    nyquist_scale: float = 1.0
    nyquist_equal_aspect: bool = True
    grid: bool = True


class ImpedanceSpectrum(Signal):
    """电化学阻抗谱 (EIS) 信号, 约定三列为
    ``Frequency (Hz)``、``Z' (ohm)``、``Z" (ohm)``。
    """

    def __init__(self, data: pd.DataFrame, name: str = "Default Impedance Spectrum"):
        """
        An impedance spectrum signal should looks like\n
        Frequency (Hz),Z' (ohm),Z'' (ohm)\n
        0,0.2,0.2\n
        1,0.22,0.3\n
        ...\n
        10,0.4,0.4\n
        """
        required = ["Frequency (Hz)", "Z' (ohm)", 'Z" (ohm)']
        if not all(col in data.columns for col in required):
            raise ValueError(
                "The column names of the data should be 'Frequency (Hz)', 'Z' (ohm)', 'Z\" (ohm))', while the current column names are "
                + str(data.columns)
            )
        self.data = data
        self.name = name
        self.description_annotations = [
            DescAnno("Frequency", "Hz"),
            DescAnno("Z'", "\\Omega"),
            DescAnno("Z''", "\\Omega"),
        ]
        self.fmt = ".-"

    @property
    def frequencies(self) -> np.ndarray:
        return self.data["Frequency (Hz)"].to_numpy(dtype=float)

    @property
    def z_real(self) -> np.ndarray:
        return self.data["Z' (ohm)"].to_numpy(dtype=float)

    @property
    def z_imag(self) -> np.ndarray:
        return self.data['Z" (ohm)'].to_numpy(dtype=float)

    @property
    def impedance(self) -> np.ndarray:
        return self.z_real + 1j * self.z_imag

    @property
    def magnitude(self) -> np.ndarray:
        return np.hypot(self.z_real, self.z_imag)

    @property
    def phase_deg(self) -> np.ndarray:
        return np.degrees(np.arctan2(self.z_imag, self.z_real))

    def to_dataframe(self, include_derived: bool = False) -> pd.DataFrame:
        df = self.data.copy()
        if include_derived:
            df["Z (ohm)"] = self.magnitude
            df["Phase (deg)"] = self.phase_deg
        return df

    # ------------------------------------------------------------------
    # pyimpspec bridge & advanced EIS analysis
    # ------------------------------------------------------------------
    def to_pyimpspec(self, label: str | None = None) -> DataSet:
        """转换为 :class:`pyimpspec.DataSet` 以接入高级阻抗分析功能。"""
        return DataSet(
            frequencies=self.frequencies,
            impedances=self.impedance.astype(np.complex128),
            label=label if label is not None else self.name,
        )

    @classmethod
    def from_pyimpspec(
        cls,
        dataset: DataSet,
        name: str | None = None,
    ) -> ImpedanceSpectrum:
        """从 :class:`pyimpspec.DataSet` 构造 :class:`ImpedanceSpectrum`。"""
        freqs = np.asarray(dataset.get_frequencies(), dtype=float)
        z = np.asarray(dataset.get_impedances(), dtype=np.complex128)
        df = pd.DataFrame(
            {
                "Frequency (Hz)": freqs,
                "Z' (ohm)": z.real,
                'Z" (ohm)': z.imag,
            }
        )
        return cls(data=df, name=name or dataset.get_label() or "Impedance Spectrum")

    def fit_circuit(
        self,
        circuit: str | Circuit | EquivalentCircuit,
        *,
        method: str | list[str] = "auto",
        weight: str | list[str] = "auto",
        max_nfev: int = -1,
        num_procs: int = -1,
        **kwargs: Any,
    ) -> FitResult:
        """使用 ``pyimpspec.fit_circuit`` 拟合等效电路。"""
        parsed = parse_circuit(circuit)
        return pyimpspec.fit_circuit(
            parsed,
            self.to_pyimpspec(),
            method=method,
            weight=weight,
            max_nfev=max_nfev,
            num_procs=num_procs,
            **kwargs,
        )

    def kramers_kronig(
        self,
        *,
        test: str = "real",
        num_RC: int = 0,
        **kwargs: Any,
    ) -> KramersKronigResult:
        """使用 ``pyimpspec.perform_kramers_kronig_test`` 执行线性 K-K 有效性检验。"""
        return pyimpspec.perform_kramers_kronig_test(
            self.to_pyimpspec(),
            test=test,
            num_RC=num_RC,
            **kwargs,
        )

    def calculate_drt(
        self,
        *,
        method: str = "tr-nnls",
        **kwargs: Any,
    ) -> DRTResult:
        """使用 ``pyimpspec.calculate_drt`` 计算弛豫时间分布 (DRT)。"""
        return pyimpspec.calculate_drt(
            self.to_pyimpspec(),
            method=method,
            **kwargs,
        )

    def zhit(self, **kwargs: Any) -> ZHITResult:
        """使用 ``pyimpspec.perform_zhit`` 执行 Z-HIT 变换验证。"""
        return pyimpspec.perform_zhit(self.to_pyimpspec(), **kwargs)

    # ------------------------------------------------------------------
    # Basic matplotlib plotting (DeviceRazer style)
    # ------------------------------------------------------------------
    def plot_nyquist(
        self,
        ax: plt.Axes | None = None,
        color: Any = "C0",
        scale: float = 1,
        *,
        label: str | None = None,
        fmt: str | None = None,
        equal_aspect: bool = True,
        grid: bool = True,
        **kwargs: Any,
    ) -> plt.Axes:
        """绘制基础风格 Nyquist 图 (``Z'`` vs ``-Z''``)。"""
        if ax is None:
            _, ax = plt.subplots(1, 1)

        ax.plot(
            self.z_real,
            -self.z_imag,
            fmt or self.fmt,
            color=color,
            label=label if label is not None else self.name,
            **kwargs,
        )
        if equal_aspect:
            ax.set_aspect("equal")

        unit = self.description_annotations[1].unit
        unit_tex = r"\Omega" if unit == "\\Omega" else unit
        ax.set_xlabel(rf"$Z'(\omega)\ [{unit_tex}]$", fontsize=12)
        ax.set_ylabel(rf"$-Z''(\omega)\ [{unit_tex}]$", fontsize=12)
        ax.locator_params(axis="x", nbins=5, tight=True)
        ax.locator_params(axis="y", nbins=5, tight=True)
        if grid:
            ax.grid(visible=True, which="major", axis="both", alpha=0.45)

        if scale and scale != 1:
            exp = int(round(-np.log10(scale)))
            if exp != 0:
                ax.ticklabel_format(style="sci", axis="both", scilimits=(exp, exp))

        return ax

    def plot_bode(
        self,
        axes: Sequence[plt.Axes] | None = None,
        color: Any = "C0",
        *,
        label: str | None = None,
        fmt: str | None = None,
        grid: bool = True,
        **kwargs: Any,
    ) -> list[plt.Axes]:
        """绘制基础风格 Bode 图 (幅值 ``|Z|`` 与相位角 ``Phase``)。"""
        if axes is None:
            _, axes_arr = plt.subplots(1, 2)
            axes_list = list(axes_arr)
        else:
            axes_list = list(axes)
            if len(axes_list) != 2:
                raise ValueError(
                    f"axes must contain exactly 2 Axes for Bode plot, got {len(axes_list)}"
                )

        freqs = self.frequencies
        mag = self.magnitude
        phase = self.phase_deg
        line_fmt = fmt or self.fmt
        lbl = label if label is not None else self.name

        if np.all(mag > 0) and np.all(freqs > 0):
            axes_list[0].loglog(freqs, mag, line_fmt, color=color, label=lbl, **kwargs)
        else:
            axes_list[0].semilogx(freqs, mag, line_fmt, color=color, label=lbl, **kwargs)
        axes_list[1].semilogx(freqs, phase, line_fmt, color=color, label=lbl, **kwargs)

        unit = self.description_annotations[1].unit
        unit_tex = r"\Omega" if unit == "\\Omega" else unit
        axes_list[0].set_xlabel(r"$f\ [\mathrm{Hz}]$", fontsize=11)
        axes_list[0].set_ylabel(rf"$|Z|\ [{unit_tex}]$", fontsize=11)
        axes_list[1].set_xlabel(r"$f\ [\mathrm{Hz}]$", fontsize=11)
        axes_list[1].set_ylabel(r"$\phi\ [^\circ]$", fontsize=11)

        if grid:
            axes_list[0].grid(visible=True, which="both", axis="both", alpha=0.35)
            axes_list[1].grid(visible=True, which="both", axis="both", alpha=0.35)

        return axes_list

    # ------------------------------------------------------------------
    # pyimpspec advanced plotting wrappers
    # ------------------------------------------------------------------
    def plot_fit(
        self,
        fit_or_circuit: FitResult | str | Circuit | EquivalentCircuit,
        *,
        circuit_inset: bool = False,
        circuit_loc: str = "upper right",
        circuit_kwargs: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> tuple[plt.Figure, list[plt.Axes]]:
        """使用 ``pyimpspec.plot.mpl.plot_fit`` 绘制拟合对比图。

        可传入已计算的 :class:`FitResult` 或等效电路表达式 (自动先拟合)。
        """
        fit = (
            fit_or_circuit
            if isinstance(fit_or_circuit, FitResult)
            else self.fit_circuit(fit_or_circuit)
        )
        fig, axes = _imp_mpl.plot_fit(fit, self.to_pyimpspec(), **kwargs)
        if circuit_inset and axes:
            inset_circuit(
                axes[0],
                fit,
                loc=circuit_loc,
                **(circuit_kwargs or {}),
            )
        return fig, axes

    def plot_drt(
        self,
        drt: DRTResult | None = None,
        *,
        method: str = "tr-nnls",
        **kwargs: Any,
    ) -> tuple[plt.Figure, list[plt.Axes]]:
        """使用 ``pyimpspec.plot.mpl.plot_drt`` 绘制 DRT 分布图。"""
        ds = self.to_pyimpspec()
        drt_res = drt if drt is not None else pyimpspec.calculate_drt(ds, method=method)
        return _imp_mpl.plot_drt(drt_res, ds, **kwargs)

    def plot_kramers_kronig(
        self,
        *,
        admittance: bool = False,
        **kwargs: Any,
    ) -> tuple[plt.Figure, list[plt.Axes]]:
        """使用 ``pyimpspec.plot.mpl.plot_kramers_kronig_tests`` 绘制 K-K 检验诊断图。"""
        ds = self.to_pyimpspec()
        evals = evaluate_log_F_ext(ds, admittance=admittance)
        tests = evals[0][1]
        suggestion = suggest_num_RC(tests)
        return _imp_mpl.plot_kramers_kronig_tests(tests, suggestion, ds, **kwargs)


class ImpedanceSpectrumCollection(SignalCollection):
    """电化学阻抗谱 (EIS) 集合, 支持批量基础绘图与 ``pyimpspec`` 分析。"""

    def __init__(
        self,
        signals: list[ImpedanceSpectrum] = (),
        name: str = "Default_ImpedanceSpectrum_collection",
        plot_args: ImpedancePlotArgs | None = None,
    ) -> None:
        super().__init__(list(signals), name)
        self.plot_args: ImpedancePlotArgs = (
            plot_args if plot_args is not None else ImpedancePlotArgs()
        )
        self.colormap: str | list[str] | None = self.plot_args.cmap
        self.colormap_min: float = self.plot_args.cmap_limit[0]
        self.colormap_max: float = self.plot_args.cmap_limit[1]
        self.fmt: str = self.plot_args.fmt
        self.figsize: tuple[float, float] | None = self.plot_args.figsize

    def _color_for_index(self, index: int) -> Any:
        if isinstance(self.colormap, str):
            if self.colormap == "default":
                return f"C{index}"
            n = max(1, len(self))
            pos = index / n * (self.colormap_max - self.colormap_min) + self.colormap_min
            return plt.get_cmap(self.colormap)(pos)
        if isinstance(self.colormap, list):
            return self.colormap[index]
        return f"C{index}"

    def to_pyimpspec(self) -> dict[str, DataSet]:
        """将集合中所有阻抗谱转换为 ``{name: pyimpspec.DataSet}``。"""
        return {sig_name: self[sig_name].to_pyimpspec() for sig_name in self.signal_names}

    def fit_circuit(
        self,
        circuit: str | Circuit | EquivalentCircuit,
        **kwargs: Any,
    ) -> dict[str, FitResult]:
        """对集合中每条阻抗谱批量拟合同一等效电路。"""
        return {
            sig_name: self[sig_name].fit_circuit(circuit, **kwargs)
            for sig_name in self.signal_names
        }

    def kramers_kronig(self, **kwargs: Any) -> dict[str, KramersKronigResult]:
        """对集合中每条阻抗谱批量执行 Kramers-Kronig 检验。"""
        return {
            sig_name: self[sig_name].kramers_kronig(**kwargs)
            for sig_name in self.signal_names
        }

    def calculate_drt(self, **kwargs: Any) -> dict[str, DRTResult]:
        """对集合中每条阻抗谱批量计算 DRT。"""
        return {
            sig_name: self[sig_name].calculate_drt(**kwargs)
            for sig_name in self.signal_names
        }

    def zhit(self, **kwargs: Any) -> dict[str, ZHITResult]:
        """对集合中每条阻抗谱批量执行 Z-HIT 验证。"""
        return {
            sig_name: self[sig_name].zhit(**kwargs)
            for sig_name in self.signal_names
        }

    def plot_nyquist(
        self,
        real_limit: tuple[float, float] | None = None,
        imag_limit: tuple[float, float] | None = None,
        scale: float = 1,
        *,
        circuit: str | Circuit | EquivalentCircuit | FitResult | None = None,
        circuit_loc: str = "upper right",
        circuit_kwargs: dict[str, Any] | None = None,
    ) -> tuple[plt.Figure, plt.Axes]:
        """批量绘制基础风格 Nyquist 图, 可选叠加内嵌等效电路图。"""
        if not self.figsize:
            fig, ax = plt.subplots(1, 1)
        else:
            fig, ax = plt.subplots(1, 1, figsize=self.figsize)

        for i, sig_name in enumerate(self.signal_names):
            sig: ImpedanceSpectrum = self[sig_name]
            sig.plot_nyquist(
                ax,
                color=self._color_for_index(i),
                scale=scale,
                fmt=self.fmt,
                equal_aspect=self.plot_args.nyquist_equal_aspect,
                grid=self.plot_args.grid,
            )

        if real_limit:
            ax.set_xlim(real_limit)
        if imag_limit:
            ax.set_ylim(imag_limit)
        if len(self.signal_names) > 0:
            if circuit is not None and circuit_loc == "upper left":
                ax.legend(loc="lower right")
            elif circuit is not None and circuit_loc == "upper right":
                ax.legend(loc="upper left")
            else:
                ax.legend()
        ax.set_title(self.name)

        if circuit is not None:
            inset_circuit(
                ax,
                circuit,
                loc=circuit_loc,
                **(circuit_kwargs or {}),
            )

        return fig, ax

    def plot_bode(
        self,
        freq_limit: tuple[float, float] | None = None,
        mag_limit: tuple[float, float] | None = None,
        phase_limit: tuple[float, float] | None = None,
        direction: str = "horizontal",
    ) -> tuple[plt.Figure, np.ndarray]:
        """批量绘制基础风格 Bode 图。"""
        if direction == "horizontal":
            if not self.figsize:
                fig, axes = plt.subplots(1, 2)
            else:
                fig, axes = plt.subplots(1, 2, figsize=self.figsize)
        elif direction == "vertical":
            if not self.figsize:
                fig, axes = plt.subplots(2, 1)
            else:
                fig, axes = plt.subplots(2, 1, figsize=self.figsize)
        else:
            raise ValueError(
                f"direction must be 'horizontal' or 'vertical', got {direction!r}"
            )

        for i, sig_name in enumerate(self.signal_names):
            sig: ImpedanceSpectrum = self[sig_name]
            sig.plot_bode(
                axes,
                color=self._color_for_index(i),
                fmt=self.fmt,
                grid=self.plot_args.grid,
            )

        if freq_limit:
            axes[0].set_xlim(freq_limit)
            axes[1].set_xlim(freq_limit)
        if mag_limit:
            axes[0].set_ylim(mag_limit)
        if phase_limit:
            axes[1].set_ylim(phase_limit)
        if len(self.signal_names) > 0:
            axes[0].legend()
            axes[1].legend()
        if direction == "horizontal":
            fig.suptitle(self.name)
        else:
            axes[0].set_title(self.name)
        fig.tight_layout()

        return fig, axes
