"""
``dvrazer.concrete.impedance_spectroscopy.draw`` --- 等效电路图绘制
====================================================================

基于 ``schemdraw`` 与 ``pyimpspec.Circuit`` 提供电化学等效电路图绘制能力:

- :func:`draw_circuit` : 返回 :class:`schemdraw.Drawing` 对象 (可绘入指定 Matplotlib ``Axes``)
- :func:`plot_circuit` : 返回 ``(fig, ax)``, 与 ``dvrazer`` 其余绘图接口保持一致
- :func:`inset_circuit` : 将等效电路作为内嵌子图叠加到 Nyquist / Bode 图角落

相比 ``pyimpspec`` 原生绘制, 本模块补充了 ``Warburg`` (``W`` / ``Wo`` / ``Ws``)、
``Gerischer`` (``G``)、``Havriliak-Negami`` (``HN``)、``ZARC`` 等电化学专用元件
的清晰方框符号, 并支持通过 ``show_values=True`` 或直接传入 ``FitResult`` 在电路图上
标注拟合参数数值。
"""

from __future__ import annotations

import math
from typing import Any, Literal

import matplotlib.pyplot as plt
from mpl_toolkits.axes_grid1.inset_locator import inset_axes
import pyimpspec
from pyimpspec import Circuit, FitResult
from pyimpspec.circuit.base import Connection, Element
from pyimpspec.circuit.capacitor import Capacitor
from pyimpspec.circuit.constant_phase_element import ConstantPhaseElement
from pyimpspec.circuit.de_levie import DeLevieFiniteLength
from pyimpspec.circuit.gerischer import Gerischer, GerischerAlternative
from pyimpspec.circuit.havriliak_negami import (
    HavriliakNegami,
    HavriliakNegamiAlternative,
)
from pyimpspec.circuit.inductor import Inductor, ModifiedInductor
from pyimpspec.circuit.parallel import Parallel
from pyimpspec.circuit.resistor import Resistor
from pyimpspec.circuit.series import Series
from pyimpspec.circuit.warburg import Warburg, WarburgOpen, WarburgShort
from pyimpspec.circuit.zarc import ZARC
import schemdraw
import schemdraw.elements as elm
from schemdraw import Drawing
from schemdraw.elements import Element2Term
from schemdraw.elements.twoterm import gap, resheight, reswidth
from schemdraw.segments import Segment, SegmentText

from .circuit import EquivalentCircuit, parse_circuit


class _ImpedanceBox(Element2Term):
    """Two-terminal impedance block displaying an element symbol inside a box."""

    def __init__(self, symbol: str = "Z", symbol_fontsize: float = 10.0, **kwargs):
        super().__init__(**kwargs)
        w = reswidth * 6
        h = resheight * 1.25
        self.segments.append(
            Segment([(0, 0), (0, h), (w, h), (w, -h), (0, -h), (0, 0), gap, (w, 0)])
        )
        self.segments.append(
            SegmentText(
                (w / 2, 0),
                symbol,
                align=("center", "center"),
                fontsize=symbol_fontsize,
            )
        )


_SI_PREFIXES: tuple[tuple[float, str], ...] = (
    (1e9, "G"),
    (1e6, "M"),
    (1e3, "k"),
    (1.0, ""),
    (1e-3, "m"),
    (1e-6, "μ"),
    (1e-9, "n"),
    (1e-12, "p"),
)


def _format_si(value: float, unit: str, sigfigs: int = 3) -> str:
    if not math.isfinite(value):
        return str(value)
    if value == 0.0:
        return f"0 {unit}".strip()
    abs_val = abs(value)
    for scale, prefix in _SI_PREFIXES:
        if abs_val >= scale * 0.9995:
            scaled = value / scale
            return f"{scaled:.{sigfigs}g} {prefix}{unit}".strip()
    return f"{value:.{sigfigs}g} {unit}".strip()


