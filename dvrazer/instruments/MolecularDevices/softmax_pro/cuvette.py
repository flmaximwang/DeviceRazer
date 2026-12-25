"""SoftMax Pro cuvette models: single cuvette signal and cuvette-set collection.

This module holds the shared cuvette domain model:

- :class:`SoftMaxPro_CuvetteData` --- one cuvette spectrum as a
  :class:`ContinuousSignal1D`, parsed from clipboard text or built from
  wavelength/value arrays.
- :class:`SoftMaxPro_CuvetteSet` --- a SoftMax Pro ``CuvetteSet`` section
  (one or many cuvettes) as a :class:`ContinuousSignal1DCollection`.  The
  underlying ``raw`` / ``ref`` matrices are stored so switching between
  ``Raw`` / ``Ref`` / ``Raw-Ref`` and between ``OD`` / ``Transmission`` needs
  no re-reading of the source data.

Both :meth:`SoftMaxPro_CuvetteData.from_clipboard` and
:meth:`SoftMaxPro_CuvetteSet.from_arrays` build their signals through the
single shared factory :meth:`SoftMaxPro_CuvetteData.from_spectrum`.
"""

from __future__ import annotations

from copy import deepcopy
from io import StringIO
from dataclasses import field
from pathlib import Path
from typing import Any, Sequence
import warnings

import numpy as np
import pandas as pd

from ....abstract.signal import ContDescAnno
from ....abstract.signal_1d import ContinuousSignal1D
from ....abstract.signal_1d_collection import ContinuousSignal1DCollection
from ._txt import split_clipboard_sections

#: Supported ``section`` values for :class:`SoftMaxPro_CuvetteSet`.
_CUVETTE_SET_SECTIONS = ("Raw-Ref", "Raw", "Ref")


