"""
CH Instruments CHI650F 循环伏安法 (CV) 对象与集合类
====================================================
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from ....abstract.signal import ContDescAnno
from ....abstract.signal_1d_collection import (
    ContinuousSignal1DCollection,
    Signal1DPlotArgs,
)
from ....concrete.voltammetry import Voltammegram, VoltammegramCollection
from ._bin import ParsedCHI650FData, parse_chi_bin
from ._txt import parse_chi_txt
from .eis import _deduplicate_names, _normalize_path_inputs


def _parse_cv_path(
    path: Path, encoding: str | None = None, forced_format: str | None = None
) -> ParsedCHI650FData:
    suffix = path.suffix.lower()
    if forced_format == "bin" or (forced_format is None and suffix == ".bin"):
        if suffix != ".bin" and forced_format == "bin":
            raise ValueError(f"Expected a .bin file, got: {path}")
        parsed = parse_chi_bin(path)
    elif forced_format == "txt" or (forced_format is None and suffix == ".txt"):
        if suffix != ".txt" and forced_format == "txt":
            raise ValueError(f"Expected a .txt file, got: {path}")
        parsed = parse_chi_txt(path, encoding=encoding)
    else:
        raise ValueError(
            f"Unsupported CHI650F file extension {suffix!r} for {path}; expected '.bin' or '.txt'."
        )

    if parsed.technique != "CV":
        raise ValueError(
            f"File {path} contains technique {parsed.technique!r} ({parsed.long_tech}), expected 'CV'."
        )
    return parsed


class CHI650FVoltammegram(Voltammegram):
    """单个 CHI650F 循环伏安 (CV) 信号, 附带扫描参数与元数据。"""

    def __init__(
        self,
        data: pd.DataFrame,
        name: str = "CHI650F Voltammegram",
        metadata: dict[str, Any] | None = None,
    ):
        super().__init__(data=data, name=name)
        self.metadata: dict[str, Any] = dict(metadata) if metadata is not None else {}

    @classmethod
    def from_bin(
        cls, path: str | Path, name: str | None = None
    ) -> CHI650FVoltammegram:
        file_path = Path(path)
        parsed = _parse_cv_path(file_path, forced_format="bin")
        return cls(
            data=parsed.data,
            name=name if name is not None else file_path.stem,
            metadata=parsed.metadata,
        )

    @classmethod
    def from_txt(
        cls, path: str | Path, name: str | None = None, encoding: str | None = None
    ) -> CHI650FVoltammegram:
        file_path = Path(path)
        parsed = _parse_cv_path(file_path, encoding=encoding, forced_format="txt")
        return cls(
            data=parsed.data,
            name=name if name is not None else file_path.stem,
            metadata=parsed.metadata,
        )

    @classmethod
    def from_file(
        cls, path: str | Path, name: str | None = None, encoding: str | None = None
    ) -> CHI650FVoltammegram:
        file_path = Path(path)
        parsed = _parse_cv_path(file_path, encoding=encoding)
        return cls(
            data=parsed.data,
            name=name if name is not None else file_path.stem,
            metadata=parsed.metadata,
        )

    @property
    def timestamp(self) -> str | None:
        return self.metadata.get("timestamp")

    @property
    def instrument_model(self) -> str | None:
        return self.metadata.get("instrument_model")

    @property
    def technique(self) -> str | None:
        return self.metadata.get("technique")

    @property
    def parameters(self) -> dict[str, Any]:
        return self.metadata.get("parameters", {})

    @property
    def source_ref(self) -> str | None:
        return self.metadata.get("source_ref")

    @property
    def potentials(self) -> np.ndarray:
        return self.data["Potential (V)"].to_numpy(dtype=float)

    @property
    def currents(self) -> np.ndarray:
        return self.data["Current (A)"].to_numpy(dtype=float)

    @property
    def segments(self) -> list[int]:
        return sorted(int(seg) for seg in self.get_segment_num())

    @property
    def n_segments(self) -> int:
        return len(self.segments)

    @property
    def segments_configured(self) -> int | None:
        return self.parameters.get("segments_configured")

    def set_default_relative_value_limit(self) -> None:
        seg_data = self.get_data_for_active_segments()
        if seg_data.empty:
            return
        axis_limit = self.axis_annotation.limit
        if axis_limit is not None:
            lo, hi = sorted(axis_limit)
            masked = seg_data[
                (seg_data.iloc[:, 0] >= lo) & (seg_data.iloc[:, 0] <= hi)
            ]
            if not masked.empty:
                seg_data = masked
        self.value_annotation.limit = (
            float(seg_data.iloc[:, 1].min()),
            float(seg_data.iloc[:, 1].max()),
        )

    def segment_data(self, segment: int) -> pd.DataFrame:
        subset = self.data[self.data["Segment"] == segment]
        if subset.empty:
            raise KeyError(
                f"Segment {segment} not found in {self.name!r}; available segments: {self.segments}."
            )
        return subset.copy()


@dataclass(slots=True)
class CHI650FCVPlotArgs(Signal1DPlotArgs):
    """CHI650F CV 绘图默认参数。"""

    mode: int = 0
    ax_size: tuple[float, float] | None = (8, 6)


class CHI650FCV(VoltammegramCollection):
    """CHI650F 循环伏安 (CV) 信号集合, 支持 ``.bin`` 与 ``.txt`` 混合批量导入。"""

    def __init__(
        self,
        signals: list[CHI650FVoltammegram] | None = None,
        name: str = "CHI650F CV",
        visible_signal_names: list[str] | None = None,
        description_annotations: list[ContDescAnno] | None = None,
        plot_args: CHI650FCVPlotArgs | None = None,
    ):
        sig_list = list(signals) if signals is not None else []
        if description_annotations is None:
            description_annotations = [
                ContDescAnno(
                    name="Potential",
                    unit="V",
                    limit=(0, 0),
                    margin=(0.1, 0.9),
                ),
                ContDescAnno(
                    name="Current",
                    unit="A",
                    limit=(0, 0),
                    margin=(0.1, 0.9),
                ),
            ]
        if visible_signal_names is None:
            visible_signal_names = [sig.name for sig in sig_list]
        ContinuousSignal1DCollection.__init__(
            self,
            signals=sig_list,
            name=name,
            description_annotations=description_annotations,
            visible_signal_names=visible_signal_names,
            plot_args=plot_args if plot_args is not None else CHI650FCVPlotArgs(),
        )
        self.set_default_annotations()

    def set_default_annotations(self):
        if not self.signals:
            return
        super().set_default_annotations()

    @property
    def metadata(self) -> dict[str, dict[str, Any]]:
        return {
            sig.name: getattr(sig, "metadata", {}) for sig in self.signals
        }

    def set_active_segments(
        self,
        segments: str | int | Iterable[int],
        update_value_limit: bool = True,
    ) -> None:
        """为集合中的所有 CV 信号统一设置当前激活的扫描段 (Segment)。

        ``segments`` 可以是 ``"all"``、单个 ``int`` 或 ``int`` 的可迭代对象。
        """
        if isinstance(segments, str):
            if segments != "all":
                raise ValueError("segments should be 'all', int or iterable of int")
            seg_arg: str | list[int] = "all"
        elif isinstance(segments, (int, np.integer)) and not isinstance(segments, bool):
            seg_arg = [int(segments)]
        elif isinstance(segments, Iterable) and not isinstance(
            segments, (bytes, bytearray, dict)
        ):
            segment_list = list(segments)
            if not all(
                isinstance(seg, (int, np.integer)) and not isinstance(seg, bool)
                for seg in segment_list
            ):
                raise ValueError("segments should be 'all', int or iterable of int")
            seg_arg = [int(seg) for seg in segment_list]
        else:
            raise ValueError("segments should be 'all', int or iterable of int")

        for sig in self.signals:
            sig.set_active_segments(seg_arg, update_value_limit=update_value_limit)

        if not (update_value_limit and self.signals):
            return

        mins: list[float] = []
        maxs: list[float] = []
        for sig in self.signals:
            if sig.value_annotation.limit is not None:
                sig.value_annotation.set_nice_ticks()
                lim = sig.value_annotation.limit
                mins.append(lim[0])
                maxs.append(lim[1])
        if not mins:
            return
        self.value_annotation.limit = (min(mins), max(maxs))
        self.value_annotation.set_nice_ticks()

    def summary(self) -> pd.DataFrame:
        rows: list[dict[str, Any]] = []
        for sig in self.signals:
            meta = getattr(sig, "metadata", {})
            params = meta.get("parameters", {})
            rows.append(
                {
                    "name": sig.name,
                    "timestamp": meta.get("timestamp"),
                    "instrument_model": meta.get("instrument_model"),
                    "source_format": meta.get("source_format"),
                    "init_e_v": params.get("init_e_v"),
                    "high_e_v": params.get("high_e_v"),
                    "low_e_v": params.get("low_e_v"),
                    "init_pn": params.get("init_pn"),
                    "scan_rate_v_s": params.get("scan_rate_v_s"),
                    "segments_configured": params.get("segments_configured"),
                    "segments_recorded": params.get("segments_recorded"),
                    "sample_interval_v": params.get("sample_interval_v"),
                    "quiet_time_sec": params.get("quiet_time_sec"),
                    "sensitivity_a_v": params.get("sensitivity_a_v"),
                    "data_points": params.get("data_points", len(sig.data)),
                    "source_ref": meta.get("source_ref"),
                }
            )
        if not rows:
            return pd.DataFrame(
                columns=[
                    "timestamp",
                    "instrument_model",
                    "source_format",
                    "init_e_v",
                    "high_e_v",
                    "low_e_v",
                    "init_pn",
                    "scan_rate_v_s",
                    "segments_configured",
                    "segments_recorded",
                    "sample_interval_v",
                    "quiet_time_sec",
                    "sensitivity_a_v",
                    "data_points",
                    "source_ref",
                ]
            )
        return pd.DataFrame(rows).set_index("name")

    @classmethod
    def from_exported_files(
        cls,
        paths: str | Path | Sequence[str | Path] | Mapping[str | Path, str],
        name: str | None = None,
        encoding: str | None = None,
    ) -> CHI650FCV:
        path_list, name_list = _normalize_path_inputs(paths)
        signals = [
            CHI650FVoltammegram.from_file(p, name=sig_name, encoding=encoding)
            for p, sig_name in zip(path_list, name_list)
        ]
        return cls(signals=signals, name=name or "CHI650F CV")

    @classmethod
    def from_files(
        cls,
        paths: str | Path | Sequence[str | Path] | Mapping[str | Path, str],
        name: str | None = None,
        encoding: str | None = None,
    ) -> CHI650FCV:
        return cls.from_exported_files(paths=paths, name=name, encoding=encoding)

    @classmethod
    def from_bin(
        cls,
        paths: str | Path | Sequence[str | Path] | Mapping[str | Path, str],
        name: str | None = None,
    ) -> CHI650FCV:
        path_list, name_list = _normalize_path_inputs(paths)
        signals = [
            CHI650FVoltammegram.from_bin(p, name=sig_name)
            for p, sig_name in zip(path_list, name_list)
        ]
        return cls(signals=signals, name=name or "CHI650F CV")

    @classmethod
    def from_txt(
        cls,
        paths: str | Path | Sequence[str | Path] | Mapping[str | Path, str],
        name: str | None = None,
        encoding: str | None = None,
    ) -> CHI650FCV:
        path_list, name_list = _normalize_path_inputs(paths)
        signals = [
            CHI650FVoltammegram.from_txt(p, name=sig_name, encoding=encoding)
            for p, sig_name in zip(path_list, name_list)
        ]
        return cls(signals=signals, name=name or "CHI650F CV")

    @classmethod
    def from_folder(
        cls,
        folder: str | Path,
        pattern: str = "*.bin",
        name: str | None = None,
        encoding: str | None = None,
        only_matching_technique: bool = True,
    ) -> CHI650FCV:
        folder_path = Path(folder)
        if not folder_path.is_dir():
            raise ValueError(f"Folder does not exist: {folder_path}")

        candidates = sorted(p for p in folder_path.glob(pattern) if p.is_file())
        if not candidates:
            raise ValueError(f"No files matching {pattern!r} found in {folder_path}.")

        signals: list[CHI650FVoltammegram] = []
        raw_names: list[str] = []
        parsed_items: list[ParsedCHI650FData] = []
        for file_path in candidates:
            suffix = file_path.suffix.lower()
            if suffix == ".bin":
                parsed = parse_chi_bin(file_path)
            elif suffix == ".txt":
                parsed = parse_chi_txt(file_path, encoding=encoding)
            else:
                if only_matching_technique:
                    continue
                raise ValueError(
                    f"Unsupported CHI650F file extension {suffix!r} for {file_path}."
                )
            if parsed.technique != "CV":
                if only_matching_technique:
                    continue
                raise ValueError(
                    f"File {file_path} is {parsed.technique!r}, expected 'CV'."
                )
            parsed_items.append(parsed)
            raw_names.append(file_path.stem)

        if not parsed_items:
            raise ValueError(
                f"No CHI650F CV files matching {pattern!r} found in {folder_path}."
            )

        for parsed, sig_name in zip(parsed_items, _deduplicate_names(raw_names)):
            signals.append(
                CHI650FVoltammegram(
                    data=parsed.data,
                    name=sig_name,
                    metadata=parsed.metadata,
                )
            )
        return cls(signals=signals, name=name or folder_path.name)