def format_element_value(elem: Element, sigfigs: int = 3) -> str:
    """Format an element's primary parameter value(s) into a concise string."""
    values = elem.get_values()
    if not values:
        return ""
    if isinstance(elem, Resistor):
        return _format_si(values["R"], "Ω", sigfigs=sigfigs)
    if isinstance(elem, Capacitor):
        return _format_si(values["C"], "F", sigfigs=sigfigs)
    if isinstance(elem, (Inductor, ModifiedInductor)):
        return _format_si(values["L"], "H", sigfigs=sigfigs)
    if isinstance(elem, ConstantPhaseElement):
        y_val = _format_si(values["Y"], "S·sⁿ", sigfigs=sigfigs)
        n_val = f"{values['n']:.{sigfigs}g}"
        return f"{y_val}\nn={n_val}"
    if isinstance(elem, (Warburg, WarburgOpen, WarburgShort)):
        return _format_si(values["Y"], "S·s⁰·⁵", sigfigs=sigfigs)
    first_key, first_val = next(iter(values.items()))
    return f"{first_key}={first_val:.{sigfigs}g}"


def _resolve_circuit_and_fit(
    circuit: str | Circuit | EquivalentCircuit | FitResult,
) -> tuple[Circuit, FitResult | None]:
    if isinstance(circuit, FitResult):
        return circuit.circuit, circuit
    return parse_circuit(circuit), None


def _make_schemdraw_element(
    elem: Element,
    *,
    element_style: Literal["ieee", "iec"],
    box_fontsize: float,
) -> elm.Element:
    if isinstance(elem, Resistor):
        return elm.ResistorIEC() if element_style == "iec" else elm.ResistorIEEE()
    if isinstance(elem, Capacitor):
        return elm.Capacitor()
    if isinstance(elem, ConstantPhaseElement):
        return elm.CPE()
    if isinstance(elem, (Inductor, ModifiedInductor)):
        return elm.Inductor2()
    if isinstance(elem, Warburg):
        return _ImpedanceBox("W", symbol_fontsize=box_fontsize)
    if isinstance(elem, WarburgOpen):
        return _ImpedanceBox(r"$W_{\rm o}$", symbol_fontsize=box_fontsize)
    if isinstance(elem, WarburgShort):
        return _ImpedanceBox(r"$W_{\rm s}$", symbol_fontsize=box_fontsize)
    if isinstance(elem, (Gerischer, GerischerAlternative)):
        return _ImpedanceBox("G", symbol_fontsize=box_fontsize)
    if isinstance(elem, (HavriliakNegami, HavriliakNegamiAlternative)):
        return _ImpedanceBox("HN", symbol_fontsize=box_fontsize)
    if isinstance(elem, DeLevieFiniteLength):
        return _ImpedanceBox(r"$L_{\rm s}$", symbol_fontsize=box_fontsize)
    if isinstance(elem, ZARC):
        return _ImpedanceBox("ZARC", symbol_fontsize=max(8.0, box_fontsize - 1.5))
    return _ImpedanceBox(elem.get_symbol(), symbol_fontsize=box_fontsize)


