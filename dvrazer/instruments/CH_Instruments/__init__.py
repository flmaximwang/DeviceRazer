"""
``dvrazer.instruments.CH_Instruments`` --- CH Instruments 电化学工作站数据解析
==============================================================================

- :mod:`chi660e` : CHI660E 循环伏安法 (CV) 与电化学阻抗谱 (EIS)
- :mod:`ch650f` : CHI650F 循环伏安法 (CV) 与电化学阻抗谱 (EIS), 支持直接解析 ``.bin`` 与 ``.txt``

公开类型可直接从本包导入::

    from dvrazer.instruments.CH_Instruments import chi660eCV, chi660eEIS
    from dvrazer.instruments.CH_Instruments import ch650f, CH650FCV, CH650FEIS
    from dvrazer.instruments import CH650FCV, CH650FEIS   # 顶层也重新导出
"""

from . import ch650f
from .ch650f import (
    CH650FCV,
    CH650FCVPlotArgs,
    CH650FEIS,
    CH650FImpedanceSpectrum,
    CH650FVoltammegram,
    ch650fCV,
    ch650fEIS,
)
from .chi660e import chi660eCV, chi660eEIS

__all__ = [
    "ch650f",
    "chi660eCV",
    "chi660eEIS",
    "CH650FEIS",
    "CH650FCV",
    "CH650FImpedanceSpectrum",
    "CH650FVoltammegram",
    "CH650FCVPlotArgs",
    "ch650fEIS",
    "ch650fCV",
]
