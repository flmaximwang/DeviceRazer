"""
``instruments.CH_Instruments.chi650f`` --- CH Instruments CHI650F 电化学工作站解析包
==================================================================================

支持直接读取 CHI650F 原始二进制 ``.bin`` 文件与导出的 ``.txt`` 文件, 自动保留
时间戳、仪器型号、测量参数与原始数据:

- :class:`CHI650FImpedanceSpectrum` / :class:`CHI650FEIS` (别名 ``chi650fEIS``) : EIS (``IMP``) 解析与集合绘图
- :class:`CHI650FVoltammegram` / :class:`CHI650FCV` (别名 ``chi650fCV``) : 循环伏安法 (``CV``) 解析、电位重构与分段绘图
- :func:`read_file` / :func:`read_bin` / :func:`read_txt` : 自动识别技术类型并返回对应信号对象
"""

from __future__ import annotations

from pathlib import Path

from ._bin import parse_chi_bin
from ._txt import parse_chi_txt
from .cv import CHI650FCV, CHI650FCVPlotArgs, CHI650FVoltammegram
from .eis import CHI650FEIS, CHI650FImpedanceSpectrum


def read_bin(
    path: str | Path, name: str | None = None
) -> CHI650FImpedanceSpectrum | CHI650FVoltammegram:
    """读取单个 CHI650F ``.bin`` 文件并按技术类型返回对应信号对象。"""
    file_path = Path(path)
    if file_path.suffix.lower() != ".bin":
        raise ValueError(f"Expected a .bin file, got: {file_path}")
    parsed = parse_chi_bin(file_path)
    sig_name = name if name is not None else file_path.stem
    if parsed.technique == "EIS":
        return CHI650FImpedanceSpectrum(
            data=parsed.data, name=sig_name, metadata=parsed.metadata
        )
    return CHI650FVoltammegram(
        data=parsed.data, name=sig_name, metadata=parsed.metadata
    )


def read_txt(
    path: str | Path, name: str | None = None, encoding: str | None = None
) -> CHI650FImpedanceSpectrum | CHI650FVoltammegram:
    """读取单个 CHI650F ``.txt`` 导出文件并按技术类型返回对应信号对象。"""
    file_path = Path(path)
    if file_path.suffix.lower() != ".txt":
        raise ValueError(f"Expected a .txt file, got: {file_path}")
    parsed = parse_chi_txt(file_path, encoding=encoding)
    sig_name = name if name is not None else file_path.stem
    if parsed.technique == "EIS":
        return CHI650FImpedanceSpectrum(
            data=parsed.data, name=sig_name, metadata=parsed.metadata
        )
    return CHI650FVoltammegram(
        data=parsed.data, name=sig_name, metadata=parsed.metadata
    )


def read_file(
    path: str | Path, name: str | None = None, encoding: str | None = None
) -> CHI650FImpedanceSpectrum | CHI650FVoltammegram:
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


chi650fEIS = CHI650FEIS
chi650fCV = CHI650FCV

__all__ = [
    "CHI650FEIS",
    "CHI650FCV",
    "CHI650FImpedanceSpectrum",
    "CHI650FVoltammegram",
    "CHI650FCVPlotArgs",
    "chi650fEIS",
    "chi650fCV",
    "read_file",
    "read_bin",
    "read_txt",
]
