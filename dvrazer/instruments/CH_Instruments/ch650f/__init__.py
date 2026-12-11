"""
``instruments.CH_Instruments.ch650f`` --- CH Instruments CHI650F 电化学工作站解析包
==================================================================================

支持直接读取 CHI650F 原始二进制 ``.bin`` 文件与导出的 ``.txt`` 文件, 自动保留
时间戳、仪器型号、测量参数与原始数据:

- :class:`CH650FImpedanceSpectrum` / :class:`CH650FEIS` (别名 ``ch650fEIS``) : EIS (``IMP``) 解析与集合绘图
- :class:`CH650FVoltammegram` / :class:`CH650FCV` (别名 ``ch650fCV``) : 循环伏安法 (``CV``) 解析、电位重构与分段绘图
- :func:`read_file` / :func:`read_bin` / :func:`read_txt` : 自动识别技术类型并返回对应信号对象
"""

from __future__ import annotations

from pathlib import Path

from ._bin import parse_chi_bin
from ._txt import parse_chi_txt
from .cv import CH650FCV, CH650FCVPlotArgs, CH650FVoltammegram
from .eis import CH650FEIS, CH650FImpedanceSpectrum


def read_bin(
    path: str | Path, name: str | None = None
) -> CH650FImpedanceSpectrum | CH650FVoltammegram:
    """读取单个 CHI650F ``.bin`` 文件并按技术类型返回对应信号对象。"""
    file_path = Path(path)
    if file_path.suffix.lower() != ".bin":
        raise ValueError(f"Expected a .bin file, got: {file_path}")
    parsed = parse_chi_bin(file_path)
    sig_name = name if name is not None else file_path.stem
    if parsed.technique == "EIS":
        return CH650FImpedanceSpectrum(
            data=parsed.data, name=sig_name, metadata=parsed.metadata
        )
    return CH650FVoltammegram(
        data=parsed.data, name=sig_name, metadata=parsed.metadata
    )


def read_txt(
    path: str | Path, name: str | None = None, encoding: str | None = None
) -> CH650FImpedanceSpectrum | CH650FVoltammegram:
    """读取单个 CHI650F ``.txt`` 导出文件并按技术类型返回对应信号对象。"""
    file_path = Path(path)
    if file_path.suffix.lower() != ".txt":
        raise ValueError(f"Expected a .txt file, got: {file_path}")
    parsed = parse_chi_txt(file_path, encoding=encoding)
    sig_name = name if name is not None else file_path.stem
    if parsed.technique == "EIS":
        return CH650FImpedanceSpectrum(
            data=parsed.data, name=sig_name, metadata=parsed.metadata
        )
    return CH650FVoltammegram(
        data=parsed.data, name=sig_name, metadata=parsed.metadata
    )


def read_file(
    path: str | Path, name: str | None = None, encoding: str | None = None
) -> CH650FImpedanceSpectrum | CH650FVoltammegram:
    """按文件后缀自动分派读取 CHI650F ``.bin`` 或 ``.txt`` 文件。"""
    file_path = Path(path)
    suffix = file_path.suffix.lower()
    if suffix == ".bin":
        return read_bin(file_path, name=name)
    if suffix == ".txt":
        return read_txt(file_path, name=name, encoding=encoding)
    raise ValueError(
        f"Unsupported CHI650F file extension {suffix!r} for {file_path}; expected '.bin' or '.txt'."
    )


ch650fEIS = CH650FEIS
ch650fCV = CH650FCV

__all__ = [
    "CH650FEIS",
    "CH650FCV",
    "CH650FImpedanceSpectrum",
    "CH650FVoltammegram",
    "CH650FCVPlotArgs",
    "ch650fEIS",
    "ch650fCV",
    "read_file",
    "read_bin",
    "read_txt",
]
