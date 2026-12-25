"""
``instruments.MolecularDevices.softmax_pro`` --- Molecular Devices SoftMax Pro 数据解析
========================================================================================

解析 SoftMax Pro 软件导出的 .txt / .xls 文件 (UTF-16 LE 编码) 以及
原生二进制 ``.sda`` 文件 (``ProtocolAndData``)。

文件格式:
  - **.txt / .xls**: 以 ``##BLOCKS=N`` 开头, 包含 N 个 Block;
    每个 Block 以 ``~End`` 结束, 对应一个孔板 (Plate) 或 reduction 组 (Group)
  - **.sda**: ``Binary File`` 递归标记记录容器, 包含 Document / Experiment 层级,
    每个 section 对应一个比色皿组 (:class:`SoftMaxPro_CuvetteSet`),
    reduction 组 (:class:`SoftMaxPro_Group`) 或备注 (Note); 所有 block 均使用
    规范名称 ``"{experiment}/{section_name}"``

支持的读板模式:
  - **Endpoint** : 终点法 → :class:`SoftMaxPro_Plate_Endpoint` (返回 :class:`MultiWellPlate`)
  - **Kinetic** : 动力学法 → :class:`SoftMaxPro_Plate_Kinetic` (返回 :class:`ContinuousSignal1DCollection`)
  - **Spectrum** : 光谱扫描 → :class:`SoftMaxPro_Plate_Spectrum` (返回 :class:`ContinuousSignal1DCollection`)

支持的区块类型:
  - **Plate** 区块 (以 ``Plate:`` 开头): 每次读板的原始数据
  - **Group** 区块 (以 ``Group:`` 开头): 模板中定义的 reduction 组,
    例如 BCA 定量中的标准曲线组 (``Standards``) 和各样品组 → :class:`SoftMaxPro_Group`
  - **CuvetteSet** section (仅 ``.sda``): 单个或多个比色皿的光谱,
    支持 Raw / Ref / Raw-Ref 与 OD / Transmission 视图切换 → :class:`SoftMaxPro_CuvetteSet`

统一读取接口:
  - :meth:`SoftMaxPro_Project.from_file` / :func:`read_file`: 按文件后缀
    (``.sda`` / ``.txt`` / ``.xls``) 自动分派
  - :meth:`SoftMaxPro_Project.from_sda` / :func:`read_sda`
  - :meth:`SoftMaxPro_Project.from_txt` / :func:`read_txt`
  - :meth:`SoftMaxPro_Project.from_xls` / :meth:`SoftMaxPro_Project.read_xls`

数据后处理:
  - :class:`SoftMaxPro_Protocol`: 根据孔位定义拟合标准曲线并反算未知孔浓度
    (标准品组带 ``fit`` key, value 为 ``"linear"`` 时使用线性回归)

使用示例::

    from dvrazer.instruments import SoftMaxPro_Project

    project = SoftMaxPro_Project.read_txt("data.txt")
    # 通过板名称访问
    plate = project["Plate 1"]
    # 通过组名称访问 (例如 BCA 标准曲线组)
    standards = project.group("Standards")
    standards.data  # 标准曲线数据表 (Conc, Value, MeanValue, ...)
    # 后处理: 标准曲线 + 未知孔浓度
    protocol = SoftMaxPro_Protocol([standards_definition, sample_definition])
    protocol.apply(plate)
    protocol.results          # DataFrame: Well, Group, Value, Concentration
    protocol.standard_curve   # matplotlib Figure

使用 ``.sda`` 文件::

    from dvrazer.instruments import SoftMaxPro_Project

    project = SoftMaxPro_Project.from_file("20261224.sda")
    project.experiments                       # 实验名称列表
    cuvette_set = project["enzyme-20m/1"]     # SoftMaxPro_CuvetteSet
    cuvette_set.raw["A1"]                     # Raw 视图 (无需重新读取文件)
    cuvette_set.ref["A1"]                     # Ref 视图
    sub = project.experiment("enzyme-pre")
    group = sub["enzyme-pre/Peak"]            # SoftMaxPro_Group

支持读板方式:
  - Absorbance (吸光度)
  - Fluorescence (荧光)
  - Luminescence (发光)

使用示例::

    from dvrazer.instruments import SoftMaxPro_Project

    project = SoftMaxPro_Project.read_txt("data.txt")
    # 通过板名称访问
    plate = project["Plate 1"]
    # 动力学数据: 访问每个孔的曲线
    curve = plate["A1"]
    curve.plot_at(ax)
"""

from __future__ import annotations

from pathlib import Path

from .plates import (
    well_num_to_row_num,
    well_num_to_col_num,
    time_to_seconds,
    SoftMaxPro_Plate,
    SoftMaxPro_Plate_Kinetic,
    SoftMaxPro_Plate_Spectrum,
    SoftMaxPro_Plate_Endpoint,
)
from .cuvette import SoftMaxPro_CuvetteData, SoftMaxPro_CuvetteSet
from .group import SoftMaxPro_Group
from .protocol import SoftMaxPro_Protocol
from .project import SoftMaxPro_Project


def read_sda(
    path: str | Path,
    *,
    section: str = "Raw-Ref",
    mode: str = "OD",
) -> SoftMaxPro_Project:
    """读取 SoftMax Pro ``.sda`` 原生二进制文件并返回 :class:`SoftMaxPro_Project`。"""
    return SoftMaxPro_Project.from_sda(path, section=section, mode=mode)


def read_txt(path: str | Path) -> SoftMaxPro_Project:
    """读取 SoftMax Pro ``.txt`` 导出文件并返回 :class:`SoftMaxPro_Project`。"""
    return SoftMaxPro_Project.from_txt(path)


def read_file(path: str | Path, **kwargs) -> SoftMaxPro_Project:
    """按文件后缀 (``.sda`` / ``.txt`` / ``.xls``) 自动分派读取 SoftMax Pro 文件。"""
    return SoftMaxPro_Project.from_file(path, **kwargs)


__all__ = [
    "SoftMaxPro_Project",
    "SoftMaxPro_Plate",
    "SoftMaxPro_Plate_Endpoint",
    "SoftMaxPro_Plate_Kinetic",
    "SoftMaxPro_Plate_Spectrum",
    "SoftMaxPro_Group",
    "SoftMaxPro_Protocol",
    "SoftMaxPro_CuvetteData",
    "SoftMaxPro_CuvetteSet",
    "well_num_to_row_num",
    "well_num_to_col_num",
    "time_to_seconds",
    "read_file",
    "read_txt",
    "read_sda",
]