class SoftMaxPro_CuvetteData(ContinuousSignal1D):
    """
    解析 SoftMax Pro 比色皿 (Cuvette) 数据。

    支持 SoftMax Pro 导出的多 section 格式（由空行分隔）：
      - Raw 数据（section name = "Wavelength"）
      - Ref 数据（section name = "Ref"）
      - Raw-Ref 数据（section name = "Raw-Ref"）

    示例::

        from dvrazer.instruments.MolecularDevices.softmax_pro import (
            SoftMaxPro_CuvetteData,
        )

        # 默认返回 Raw-Ref (OD)
        curve = SoftMaxPro_CuvetteData.from_clipboard(txt="data.txt")

        # 指定 mode = Transmission
        curve = SoftMaxPro_CuvetteData.from_clipboard(txt="data.txt", mode="Transmission")

        # 读取 Ref 段
        ref = SoftMaxPro_CuvetteData.from_clipboard(txt="data.txt", section="Ref")
    """

    _MODE_MAP = {
        "OD": ("Absorbance (OD)", "cm⁻¹"),
        "Transmission": ("Transmission", "%"),
    }

    _extra_metadata: dict = field(default_factory=dict)

    @property
    def metadata(self) -> dict:
        """Extra metadata dict attached to this cuvette signal.

        Backed by ``_extra_metadata`` (kept as a public attribute for
        backwards compatibility with existing scripts).
        """
        return self._extra_metadata

    @metadata.setter
    def metadata(self, value: dict) -> None:
        self._extra_metadata = value

    @classmethod
    def _validate_mode(cls, mode: str) -> tuple[str, str]:
        """Return ``(value_name, value_unit)`` for *mode* or raise ``ValueError``."""
        if mode not in cls._MODE_MAP:
            raise ValueError(
                f"Unsupported mode '{mode}'. "
                f"Supported modes: {list(cls._MODE_MAP.keys())}"
            )
        return cls._MODE_MAP[mode]

    @classmethod
    def from_spectrum(
        cls,
        wavelengths,
        values,
        *,
        name: str,
        section: str = "Raw-Ref",
        mode: str = "OD",
        metadata: dict | None = None,
    ) -> "SoftMaxPro_CuvetteData":
        """Create a cuvette spectrum signal from wavelength/value arrays.

        This is the single shared signal-construction path used by both
        :meth:`from_clipboard` and :class:`SoftMaxPro_CuvetteSet`.

        Parameters
        ----------
        wavelengths : Sequence[float] | np.ndarray
            1D wavelength axis (nm).
        values : Sequence[float] | np.ndarray
            Values matching ``wavelengths`` (1D).
        name : str
            Signal name (e.g. the cuvette ID ``"A1"``).
        section : str, default="Raw-Ref"
            Track the values came from; recorded in metadata only.
        mode : str, default="OD"
            ``"OD"`` (absorbance) or ``"Transmission"`` (%).
        metadata : dict, optional
            Extra metadata stored in ``_extra_metadata``; ``section`` and
            ``mode`` are always recorded.

        Returns
        -------
        SoftMaxPro_CuvetteData
        """
        value_name, value_unit = cls._validate_mode(mode)

        wavelengths = np.asarray(wavelengths, dtype=float).ravel()
        values = np.asarray(values, dtype=float).ravel()
        if wavelengths.shape != values.shape:
            raise ValueError(
                f"wavelengths and values must have the same length, got "
                f"{wavelengths.shape[0]} and {values.shape[0]}."
            )

        result_df = pd.DataFrame(
            {
                "Wavelength": wavelengths,
                name: values,
            }
        )

        result = cls.from_data(
            data=result_df,
            axis_name="Wavelength",
            axis_unit="nm",
            value_name=value_name,
            value_unit=value_unit,
            name=name,
        )

        extra = dict(metadata) if metadata is not None else {}
        extra["section"] = section
        extra["mode"] = mode
        result._extra_metadata = extra
        return result

    @classmethod
    def from_clipboard(
        cls,
        txt: str | Path = None,
        text: str | None = None,
        section: str = "Raw-Ref",
        mode: str = "OD",
    ) -> "SoftMaxPro_CuvetteData":
        """
        从 SoftMax Pro 导出的比色皿数据中解析指定的 section。

        Parameters
        ----------
        txt: str | Path, optional
            文件路径（尝试 UTF-8 读取）。
        text: str, optional
            直接传入的文本内容（例如从剪贴板粘贴的内容）。
        section: str, default="Raw-Ref"
            要返回的 section 名称：
              - ``"Wavelength"``  — 原始测量数据
              - ``"Ref"``         — 参比数据
              - ``"Raw-Ref"``     — 扣背景后的结果数据
        mode: str, default="OD"
            数据类型：
              - ``"OD"``           — 吸光度 (cm⁻¹)
              - ``"Transmission"`` — 透光率 (%)

        Returns
        -------
        SoftMaxPro_CuvetteData
            一个 ContinuousSignal1D 对象，axis=Wavelength (nm),
            value 根据 mode 确定。
        """
        if txt is not None:
            txt_path = Path(txt)
            try:
                text = txt_path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                text = txt_path.read_text(encoding="utf-16-le")
        elif text is None:
            raise ValueError("Either 'txt' or 'text' must be provided.")

        if mode not in cls._MODE_MAP:
            raise ValueError(
                f"Unsupported mode '{mode}'. Supported modes: {list(cls._MODE_MAP.keys())}"
            )

        # --- 按空行分割 section ---
        sections = split_clipboard_sections(text)

        if section not in sections:
            available = list(sections.keys())
            raise KeyError(
                f"Section '{section}' not found. " f"Available sections: {available}"
            )

        # --- 解析目标 section ---
        section_text = "\n".join(sections[section])
        data = pd.read_csv(StringIO(section_text), sep="\t")

        axis_col = data.columns[0]  # Wavelength (nm) or section name as placeholder
        sample_col = data.columns[2]  # 第三列是样本名对应的测量值

        axis_values = data[axis_col].astype(float).values
        value_values = data[sample_col].astype(float).values

        # Temperature 作为 metadata
        temperature_str = str(data.iloc[0, 1])
        try:
            temperature = float(
                temperature_str.replace("¡C", "").replace("°C", "").strip()
            )
        except (ValueError, AttributeError):
            temperature = None

        return cls.from_spectrum(
            axis_values,
            value_values,
            name=f"{section} ({sample_col})",
            section=section,
            mode=mode,
            metadata={
                "sample_name": sample_col,
                "temperature": temperature,
            },
        )