def draw_circuit(
    circuit: str | Circuit | EquivalentCircuit | FitResult,
    *,
    ax: plt.Axes | None = None,
    node_height: float = 1.5,
    left_terminal_label: str = "",
    right_terminal_label: str = "",
    hide_labels: bool = False,
    running: bool = False,
    custom_labels: dict[Element, str] | None = None,
    show_values: bool | None = None,
    value_sigfigs: int = 3,
    element_style: Literal["ieee", "iec"] = "ieee",
    unit_width: float = 2.0,
    lw: float = 1.6,
    fontsize: float = 11.0,
    color: str | None = None,
) -> Drawing:
    """绘制等效电路图并返回 :class:`schemdraw.Drawing`。

    Parameters
    ----------
    circuit : str | Circuit | EquivalentCircuit | FitResult
        支持 Boukamp CDC 字符串、``impedance.py`` 风格字符串、
        :class:`pyimpspec.Circuit`、:class:`EquivalentCircuit` 或
        :class:`pyimpspec.FitResult`。传入 ``FitResult`` 时默认开启 ``show_values``。
    ax : matplotlib.axes.Axes | None
        若提供, 直接绘制到该坐标轴上 (自动设置等比例和隐藏坐标轴)。
    element_style : {'ieee', 'iec'}
        电阻绘制风格: ``'ieee'`` 为锯齿电阻, ``'iec'`` 为方框电阻。
    show_values : bool | None
        是否在元件下方标注参数数值; ``None`` 时仅当输入为 ``FitResult`` 自动开启。
    """
    if element_style not in ("ieee", "iec"):
        raise ValueError(
            f"element_style must be 'ieee' or 'iec', got {element_style!r}"
        )
    if node_height <= 0.0:
        raise ValueError(f"node_height must be > 0, got {node_height}")

    parsed_circuit, fit_result = _resolve_circuit_and_fit(circuit)
    if show_values is None:
        show_values = fit_result is not None
    if show_values and node_height <= 1.6:
        node_height = 2.0

    identifiers = parsed_circuit.generate_element_identifiers(running=running)
    box_fontsize = max(8.5, fontsize - 1.0)
    value_fontsize = max(7.5, fontsize - 2.2)

    def _draw_element(elem: Element, drawing: Drawing) -> None:
        element = _make_schemdraw_element(
            elem,
            element_style=element_style,
            box_fontsize=box_fontsize,
        )
        if color is not None:
            element = element.color(color)
        if not hide_labels:
            if custom_labels is not None and elem in custom_labels:
                element.label(custom_labels[elem], loc="top")
            else:
                symbol = elem.get_symbol()
                label = elem.get_label() or str(identifiers[elem])
                element.label(f"${symbol}_" + r"{\rm " + f"{label}}}$", loc="top")
            if show_values:
                val_text = format_element_value(elem, sigfigs=value_sigfigs)
                if val_text:
                    element.label(val_text, loc="bottom", fontsize=value_fontsize)
        drawing.add(element.right())

    def _get_width(elem_con: Element | Connection) -> float:
        if isinstance(elem_con, Element):
            return unit_width
        if isinstance(elem_con, Series):
            return sum(
                _get_width(item) + (1.0 if isinstance(item, Parallel) else 0.0)
                for item in elem_con
            )
        if isinstance(elem_con, Parallel):
            return max(_get_width(item) for item in elem_con)
        raise TypeError(f"Unsupported circuit node type: {type(elem_con).__name__}")

    def _get_height(elem_con: Element | Connection) -> float:
        if isinstance(elem_con, Element):
            return node_height
        if isinstance(elem_con, Series):
            return max(_get_height(item) for item in elem_con)
        if isinstance(elem_con, Parallel):
            return sum(_get_height(item) for item in elem_con)
        raise TypeError(f"Unsupported circuit node type: {type(elem_con).__name__}")

    def _draw_parallel(parallel: Parallel, drawing: Drawing) -> None:
        items = list(iter(parallel))
        heights = [_get_height(item) for item in items]
        for idx in range(len(items) - 1):
            drawing.push()
            line = elm.Line(l=heights[idx]).down()
            if color is not None:
                line = line.color(color)
            drawing.add(line)

        total_width = _get_width(parallel)
        for idx, item in reversed(list(enumerate(items))):
            padding = total_width - _get_width(item)
            if isinstance(item, Element):
                _draw_element(item, drawing)
            elif isinstance(item, Series):
                _draw_series(item, drawing)
            elif isinstance(item, Parallel):
                _draw_parallel(item, drawing)
            else:
                raise TypeError(f"Unsupported circuit node type: {type(item).__name__}")
            if padding > 0:
                pad_line = elm.Line(l=padding).right()
                if color is not None:
                    pad_line = pad_line.color(color)
                drawing.add(pad_line)
            if idx > 0:
                up_line = elm.Line(l=heights[idx - 1]).up()
                if color is not None:
                    up_line = up_line.color(color)
                drawing.add(up_line)
                drawing.pop()

    def _draw_series(
        series: Series, drawing: Drawing, *, outermost: bool = False
    ) -> None:
        items = list(iter(series))
        for idx, item in enumerate(items):
            if isinstance(item, Element):
                _draw_element(item, drawing)
            elif isinstance(item, Series):
                _draw_series(item, drawing)
            elif isinstance(item, Parallel):
                if not outermost:
                    lead_in = elm.Line(l=0.5).right()
                    if color is not None:
                        lead_in = lead_in.color(color)
                    drawing.add(lead_in)
                _draw_parallel(item, drawing)
                if not outermost or (
                    idx < len(items) - 1 and isinstance(items[idx + 1], Parallel)
                ):
                    lead_out = elm.Line(l=0.5).right()
                    if color is not None:
                        lead_out = lead_out.color(color)
                    drawing.add(lead_out)
            else:
                raise TypeError(f"Unsupported circuit node type: {type(item).__name__}")

    drawing = Drawing(canvas=ax)
    drawing.config(unit=unit_width, lw=lw, fontsize=fontsize)
    if color is not None:
        drawing.config(color=color)

    left_dot = elm.Dot(open=True)
    if not hide_labels and left_terminal_label:
        left_dot.label(left_terminal_label)
    drawing.add(left_dot)
    drawing.add(elm.Line(l=0.8).right())

    connections = parsed_circuit.get_connections(recursive=False)
    if len(connections) != 1 or not isinstance(connections[0], Series):
        raise ValueError(f"Unexpected circuit topology in {parsed_circuit.to_string()!r}")
    _draw_series(connections[0], drawing, outermost=True)

    drawing.add(elm.Line(l=0.8).right())
    right_dot = elm.Dot(open=True)
    if not hide_labels and right_terminal_label:
        right_dot.label(right_terminal_label)
    drawing.add(right_dot)

    canvas = drawing.draw(show=False)
    target_ax = ax if ax is not None else getattr(canvas, "ax", None)
    if target_ax is not None:
        target_ax.set_aspect("equal")
        target_ax.axis("off")
        x0, x1 = target_ax.get_xlim()
        y0, y1 = target_ax.get_ylim()
        x_pad = max(0.3, 0.05 * (x1 - x0))
        y_pad_bot = max(0.35, 0.14 * (y1 - y0)) if show_values else max(0.2, 0.08 * (y1 - y0))
        y_pad_top = max(0.25, 0.12 * (y1 - y0))
        target_ax.set_xlim(x0 - x_pad, x1 + x_pad)
        target_ax.set_ylim(y0 - y_pad_bot, y1 + y_pad_top)
    return drawing


