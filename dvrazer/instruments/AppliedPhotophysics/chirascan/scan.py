"""High-level Chirascan ``.dsx`` datastore model built on DVRazer signals.

- :class:`ChirascanScanPlotArgs` --- default vertical stacked ``mode=2``
  plotting layout for Circular Dichroism (``CD``) + High Voltage (``HV``).
- :class:`ChirascanScan` --- a :class:`Signal1DCollection` holding every
  channel recorded in a Chirascan ``.dsx`` file (e.g. ``CircularDichroism``,
  ``HV``, ``Absorbance``, ``Voltage``, ``Count``, ``SE``, ``Temperature``).
  The ``CircularDichroism`` channel is returned as a :class:`CDSpectrum` and,
  when an ``SE`` channel is present, carries ``SE`` as its ``value_std`` for
  native error-band plotting and Gaussian error propagation across buffer
  subtraction and unit conversions.
- :func:`load_cd_collection` --- convenience loader for comparing, subtracting,
  or averaging multiple ``.dsx`` scans as a :class:`CDSpectrumCollection`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

import numpy as np
import pandas as pd

from ....abstract.display import Signal1DPlotArgs
from ....abstract.signal import ContDescAnno
from ....abstract.signal_1d import ContinuousSignal1D
from ....abstract.signal_1d_collection import Signal1DCollection
from ....concrete.spectroscopy import (
    AbsorbSpec,
    CDSpectrum,
    CDSpectrumCollection,
    Spectrum,
    SpectrumCollection,
)
from ._dsx import (
    DSXAxis,
    DSXLogEntry,
    ParsedDSX,
    parse_bandwidth_nm,
    parse_concentration_m,
    parse_dsx,
    parse_pathlength_mm,
    parse_temperature_c,
    parse_time_per_point_s,
)

_DEFAULT_VISIBLE_CHANNELS: tuple[str, ...] = ("CircularDichroism", "HV")


@dataclass(slots=True)
class ChirascanScanPlotArgs(Signal1DPlotArgs):
    """Default plotting parameters for :class:`ChirascanScan`.

    Uses ``mode=2`` (separate panels) so ``CircularDichroism`` and ``HV`` stack
    vertically with aligned wavelength axes.
    """

    def __post_init__(self) -> None:
        self.mode = 2
        self.ax_size = (14, 5)


@dataclass
class ChirascanScan(Signal1DCollection):
    """Applied Photophysics Chirascan ``.dsx`` scan as a :class:`Signal1DCollection`.

    Every channel in the ``.dsx`` file is stored as a :class:`ContinuousSignal1D`
    with an ascending independent axis (e.g. wavelength ``200 → 260 nm``):

    - ``CircularDichroism`` → :class:`CDSpectrum` (with ``SE`` attached as
      ``value_std`` by default)
    - ``Absorbance`` → :class:`AbsorbSpec`
    - other channels (``HV``, ``Voltage``, ``Count``, ``SE``, ``Temperature``,
      etc.) → :class:`Spectrum`

    By default ``visible_signal_names`` is ``["CircularDichroism", "HV"]`` and
    ``plot_args.mode`` is ``2`` (stacked vertical panels).
    """

    signal_type: type = ContinuousSignal1D
    plot_args: ChirascanScanPlotArgs = field(default_factory=ChirascanScanPlotArgs)
    metadata: dict[str, Any] = field(default_factory=dict)
    misc: dict[str, str] = field(default_factory=dict)
    logs: list[DSXLogEntry] = field(default_factory=list)
    guid: str = ""
    timestamp: str = ""
    axes_info: list[DSXAxis] = field(default_factory=list)

    # ------------------------------------------------------------------
    # Constructors
    # ------------------------------------------------------------------

    @classmethod
    def from_parsed(
        cls,
        parsed: ParsedDSX,
        *,
        name: str = "Chirascan Scan",
        attach_se: bool = True,
        default_visible: Sequence[str] | None = None,
        slice_index: tuple[int, ...] | None = None,
        primary_axis: int = -1,
    ) -> "ChirascanScan":
        """Build a :class:`ChirascanScan` from an already-parsed :class:`ParsedDSX`.

        For multi-dimensional ``.dsx`` files (``len(parsed.axes) > 1``), pass
        ``slice_index`` with one index per non-primary axis to extract a 1D scan
        along ``primary_axis`` (defaults to the last axis).
        """
        n_axes = len(parsed.axes)
        if n_axes == 0:
            raise ValueError("ParsedDSX contains no axes.")

        primary_idx = primary_axis if primary_axis >= 0 else n_axes + primary_axis
        if not (0 <= primary_idx < n_axes):
            raise ValueError(
                f"primary_axis={primary_axis} is out of range for {n_axes} axis(es)."
            )

        if n_axes == 1:
            axis_obj = parsed.axes[0]
            data_2d = parsed.data  # shape: (n_channels, n_pts)
        else:
            other_axes = [
                (i, ax) for i, ax in enumerate(parsed.axes) if i != primary_idx
            ]
            if slice_index is None or len(slice_index) != len(other_axes):
                axis_desc = ", ".join(
                    f"{ax.name}({len(ax.values)})" for _, ax in other_axes
                )
                raise ValueError(
                    f"Multi-dimensional .dsx file has {n_axes} axes "
                    f"({[ax.name for ax in parsed.axes]}); pass slice_index with "
                    f"{len(other_axes)} index(es) for [{axis_desc}] or use "
                    f"parse_dsx() directly."
                )
            indexer: list[int | slice] = [slice(None)]  # channel dim
            slice_iter = iter(slice_index)
            for ax_i in range(n_axes):
                if ax_i == primary_idx:
                    indexer.append(slice(None))
                else:
                    indexer.append(int(next(slice_iter)))
            axis_obj = parsed.axes[primary_idx]
            data_2d = parsed.data[tuple(indexer)]

        raw_axis = np.asarray(axis_obj.values, dtype=float)
        # Ensure strictly ascending axis order so np.interp / slicing / peak
        # detection / signal arithmetic work reliably (Chirascan scans typically
        # sweep high-to-low wavelength, e.g. 260 -> 200 nm).
        order = np.argsort(raw_axis, kind="mergesort")
        axis_values = raw_axis[order]

        # Locate SE channel if we should attach it to CircularDichroism.
        se_values: np.ndarray | None = None
        if attach_se:
            for ch_idx, ch in enumerate(parsed.channels):
                if ch.name.lower() == "se":
                    se_values = np.asarray(data_2d[ch_idx], dtype=float)[order]
                    break

        shared_meta: dict[str, Any] = dict(parsed.metadata)
        shared_meta.setdefault("guid", parsed.guid)
        shared_meta.setdefault("timestamp", parsed.creation_timestamp or parsed.file_timestamp)
        if parsed.misc:
            shared_meta["misc"] = dict(parsed.misc)

        pathlength = parse_pathlength_mm(parsed.metadata)
        concentration = parse_concentration_m(parsed.metadata)
        temperature = parse_temperature_c(parsed.metadata)
        time_per_point = parse_time_per_point_s(parsed.metadata)
        bandwidth = parse_bandwidth_nm(parsed.axes)
        if pathlength is not None:
            shared_meta["pathlength_mm"] = pathlength
        if concentration is not None:
            shared_meta["concentration_m"] = concentration
        if temperature is not None:
            shared_meta["temperature_c"] = temperature
        if time_per_point is not None:
            shared_meta["time_per_point_s"] = time_per_point
        if bandwidth is not None:
            shared_meta["bandwidth_nm"] = bandwidth

        signals: list[ContinuousSignal1D] = []
        seen_names: dict[str, int] = {}
        for ch_idx, ch in enumerate(parsed.channels):
            sig_name = ch.name or f"Channel_{ch_idx}"
            if sig_name in seen_names:
                seen_names[sig_name] += 1
                sig_name = f"{sig_name}_{seen_names[sig_name]}"
            else:
                seen_names[sig_name] = 1

            y_values = np.asarray(data_2d[ch_idx], dtype=float)[order]
            lower = ch.name.lower()

            if lower == "circulardichroism":
                cols: dict[str, np.ndarray] = {
                    axis_obj.name: axis_values,
                    sig_name: y_values,
                }
                if se_values is not None:
                    cols["SE"] = se_values
                df = pd.DataFrame(cols)
                sig: ContinuousSignal1D = CDSpectrum.from_data(
                    data=df,
                    axis_name=axis_obj.name,
                    axis_unit=axis_obj.unit,
                    value_name="Circular Dichroism",
                    value_unit=ch.unit,
                    name=sig_name,
                )
            elif lower == "absorbance":
                df = pd.DataFrame({axis_obj.name: axis_values, sig_name: y_values})
                sig = AbsorbSpec.from_data(
                    data=df,
                    axis_name=axis_obj.name,
                    axis_unit=axis_obj.unit,
                    value_name="Absorbance",
                    value_unit=ch.unit,
                    name=sig_name,
                )
            else:
                df = pd.DataFrame({axis_obj.name: axis_values, sig_name: y_values})
                sig = Spectrum.from_data(
                    data=df,
                    axis_name=axis_obj.name,
                    axis_unit=axis_obj.unit,
                    value_name=sig_name,
                    value_unit=ch.unit,
                    name=sig_name,
                )

            sig.metadata = {
                **shared_meta,
                "channel_spec": ch.raw_spec,
                "channel_flags": dict(ch.flags),
            }
            signals.append(sig)

        channel_names = [sig.name for sig in signals]
        if default_visible is not None:
            missing = [ch for ch in default_visible if ch not in channel_names]
            if missing:
                raise ValueError(
                    f"Requested visible channel(s) not found: {missing}; "
                    f"available channels: {channel_names}"
                )
            visible = list(default_visible)
        else:
            visible = [ch for ch in _DEFAULT_VISIBLE_CHANNELS if ch in channel_names]
            if not visible:
                visible = list(channel_names)

        primary_sig = signals[0]
        axis_anno = ContDescAnno(
            name=axis_obj.name,
            unit=axis_obj.unit,
            limit=(float(axis_values.min()), float(axis_values.max())),
            margin=(0, 1),
        )
        value_anno = ContDescAnno(
            name=primary_sig.value_annotation.name,
            unit=primary_sig.value_annotation.unit,
            limit=(
                float(primary_sig.data.iloc[:, 1].min()),
                float(primary_sig.data.iloc[:, 1].max()),
            ),
            margin=(0, 1),
        )

        scan = cls(
            signals=signals,
            description_annotations=[axis_anno, value_anno],
            visible_signal_names=visible,
            name=name,
            metadata=shared_meta,
            misc=dict(parsed.misc),
            logs=list(parsed.logs),
            guid=parsed.guid,
            timestamp=parsed.creation_timestamp or parsed.file_timestamp,
            axes_info=list(parsed.axes),
        )
        scan.set_default_annotations()
        return scan

    @classmethod
    def from_dsx(
        cls,
        path: str | Path,
        *,
        name: str | None = None,
        attach_se: bool = True,
        default_visible: Sequence[str] | None = None,
        slice_index: tuple[int, ...] | None = None,
        primary_axis: int = -1,
    ) -> "ChirascanScan":
        """Read a Chirascan ``.dsx`` file into a :class:`ChirascanScan`."""
        file_path = Path(path)
        parsed = parse_dsx(file_path)
        scan_name = name if name is not None else file_path.stem
        scan = cls.from_parsed(
            parsed,
            name=scan_name,
            attach_se=attach_se,
            default_visible=default_visible,
            slice_index=slice_index,
            primary_axis=primary_axis,
        )
        scan.metadata["source_path"] = str(file_path)
        return scan

    @classmethod
    def read_dsx(
        cls,
        path: str | Path,
        *,
        name: str | None = None,
        attach_se: bool = True,
        default_visible: Sequence[str] | None = None,
        slice_index: tuple[int, ...] | None = None,
        primary_axis: int = -1,
    ) -> "ChirascanScan":
        """Alias for :meth:`from_dsx`."""
        return cls.from_dsx(
            path,
            name=name,
            attach_se=attach_se,
            default_visible=default_visible,
            slice_index=slice_index,
            primary_axis=primary_axis,
        )

    @classmethod
    def from_file(
        cls,
        path: str | Path,
        *,
        name: str | None = None,
        attach_se: bool = True,
        default_visible: Sequence[str] | None = None,
        slice_index: tuple[int, ...] | None = None,
        primary_axis: int = -1,
    ) -> "ChirascanScan":
        """Read a Chirascan data file (currently ``.dsx``)."""
        file_path = Path(path)
        if file_path.suffix.lower() != ".dsx":
            raise ValueError(
                f"Unsupported Chirascan file extension {file_path.suffix!r} for "
                f"{file_path}; expected '.dsx'."
            )
        return cls.from_dsx(
            file_path,
            name=name,
            attach_se=attach_se,
            default_visible=default_visible,
            slice_index=slice_index,
            primary_axis=primary_axis,
        )

    # ------------------------------------------------------------------
    # Channel and metadata convenience properties
    # ------------------------------------------------------------------

    @property
    def channels(self) -> list[str]:
        """Ordered list of all channel names in the scan."""
        return list(self.signal_names)

    @property
    def wavelengths(self) -> np.ndarray:
        """Ascending 1D independent-axis coordinates (wavelength in nm)."""
        return np.asarray(self.signals[0].axis, dtype=float)

    @property
    def cd(self) -> CDSpectrum:
        """Primary Circular Dichroism channel (:class:`CDSpectrum`)."""
        return self["CircularDichroism"]

    @property
    def hv(self) -> Spectrum:
        """Detector High Voltage (HV) channel."""
        return self["HV"]

    @property
    def absorbance(self) -> AbsorbSpec:
        """Simultaneous UV Absorbance channel."""
        return self["Absorbance"]

    @property
    def se(self) -> Spectrum:
        """Per-point Circular Dichroism Standard Error channel."""
        return self["SE"]

    @property
    def temperature(self) -> Spectrum:
        """Sample temperature channel."""
        return self["Temperature"]

    @property
    def pathlength_mm(self) -> float | None:
        return self.metadata.get("pathlength_mm")

    @property
    def concentration_m(self) -> float | None:
        return self.metadata.get("concentration_m")

    @property
    def temperature_c(self) -> float | None:
        return self.metadata.get("temperature_c")

    @property
    def time_per_point_s(self) -> float | None:
        return self.metadata.get("time_per_point_s")

    @property
    def bandwidth_nm(self) -> float | None:
        return self.metadata.get("bandwidth_nm")

    # ------------------------------------------------------------------
    # Export and plotting
    # ------------------------------------------------------------------

    def to_dataframe(self) -> pd.DataFrame:
        """Return a tidy DataFrame with the ascending axis and all channels."""
        axis_label = self.axis_annotation.label
        columns: dict[str, np.ndarray] = {axis_label: self.wavelengths}
        for sig in self.signals:
            columns[sig.name] = np.asarray(sig.data.iloc[:, 1], dtype=float)
        return pd.DataFrame(columns)

    def plot(self, **kwargs):
        """Plot the scan.

        Defaults to ``mode=2`` with a single column (``col=1``) so CD and HV
        (or any other selected channels) stack vertically along the shared
        wavelength axis.  Pass ``mode=0``, ``mode=1``, or explicit ``row``/``col``
        to override.
        """
        mode = kwargs.get("mode", self.plot_args.mode)
        if mode == 2 and "row" not in kwargs and "col" not in kwargs:
            kwargs["col"] = 1
        return super().plot(**kwargs)


def read_dsx(
    path: str | Path,
    *,
    name: str | None = None,
    attach_se: bool = True,
    default_visible: Sequence[str] | None = None,
    slice_index: tuple[int, ...] | None = None,
    primary_axis: int = -1,
) -> ChirascanScan:
    """Read a single Chirascan ``.dsx`` file into a :class:`ChirascanScan`."""
    return ChirascanScan.from_dsx(
        path,
        name=name,
        attach_se=attach_se,
        default_visible=default_visible,
        slice_index=slice_index,
        primary_axis=primary_axis,
    )


def read_file(
    path: str | Path,
    *,
    name: str | None = None,
    attach_se: bool = True,
    default_visible: Sequence[str] | None = None,
    slice_index: tuple[int, ...] | None = None,
    primary_axis: int = -1,
) -> ChirascanScan:
    """Read a Chirascan file (``.dsx``) into a :class:`ChirascanScan`."""
    return ChirascanScan.from_file(
        path,
        name=name,
        attach_se=attach_se,
        default_visible=default_visible,
        slice_index=slice_index,
        primary_axis=primary_axis,
    )


def load_cd_collection(
    source: str | Path | Sequence[str | Path],
    *,
    pattern: str = "*.dsx",
    channel: str = "CircularDichroism",
    name: str | None = None,
    attach_se: bool = True,
) -> CDSpectrumCollection | SpectrumCollection:
    """Load multiple Chirascan ``.dsx`` scans into a single-channel collection.

    Parameters
    ----------
    source : str | Path | Sequence[str | Path]
        Either a directory path (scanned with ``pattern``) or an explicit
        sequence of ``.dsx`` file paths.
    pattern : str, default="*.dsx"
        Glob pattern used when ``source`` is a directory.
    channel : str, default="CircularDichroism"
        Channel extracted from each scan.  Returns a
        :class:`CDSpectrumCollection` when ``channel == "CircularDichroism"``
        and a :class:`SpectrumCollection` otherwise.
    name : str, optional
        Collection name.  Defaults to the folder name or ``"Chirascan CD"``.
    attach_se : bool, default=True
        Attach ``SE`` as ``value_std`` on the ``CircularDichroism`` channel.
    """
    if isinstance(source, (str, Path)):
        folder = Path(source)
        if not folder.is_dir():
            raise FileNotFoundError(f"Directory does not exist: {folder}")
        paths = sorted(folder.glob(pattern))
        col_name = name if name is not None else folder.name
    else:
        paths = [Path(p) for p in source]
        col_name = name if name is not None else "Chirascan CD"

    if not paths:
        raise ValueError(f"No Chirascan .dsx files found for {source!r}")

    extracted: list[ContinuousSignal1D] = []
    signal_names: list[str] = []
    for file_path in paths:
        scan = ChirascanScan.from_dsx(file_path, attach_se=attach_se)
        sig = scan[channel]
        extracted.append(sig)
        signal_names.append(file_path.stem)

    collection_cls: type[SpectrumCollection] = (
        CDSpectrumCollection
        if channel.lower() == "circulardichroism"
        else SpectrumCollection
    )
    collection = collection_cls.from_similar_signals(
        extracted,
        name=col_name,
        signal_names=signal_names,
    )
    collection.set_default_annotations()
    return collection


__all__ = [
    "ChirascanScan",
    "ChirascanScanPlotArgs",
    "load_cd_collection",
    "read_dsx",
    "read_file",
]