class SoftMaxPro_CuvetteSet(ContinuousSignal1DCollection):
    """A SoftMax Pro ``CuvetteSet`` section (one or many cuvettes).

    The collection contains one :class:`SoftMaxPro_CuvetteData` signal per
    cuvette, named by its cuvette ID (``"A1"``, ``"A2"``, ..., ``"B9"``), so
    indexing (``cuvette_set["A1"]``) and plotting (``cuvette_set.plot()``)
    match :class:`SoftMaxPro_Plate_Spectrum`.

    Underlying ``raw`` and optional ``ref`` matrices
    (``(n_points, n_cuvettes)``) are stored so that ``.raw``, ``.ref``,
    ``.raw_ref`` and ``.view(section=..., mode=...)`` return new views without
    re-reading the source file.

    ``metadata`` keys include ``name``, ``section``, ``mode`` and ``template``
    (plus any caller-supplied metadata such as ``experiment``,
    ``section_name``, ``device_info``, ``temperature_info``, ``read_details``
    and per-cuvette ``cuvettes`` info).
    """

    _MODE_MAP = SoftMaxPro_CuvetteData._MODE_MAP

    @property
    def metadata(self) -> dict:
        return self._metadata

    @metadata.setter
    def metadata(self, value: dict) -> None:
        self._metadata = value

    # ============================ Construction ============================

    @classmethod
    def from_arrays(
        cls,
        wavelengths: Sequence[float] | np.ndarray,
        raw_values: np.ndarray,
        *,
        well_names: Sequence[str],
        ref_values: np.ndarray | None = None,
        name: str = "CuvetteSet",
        section: str = "Raw-Ref",
        mode: str = "OD",
        template: list[dict[str, Any]] | None = None,
        metadata: dict[str, Any] | None = None,
        cuvette_metadata: list[dict[str, Any]] | None = None,
    ) -> "SoftMaxPro_CuvetteSet":
        """Build a cuvette set from wavelength and raw/ref matrices.

        Parameters
        ----------
        wavelengths : Sequence[float] | np.ndarray
            1D wavelength axis, shape ``(n_points,)``.
        raw_values : np.ndarray
            Raw measurements, shape ``(n_points, n_cuvettes)``.  A 1D array of
            shape ``(n_points,)`` is accepted when ``well_names`` has a single
            element and is reshaped to ``(n_points, 1)``.
        well_names : Sequence[str]
            Cuvette IDs, one per column of ``raw_values`` (e.g. ``["A1"]``
            or ``["A1", ..., "B9"]``).
        ref_values : np.ndarray, optional
            Reference measurements with the same shape as ``raw_values``.
        name : str, default="CuvetteSet"
            Collection name (the canonical block name from the project).
        section : str, default="Raw-Ref"
            ``"Raw-Ref"`` (``raw - ref``; falls back to ``raw`` with a
            ``UserWarning`` when no ref is given), ``"Raw"`` or ``"Ref"``
            (raises ``ValueError`` when no ref is given).
        mode : str, default="OD"
            ``"OD"`` (absorbance) or ``"Transmission"``
            (``100.0 * 10.0 ** (-od)``).
        template : list[dict[str, Any]], optional
            Sample groupings ``[{"group": str, "sample": str, "wells": [...]}]``.
        metadata : dict[str, Any], optional
            Extra metadata; ``name``, ``section``, ``mode`` and ``template`` are
            always recorded.
        cuvette_metadata : list[dict[str, Any]], optional
            Per-cuvette metadata dicts, one per well (e.g. timestamps,
            temperature, device info).

        Returns
        -------
        SoftMaxPro_CuvetteSet
        """
        # --- validate section / mode ---
        if section not in _CUVETTE_SET_SECTIONS:
            raise ValueError(
                f"Unsupported section '{section}'. "
                f"Supported sections: {list(_CUVETTE_SET_SECTIONS)}"
            )
        SoftMaxPro_CuvetteData._validate_mode(mode)

        # --- validate shapes ---
        wavelengths_arr = np.asarray(wavelengths, dtype=float)
        if wavelengths_arr.ndim != 1:
            raise ValueError(
                f"wavelengths must be 1D, got shape {wavelengths_arr.shape}."
            )

        well_names_tuple = tuple(str(w) for w in well_names)
        if len(well_names_tuple) == 0:
            raise ValueError("well_names must contain at least one cuvette ID.")
        if len(set(well_names_tuple)) != len(well_names_tuple):
            raise ValueError("well_names must not contain duplicates.")

        raw_arr = np.asarray(raw_values, dtype=float)
        if raw_arr.ndim == 1 and len(well_names_tuple) == 1:
            raw_arr = raw_arr.reshape(-1, 1)
        if raw_arr.ndim != 2:
            raise ValueError(
                f"raw_values must be 2D with shape (n_points, n_cuvettes), "
                f"got shape {raw_arr.shape}."
            )
        if raw_arr.shape[0] != wavelengths_arr.shape[0]:
            raise ValueError(
                f"raw_values has {raw_arr.shape[0]} rows but wavelengths has "
                f"{wavelengths_arr.shape[0]} points."
            )
        if raw_arr.shape[1] != len(well_names_tuple):
            raise ValueError(
                f"raw_values has {raw_arr.shape[1]} columns but well_names "
                f"has {len(well_names_tuple)} entries."
            )

        ref_arr: np.ndarray | None = None
        if ref_values is not None:
            ref_arr = np.asarray(ref_values, dtype=float)
            if ref_arr.ndim == 1 and len(well_names_tuple) == 1:
                ref_arr = ref_arr.reshape(-1, 1)
            if ref_arr.shape != raw_arr.shape:
                raise ValueError(
                    f"ref_values must match raw_values shape {raw_arr.shape}, "
                    f"got shape {ref_arr.shape}."
                )

        # --- immutable copies ---
        wavelengths_arr = np.array(wavelengths_arr, dtype=float, copy=True)
        wavelengths_arr.setflags(write=False)
        raw_arr = np.array(raw_arr, dtype=float, copy=True)
        raw_arr.setflags(write=False)
        if ref_arr is not None:
            ref_arr = np.array(ref_arr, dtype=float, copy=True)
            ref_arr.setflags(write=False)

        template_list = cls._normalise_template(template)

        if cuvette_metadata is None:
            cuvette_metadata_list: list[dict[str, Any]] = [
                {} for _ in well_names_tuple
            ]
        else:
            cuvette_metadata_list = [dict(m) for m in cuvette_metadata]
            if len(cuvette_metadata_list) != len(well_names_tuple):
                raise ValueError(
                    f"cuvette_metadata has {len(cuvette_metadata_list)} entries "
                    f"but there are {len(well_names_tuple)} cuvettes."
                )

        metadata_dict: dict[str, Any] = dict(metadata) if metadata is not None else {}
        metadata_dict["name"] = name
        metadata_dict["section"] = section
        metadata_dict["mode"] = mode
        metadata_dict["template"] = template_list

        obj = cls(
            signals=[],
            description_annotations=[
                ContDescAnno(name="Wavelength", unit="nm"),
                ContDescAnno(name=cls._MODE_MAP[mode][0], unit=cls._MODE_MAP[mode][1]),
            ],
            visible_signal_names=list(well_names_tuple),
            name=name,
        )
        obj._wavelengths = wavelengths_arr
        obj._raw_values = raw_arr
        obj._ref_values = ref_arr
        obj._well_names = well_names_tuple
        obj._cuvette_metadata = cuvette_metadata_list
        obj._template = template_list
        obj._section = section
        obj._mode = mode
        obj._metadata = metadata_dict
        obj.signals = obj._build_signals(section, mode)
        return obj

    @staticmethod
    def _normalise_template(
        template: list[dict[str, Any]] | None,
    ) -> list[dict[str, Any]]:
        """Return template entries as fresh ``{"group", "sample", "wells"}`` dicts."""
        result: list[dict[str, Any]] = []
        for entry in template or []:
            result.append(
                {
                    "group": str(entry.get("group", "")),
                    "sample": str(entry.get("sample", "")),
                    "wells": [str(w) for w in entry.get("wells", [])],
                }
            )
        return result

    def _build_signals(self, section: str, mode: str) -> list[SoftMaxPro_CuvetteData]:
        """Build per-cuvette signals for the requested *section* and *mode*."""
        values_matrix = self._resolve_section_matrix(section)
        if mode == "Transmission":
            values_matrix = 100.0 * np.power(10.0, -values_matrix)

        signals: list[SoftMaxPro_CuvetteData] = []
        for col, well_name in enumerate(self._well_names):
            extra = {"sample_name": well_name}
            if self._cuvette_metadata:
                extra.update(self._cuvette_metadata[col])
            signals.append(
                SoftMaxPro_CuvetteData.from_spectrum(
                    self._wavelengths,
                    values_matrix[:, col],
                    name=well_name,
                    section=section,
                    mode=mode,
                    metadata=extra,
                )
            )
        return signals

    def _resolve_section_matrix(self, section: str) -> np.ndarray:
        """Return the ``(n_points, n_cuvettes)`` matrix for *section*."""
        if section == "Raw":
            return self._raw_values
        if section == "Ref":
            if self._ref_values is None:
                raise ValueError(
                    "No Ref track is available for this cuvette set; "
                    "cannot create section 'Ref'."
                )
            return self._ref_values
        if section == "Raw-Ref":
            if self._ref_values is None:
                warnings.warn(
                    "No Ref track is available for this cuvette set; "
                    "section 'Raw-Ref' falls back to Raw values.",
                    UserWarning,
                    stacklevel=3,
                )
                return self._raw_values
            return self._raw_values - self._ref_values
        raise ValueError(
            f"Unsupported section '{section}'. "
            f"Supported sections: {list(_CUVETTE_SET_SECTIONS)}"
        )

    # ============================ Views ============================

    @classmethod
    def from_signals(
        cls,
        signals: list[SoftMaxPro_CuvetteData],
        *,
        name: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> "SoftMaxPro_CuvetteSet":
        """Wrap existing cuvette signals into a cuvette set.

        Used by inherited operations such as
        :meth:`average_similar_signals` that build a new collection from
        derived signals rather than from raw/ref matrices.  The resulting
        views (``.raw``/``.ref``/``.view()``) are derived from the wrapped
        signals' values.
        """
        signals = list(signals)
        wavelengths = np.asarray(signals[0].axis, dtype=float)
        raw_values = np.column_stack(
            [np.asarray(signal.value, dtype=float) for signal in signals]
        )
        well_names = tuple(signal.name for signal in signals)
        first_meta = signals[0].metadata or {}
        section = first_meta.get("section", "Raw-Ref")
        mode = first_meta.get("mode", "OD")
        obj = cls(
            signals=[],
            description_annotations=[None, None],
            visible_signal_names=list(well_names),
            name=name if name is not None else signals[0].name,
        )
        obj._wavelengths = wavelengths
        obj._raw_values = raw_values
        obj._ref_values = None
        obj._well_names = well_names
        obj._cuvette_metadata = [dict(signal.metadata or {}) for signal in signals]
        obj._template = []
        obj._section = section
        obj._mode = mode
        obj._metadata = {}
        if metadata:
            obj._metadata.update(metadata)
        obj._metadata.setdefault("name", obj.name)
        obj._metadata["section"] = section
        obj._metadata["mode"] = mode
        obj._metadata["template"] = []
        obj._expose_values = True
        value_name, value_unit = cls._MODE_MAP[mode]
        obj.description_annotations = [
            ContDescAnno(name="Wavelength", unit="nm"),
            ContDescAnno(name=value_name, unit=value_unit),
        ]
        obj.signals = signals
        return obj

    @classmethod
    def from_similar_signals(
        cls,
        signals: list[SoftMaxPro_CuvetteData],
        name="Untitled",
        signal_names: list[str] | None = None,
    ) -> "SoftMaxPro_CuvetteSet":
        copied = super().from_similar_signals(
            signals, name=name, signal_names=signal_names
        )
        return cls.from_signals(copied.signals, name=copied.name)

    def average_similar_signals(
        self, func_to_define_similarity=lambda x: x.split()[0]
    ) -> "SoftMaxPro_CuvetteSet":
        """Average signals with similar names, keeping annotation config.

        The returned cuvette set keeps the axis/value annotation configuration
        (limits, ticks) of the collection and its signals, so the result can be
        plotted without calling :meth:`set_default_annotations` again.
        """
        result = super().average_similar_signals(
            func_to_define_similarity=func_to_define_similarity
        )
        # ``super()`` reuses single-signal members directly; copy them so the
        # result never aliases the parent collection's signals.
        result.signals = [deepcopy(signal) for signal in result.signals]
        result.name = self.name
        result._metadata["name"] = self.name
        result._template = [dict(e) for e in self._filtered_template()]
        result._metadata["template"] = result._template
        result._expose_values = True
        result._raw_values = np.column_stack(
            [np.asarray(signal.value, dtype=float) for signal in result.signals]
        )
        result._ref_values = None
        result._well_names = tuple(signal.name for signal in result.signals)
        result._section = self._section
        result._mode = self._mode
        # Carry over the configured annotation settings (limits and ticks).
        axis_limits = self.axis_annotation.limit
        if axis_limits is not None:
            result.axis_annotation.limit = axis_limits
        result.axis_annotation.ticklabel_floor = self.axis_annotation.ticklabel_floor
        result.axis_annotation.ticklabel_space_major = (
            self.axis_annotation.ticklabel_space_major
        )
        result.axis_annotation.ticklabel_space_minor = (
            self.axis_annotation.ticklabel_space_minor
        )
        value_limits = self.value_annotation.limit
        if value_limits is not None:
            result.value_annotation.limit = value_limits
        result.value_annotation.ticklabel_floor = (
            self.value_annotation.ticklabel_floor
        )
        result.value_annotation.ticklabel_space_major = (
            self.value_annotation.ticklabel_space_major
        )
        result.value_annotation.ticklabel_space_minor = (
            self.value_annotation.ticklabel_space_minor
        )
        for signal in result.signals:
            if signal.axis_annotation.limit is None:
                signal.axis_annotation.limit = axis_limits
            if signal.axis_annotation.ticklabel_space_major is None:
                signal.axis_annotation.ticklabel_floor = (
                    self.axis_annotation.ticklabel_floor
                )
                signal.axis_annotation.ticklabel_space_major = (
                    self.axis_annotation.ticklabel_space_major
                )
                signal.axis_annotation.ticklabel_space_minor = (
                    self.axis_annotation.ticklabel_space_minor
                )
            if signal.value_annotation.limit is None:
                signal.value_annotation.limit = value_limits
            if signal.value_annotation.ticklabel_space_major is None:
                signal.value_annotation.ticklabel_floor = (
                    self.value_annotation.ticklabel_floor
                )
                signal.value_annotation.ticklabel_space_major = (
                    self.value_annotation.ticklabel_space_major
                )
                signal.value_annotation.ticklabel_space_minor = (
                    self.value_annotation.ticklabel_space_minor
                )
        return result

    def _new_like(
        self,
        *,
        raw_values: np.ndarray,
        ref_values: np.ndarray | None,
        well_names: Sequence[str],
        cuvette_metadata: list[dict[str, Any]],
        template: list[dict[str, Any]],
        section: str,
        mode: str,
        name: str,
    ) -> "SoftMaxPro_CuvetteSet":
        """Create a new cuvette set sharing ``self``'s settings and data."""
        obj = type(self)(
            signals=[],
            description_annotations=[None, None],
            visible_signal_names=list(well_names),
            name=name,
        )
        obj._wavelengths = self._wavelengths
        obj._raw_values = raw_values
        obj._ref_values = ref_values
        obj._well_names = tuple(well_names)
        obj._cuvette_metadata = [dict(m) for m in cuvette_metadata]
        obj._template = [dict(e) for e in template]
        obj._section = section
        obj._mode = mode
        obj._expose_values = getattr(self, "_expose_values", False)
        obj._metadata = dict(self._metadata)
        obj._metadata["name"] = name
        obj._metadata["section"] = section
        obj._metadata["mode"] = mode
        obj._metadata["template"] = template
        value_name, value_unit = self._MODE_MAP[mode]
        obj.description_annotations = [
            ContDescAnno(name="Wavelength", unit="nm"),
            ContDescAnno(name=value_name, unit=value_unit),
        ]
        obj.signals = obj._build_signals(section, mode)
        return obj

    # ============================ Properties ============================

    @property
    def wavelengths(self) -> np.ndarray:
        """Read-only 1D wavelength array (nm)."""
        return self._wavelengths

    @property
    def well_names(self) -> tuple[str, ...]:
        """Cuvette IDs in column order."""
        return self._well_names

    @property
    def section(self) -> str:
        """Current section: ``"Raw-Ref"``, ``"Raw"`` or ``"Ref"``."""
        return self._section

    @property
    def mode(self) -> str:
        """Current mode: ``"OD"`` or ``"Transmission"``."""
        return self._mode

    @property
    def has_ref(self) -> bool:
        """Whether a reference track is stored."""
        return self._ref_values is not None

    @property
    def cuvette_metadata(self) -> list[dict[str, Any]]:
        """Per-cuvette metadata dicts (in cuvette order)."""
        return [dict(m) for m in self._cuvette_metadata]

    @property
    def template(self) -> list[dict[str, Any]]:
        """Template sample groupings (filtered to wells present here)."""
        return self._filtered_template()

    @property
    def samples(self) -> dict[str, list[str]]:
        """Map sample name to its ordered cuvette IDs in this set."""
        result: dict[str, list[str]] = {}
        for entry in self.template:
            wells = result.setdefault(entry["sample"], [])
            for well in entry["wells"]:
                if well not in wells:
                    wells.append(well)
        return result

    def _filtered_template(self) -> list[dict[str, Any]]:
        present = set(self._well_names)
        filtered: list[dict[str, Any]] = []
        for entry in self._template:
            wells = [w for w in entry["wells"] if w in present]
            if wells:
                filtered.append(
                    {
                        "group": entry["group"],
                        "sample": entry["sample"],
                        "wells": wells,
                    }
                )
        return filtered

    # ============================ View switching ============================

    def view(
        self,
        section: str | None = None,
        mode: str | None = None,
    ) -> "SoftMaxPro_CuvetteSet":
        """Return a new cuvette set for the requested track and mode.

        Parameters
        ----------
        section : str, optional
            ``"Raw-Ref"`` (``raw - ref``; falls back to ``raw`` with a
            warning when no ref track exists), ``"Raw"`` or ``"Ref"``.
            Defaults to the current ``self.section``.
        mode : str, optional
            ``"OD"`` or ``"Transmission"`` (``100.0 * 10.0 ** (-od)``).
            Defaults to the current ``self.mode``.
        """
        section = self.section if section is None else section
        mode = self.mode if mode is None else mode
        if section not in _CUVETTE_SET_SECTIONS:
            raise ValueError(
                f"Unsupported section '{section}'. "
                f"Supported sections: {list(_CUVETTE_SET_SECTIONS)}"
            )
        SoftMaxPro_CuvetteData._validate_mode(mode)
        if getattr(self, "_expose_values", False):
            return self._view_from_exposed(section, mode)
        return self._new_like(
            raw_values=self._raw_values,
            ref_values=self._ref_values,
            well_names=self._well_names,
            cuvette_metadata=self._cuvette_metadata,
            template=self._template,
            section=section,
            mode=mode,
            name=self.name,
        )

    def _view_from_exposed(
        self, section: str, mode: str
    ) -> "SoftMaxPro_CuvetteSet":
        """View for collections built from derived (exposed) signals.

        The exposed signals carry the current values (already in
        ``self.section``/``self.mode``); only a mode change can be derived.
        """
        base_mode = self._mode
        base_values = np.column_stack(
            [np.asarray(signal.value, dtype=float) for signal in self.signals]
        )
        if mode == base_mode:
            values = base_values
        elif base_mode == "OD" and mode == "Transmission":
            values = 100.0 * np.power(10.0, -base_values)
        elif base_mode == "Transmission" and mode == "OD":
            with np.errstate(divide="ignore"):
                values = -np.log10(values / 100.0)
        else:  # pragma: no cover - _MODE_MAP only has OD / Transmission
            raise ValueError(f"Unsupported mode '{mode}'.")
        if section == self.section:
            base_section = self.section
        else:
            warnings.warn(
                f"Derived signals have no separate '{section}' track; "
                f"using the current '{self.section}' values.",
                UserWarning,
                stacklevel=3,
            )
            base_section = self.section
        obj = type(self)(
            signals=[],
            description_annotations=[None, None],
            visible_signal_names=list(self._well_names),
            name=self.name,
        )
        obj._wavelengths = self._wavelengths
        obj._raw_values = np.array(base_values, dtype=float, copy=True)
        obj._ref_values = None
        obj._well_names = self._well_names
        obj._cuvette_metadata = [dict(m) for m in self._cuvette_metadata]
        obj._template = [dict(e) for e in self._template]
        obj._section = base_section
        obj._mode = mode
        obj._expose_values = True
        obj._metadata = dict(self._metadata)
        obj._metadata["section"] = base_section
        obj._metadata["mode"] = mode
        value_name, value_unit = self._MODE_MAP[mode]
        obj.description_annotations = [
            ContDescAnno(name="Wavelength", unit="nm"),
            ContDescAnno(name=value_name, unit=value_unit),
        ]
        obj.signals = obj._build_signals_from_values(base_section, mode, values)
        return obj

    def _build_signals_from_values(
        self, section: str, mode: str, values: np.ndarray
    ) -> list[SoftMaxPro_CuvetteData]:
        """Build signals for *section*/*mode* from an explicit value matrix."""
        signals: list[SoftMaxPro_CuvetteData] = []
        for col, well_name in enumerate(self._well_names):
            extra = {"sample_name": well_name}
            if self._cuvette_metadata:
                extra.update(self._cuvette_metadata[col])
            signals.append(
                SoftMaxPro_CuvetteData.from_spectrum(
                    self._wavelengths,
                    values[:, col],
                    name=well_name,
                    section=section,
                    mode=mode,
                    metadata=extra,
                )
            )
        return signals

    @property
    def raw(self) -> "SoftMaxPro_CuvetteSet":
        return self.view(section="Raw")

    @property
    def ref(self) -> "SoftMaxPro_CuvetteSet":
        return self.view(section="Ref")

    @property
    def raw_ref(self) -> "SoftMaxPro_CuvetteSet":
        return self.view(section="Raw-Ref")

    # ============================ Sample slicing ============================

    def sample(
        self,
        name: str,
        *,
        group: str | None = None,
    ) -> "SoftMaxPro_CuvetteSet":
        """Return a new cuvette set with only the cuvettes for sample *name*.

        Parameters
        ----------
        name : str
            Sample name as defined in the template.
        group : str, optional
            Restrict the assignment lookup to this template group.

        Raises
        ------
        KeyError
            If no assignment matches, listing the available sample names.
        """
        selected: list[str] = []
        present = set(self._well_names)
        for entry in self._template:
            if group is not None and entry["group"] != group:
                continue
            if entry["sample"] != name:
                continue
            for well in entry["wells"]:
                if well in present and well not in selected:
                    selected.append(well)

        if not selected:
            available = sorted({entry["sample"] for entry in self._template})
            raise KeyError(
                f"Sample '{name}' not found in cuvette set '{self.name}'. "
                f"Available samples: {available}"
            )

        indices = [self._well_names.index(well) for well in selected]
        raw_subset = np.array(
            self._raw_values[:, indices], dtype=float, copy=True
        )
        raw_subset.setflags(write=False)
        if self._ref_values is not None:
            ref_subset = np.array(
                self._ref_values[:, indices], dtype=float, copy=True
            )
            ref_subset.setflags(write=False)
        else:
            ref_subset = None
        return self._new_like(
            raw_values=raw_subset,
            ref_values=ref_subset,
            well_names=selected,
            cuvette_metadata=[self._cuvette_metadata[i] for i in indices],
            template=self._filtered_template(),
            section=self._section,
            mode=self._mode,
            name=name,
        )
