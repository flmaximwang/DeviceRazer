"""
``dvrazer.instruments.CH_Instruments`` --- CH Instruments 电化学工作站数据解析
==============================================================================

- :mod:`chi660e` : CHI660E 循环伏安法 (CV) 与电化学阻抗谱 (EIS)
- :mod:`chi650f` : CHI650F 循环伏安法 (CV) 与电化学阻抗谱 (EIS), 支持直接解析 ``.bin`` 与 ``.txt``

公开类型可直接从本包导入::

    from dvrazer.instruments.CH_Instruments import chi660eCV, chi660eEIS
    from dvrazer.instruments.CH_Instruments import chi650f, CHI650FCV, CHI650FEIS
    from dvrazer.instruments import CHI650FCV, CHI650FEIS   # 顶层也重新导出
"""

from . import chi650f
from .chi650f import (
    CHI650FCV,
    CHI650FCVPlotArgs,
    CHI650FEIS,
    CHI650FImpedanceSpectrum,
    CHI650FVoltammegram,
    chi650fCV,
    chi650fEIS,
)
from .chi660e import chi660eCV, chi660eEIS

__all__ = [
    "chi650f",
    "chi660eCV",
    "chi660eEIS",
    "CHI650FEIS",
    "CHI650FCV",
    "CHI650FImpedanceSpectrum",
    "CHI650FVoltammegram",
    "CHI650FCVPlotArgs",
    "chi650fEIS",
    "chi650fCV",
]
