"""
``dvrazer.concrete.impedance_spectroscopy`` --- 阻抗谱数据与等效电路
=====================================================================

电化学阻抗谱 (EIS) 包, 整合 ``pyimpspec`` 与 ``schemdraw``:

- :class:`ImpedanceSpectrum` / :class:`ImpedanceSpectrumCollection` :
  阻抗谱信号与集合, 提供基础 Nyquist/Bode 绘图及电路拟合、K-K 检验、DRT、Z-HIT 接口
- :class:`ImpedancePlotArgs` : 阻抗谱基础绘图参数
- :class:`EquivalentCircuit` / :func:`parse_circuit` / :func:`normalize_circuit_code` :
  等效电路解析与阻抗谱仿真 (兼容 Boukamp CDC 与 ``impedance.py`` 风格语法)
- :func:`draw_circuit` / :func:`plot_circuit` / :func:`inset_circuit` :
  等效电路图绘制与图内嵌入
"""

from .circuit import (
    EquivalentCircuit,
    normalize_circuit_code,
    parse_circuit,
)
from .draw import (
    draw_circuit,
    format_element_value,
    inset_circuit,
    plot_circuit,
)
from .spectrum import (
    ImpedancePlotArgs,
    ImpedanceSpectrum,
    ImpedanceSpectrumCollection,
)

__all__ = [
    "ImpedancePlotArgs",
    "ImpedanceSpectrum",
    "ImpedanceSpectrumCollection",
    "EquivalentCircuit",
    "normalize_circuit_code",
    "parse_circuit",
    "draw_circuit",
    "plot_circuit",
    "inset_circuit",
    "format_element_value",
]
