"""
CH Instruments CHI650F 电化学阻抗谱 (EIS / ``IMP``) 对象与集合类
===================================================================
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from ....concrete.impedance_spectroscopy import (
    ImpedanceSpectrum,
    ImpedanceSpectrumCollection,
)
from ._bin import ParsedCHI650FData, parse_chi_bin
from ._txt import parse_chi_txt


def _deduplicate_names(names: Sequence[str]) -> list[str]:
    counts: dict[str, int] = {}
    used: set[str] = set()
    result: list[str] = []
    for raw in names:
        if raw not in used:
            used.add(raw)
            counts[raw] = 1
            result.append(raw)
        else:
            idx = counts.get(raw, 1)
            candidate = f"{raw}({idx})"
            while candidate in used:
                idx += 1
                candidate = f"{raw}({idx})"
            counts[raw] = idx + 1
            used.add(candidate)
            result.append(candidate)
    return result


def _normalize_path_inputs(
    paths: str | Path | Sequence[str | Path] | Mapping[str | Path, str],
) -> tuple[list[Path], list[str]]:
    if isinstance(paths, (str, Path)):
        path_list = [Path(paths)]
        name_list = [path_list[0].stem]
    elif isinstance(paths, Mapping):
        if not paths:
            raise ValueError("paths mapping must not be empty.")
        path_list = [Path(p) for p in paths.keys()]
        name_list = [str(v) for v in paths.values()]
    elif isinstance(paths, Sequence):
        if not paths:
            raise ValueError("paths sequence must not be empty.")
        path_list = [Path(p) for p in paths]
        name_list = [p.stem for p in path_list]
    else:
        raise TypeError(
            "paths must be a path, a sequence of paths, or a mapping of {path: label}."
        )
    return path_list, _deduplicate_names(name_list)


def _parse_eis_path(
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

    if parsed.technique != "EIS":
        raise ValueError(
            f"File {path} contains technique {parsed.technique!r} ({parsed.long_tech}), expected 'EIS'."
        )
    return parsed


class CHI650FImpedanceSpectrum(ImpedanceSpectrum):
    """单个 CHI650F EIS (``IMP``) 阻抗谱信号, 附带仪器元数据与参数。"""

    def __init__(
        self,
        data: pd.DataFrame,
        name: str = "CHI650F Impedance Spectrum",
        metadata: dict[str, Any] | None = None,
    ):
        super().__init__(data=data, name=name)
        self.metadata: dict[str, Any] = dict(metadata) if metadata is not None else {}

    @classmethod
    def from_bin(
        cls, path: str | Path, name: str | None = None
    ) -> CHI650FImpedanceSpectrum:
        file_path = Path(path)
        parsed = _parse_eis_path(file_path, forced_format="bin")
        return cls(
            data=parsed.data,
            name=name if name is not None else file_path.stem,
            metadata=parsed.metadata,
        )

    @classmethod
    def from_txt(
        cls, path: str | Path, name: str | None = None, encoding: str | None = None
    ) -> CHI650FImpedanceSpectrum:
        file_path = Path(path)
        parsed = _parse_eis_path(file_path, encoding=encoding, forced_format="txt")
        return cls(
            data=parsed.data,
            name=name if name is not None else file_path.stem,
            metadata=parsed.metadata,
        )

    @classmethod
    def from_file(
        cls, path: str | Path, name: str | None = None, encoding: str | None = None
    ) -> CHI650FImpedanceSpectrum:
        file_path = Path(path)
        parsed = _parse_eis_path(file_path, encoding=encoding)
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


class CHI650FEIS(ImpedanceSpectrumCollection):
    """CHI650F EIS (``IMP``) 阻抗谱集合, 支持 ``.bin`` 与 ``.txt`` 混合批量导入。"""

    def __init__(
        self,
        signals: list[CHI650FImpedanceSpectrum] | None = None,
        name: str = "CHI650F EIS",
    ):
        super().__init__(signals=signals or [], name=name)
        self.signal_type = CHI650FImpedanceSpectrum
        self.name = name

    @property
    def metadata(self) -> dict[str, dict[str, Any]]:
        return {
            sig.name: getattr(sig, "metadata", {}) for sig in self.signals
        }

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
                    "high_frequency_hz": params.get("high_frequency_hz"),
                    "low_frequency_hz": params.get("low_frequency_hz"),
                    "low_freq_actual_hz": params.get("low_freq_actual_hz"),
                    "amplitude_v": params.get("amplitude_v"),
                    "quiet_time_sec": params.get("quiet_time_sec"),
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
                    "high_frequency_hz",
                    "low_frequency_hz",
                    "low_freq_actual_hz",
                    "amplitude_v",
                    "quiet_time_sec",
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
    ) -> CHI650FEIS:
        path_list, name_list = _normalize_path_inputs(paths)
        signals = [
            CHI650FImpedanceSpectrum.from_file(p, name=sig_name, encoding=encoding)
            for p, sig_name in zip(path_list, name_list)
        ]
        return cls(signals=signals, name=name or "CHI650F EIS")

    @classmethod
    def from_files(
        cls,
        paths: str | Path | Sequence[str | Path] | Mapping[str | Path, str],
        name: str | None = None,
        encoding: str | None = None,
    ) -> CHI650FEIS:
        return cls.from_exported_files(paths=paths, name=name, encoding=encoding)

    @classmethod
    def from_bin(
        cls,
        paths: str | Path | Sequence[str | Path] | Mapping[str | Path, str],
        name: str | None = None,
    ) -> CHI650FEIS:
        path_list, name_list = _normalize_path_inputs(paths)
        signals = [
            CHI650FImpedanceSpectrum.from_bin(p, name=sig_name)
            for p, sig_name in zip(path_list, name_list)
        ]
        return cls(signals=signals, name=name or "CHI650F EIS")

    @classmethod
    def from_txt(
        cls,
        paths: str | Path | Sequence[str | Path] | Mapping[str | Path, str],
        name: str | None = None,
        encoding: str | None = None,
    ) -> CHI650FEIS:
        path_list, name_list = _normalize_path_inputs(paths)
        signals = [
            CHI650FImpedanceSpectrum.from_txt(p, name=sig_name, encoding=encoding)
            for p, sig_name in zip(path_list, name_list)
        ]
        return cls(signals=signals, name=name or "CHI650F EIS")

    @classmethod
    def from_folder(
        cls,
        folder: str | Path,
        pattern: str = "*.bin",
        name: str | None = None,
        encoding: str | None = None,
        only_matching_technique: bool = True,
    ) -> CHI650FEIS:
        folder_path = Path(folder)
        if not folder_path.is_dir():
            raise ValueError(f"Folder does not exist: {folder_path}")

        candidates = sorted(p for p in folder_path.glob(pattern) if p.is_file())
        if not candidates:
            raise ValueError(f"No files matching {pattern!r} found in {folder_path}.")

        signals: list[CHI650FImpedanceSpectrum] = []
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
            if parsed.technique != "EIS":
                if only_matching_technique:
                    continue
                raise ValueError(
                    f"File {file_path} is {parsed.technique!r}, expected 'EIS'."
                )
            parsed_items.append(parsed)
            raw_names.append(file_path.stem)

        if not parsed_items:
            raise ValueError(
                f"No CHI650F EIS files matching {pattern!r} found in {folder_path}."
            )

        for parsed, sig_name in zip(parsed_items, _deduplicate_names(raw_names)):
            signals.append(
                CHI650FImpedanceSpectrum(
                    data=parsed.data,
                    name=sig_name,
                    metadata=parsed.metadata,
                )
            )
        return cls(signals=signals, name=name or folder_path.name)