def plot_circuit(
    circuit: str | Circuit | EquivalentCircuit | FitResult,
    *,
    ax: plt.Axes | None = None,
    figsize: tuple[float, float] | None = None,
    title: str | None = None,
    **kwargs: Any,
) -> tuple[plt.Figure, plt.Axes]:
    """绘制等效电路图并返回 ``(fig, ax)``。"""
    if ax is not None:
        fig = ax.get_figure()
        draw_circuit(circuit, ax=ax, **kwargs)
        target_ax = ax
    elif figsize is not None:
        fig, target_ax = plt.subplots(figsize=figsize)
        draw_circuit(circuit, ax=target_ax, **kwargs)
    else:
        drawing = draw_circuit(circuit, **kwargs)
        fig = drawing.fig.fig
        target_ax = drawing.fig.ax

    if title is not None:
        target_ax.set_title(title, pad=12)
    return fig, target_ax


def inset_circuit(
    ax: plt.Axes,
    circuit: str | Circuit | EquivalentCircuit | FitResult,
    *,
    loc: str = "upper right",
    width: str | float = "38%",
    height: str | float = "28%",
    borderpad: float = 0.6,
    frameon: bool = True,
    facecolor: str = "white",
    edgecolor: str = "0.75",
    alpha: float = 0.92,
    fontsize: float = 8.5,
    lw: float = 1.2,
    unit_width: float = 1.75,
    node_height: float = 1.5,
    show_values: bool | None = False,
    **draw_kwargs: Any,
) -> plt.Axes:
    """将等效电路作为内嵌子图绘制在现有 ``Axes`` (如 Nyquist 图) 角落。"""
    sub_ax = inset_axes(
        ax,
        width=width,
        height=height,
        loc=loc,
        borderpad=borderpad,
    )
    draw_circuit(
        circuit,
        ax=sub_ax,
        fontsize=fontsize,
        lw=lw,
        unit_width=unit_width,
        node_height=node_height,
        show_values=show_values,
        **draw_kwargs,
    )
    if frameon:
        sub_ax.set_axis_on()
        sub_ax.set_xticks([])
        sub_ax.set_yticks([])
        sub_ax.patch.set_facecolor(facecolor)
        sub_ax.patch.set_alpha(alpha)
        for spine in sub_ax.spines.values():
            spine.set_edgecolor(edgecolor)
            spine.set_linewidth(0.8)
    return sub_ax
