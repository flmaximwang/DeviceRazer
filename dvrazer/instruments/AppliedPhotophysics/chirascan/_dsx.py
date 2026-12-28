"""Low-level pure-Python parser for Applied Photophysics ``ProBinaryX`` ``.dsx`` files.

Reverse-engineered from Chirascan ``ProBinaryX`` binary datastores.  The file
is a byte-packed little-endian stream with the following layout:

1. Header C-string: ``"ProBinaryX\\n<ctime timestamp>\\0"``
2. Header flag bytes: 2 bytes (observed ``00 01``)
3. GUID C-string: ``"{XXXXXXXX-XXXX-XXXX-XXXX-XXXXXXXXXXXX}\\0"``
4. Creation timestamp C-string: ``"<ctime timestamp>\\n\\0"``
5. Pre-metadata header block (33 bytes in standard 1D scans, containing flags
   and the scan start/stop floats)
6. Metadata section: ``uint32 n_meta`` followed by ``n_meta`` C-strings
   (``"#Key: Value"``)
7. Misc section: ``uint32 n_misc`` followed by ``n_misc`` C-strings
   (``"Misc_Key:Value"``)
8. Channel definitions: ``uint32 n_channels`` followed by ``n_channels``
   C-strings (e.g. ``"CircularDichroism -autopm -mdeg ..."``, ``"HV"``, ...)
9. Axis definitions: ``uint32 n_axes`` followed by ``n_axes`` records of
   ``(axis_spec: cstr, n_pts: uint32, coords: float32[n_pts])``
10. Data payload: ``uint32 n_bytes`` (``n_channels * prod(axis_lengths) * 4``)
    followed by ``float32`` values in C-order ``(n_channels, *axis_lengths)``
11. Audit log section: ``uint32 n_logs`` followed by ``n_logs`` entries of
    ``(flag: uint8, title: cstr, message: cstr, tm: int32[9], user: cstr)``
12. Trailing 4-byte binary footer (checksum/digest).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import math
from pathlib import Path
import re
import struct

import numpy as np

DSX_MAGIC_PREFIX: bytes = b"ProBinaryX\n"
_STANDARD_PRE_METADATA_LEN: int = 33
_MAX_PRE_METADATA_SCAN: int = 512

_DEFAULT_CHANNEL_UNITS: dict[str, str] = {
    "circulardichroism": "mdeg",
    "hv": "V",
    "voltage": "V",
    "absorbance": "",
    "count": "",
    "se": "mdeg",
    "temperature": "°C",
    "fluorescence": "a.u.",
    "ord": "mdeg",
}

_DEFAULT_AXIS_UNITS: dict[str, str] = {
    "wavelength": "nm",
    "temperature": "°C",
    "time": "s",
    "repeats": "",
    "repeat": "",
}

_UNIT_SCALE_M: dict[str, float] = {
    "m": 1.0,
    "mm": 1e-3,
    "um": 1e-6,
    "µm": 1e-6,
    "μm": 1e-6,
    "nm": 1e-9,
}

_UNIT_SCALE_MM: dict[str, float] = {
    "mm": 1.0,
    "cm": 10.0,
    "m": 1000.0,
    "um": 1e-3,
    "µm": 1e-3,
    "μm": 1e-3,
}

_UNIT_SCALE_S: dict[str, float] = {
    "s": 1.0,
    "sec": 1.0,
    "ms": 1e-3,
    "min": 60.0,
}

_NUMBER_WITH_UNIT_RE = re.compile(
    r"^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*([^\s]*)"
)


@dataclass(frozen=True)
class DSXChannel:
    """Parsed channel descriptor from a ``.dsx`` file."""

    raw_spec: str
    name: str
    flags: dict[str, str | bool] = field(default_factory=dict)
    unit: str = ""


@dataclass(frozen=True)
class DSXAxis:
    """Parsed axis (independent dimension) from a ``.dsx`` file."""

    raw_spec: str
    name: str
    values: np.ndarray
    flags: dict[str, str | bool] = field(default_factory=dict)
    unit: str = ""


@dataclass(frozen=True)
class DSXLogEntry:
    """Audit/history log record stored after the data payload."""

    flag: int
    title: str
    message: str
    timestamp: datetime | None
    raw_tm: tuple[int, ...]
    user: str


@dataclass
class ParsedDSX:
    """Complete decoded representation of a Chirascan ``.dsx`` file."""

    file_timestamp: str
    guid: str
    creation_timestamp: str
    header_flags: bytes
    pre_metadata: bytes
    metadata_lines: list[str]
    metadata: dict[str, str]
    misc: dict[str, str]
    channels: list[DSXChannel]
    axes: list[DSXAxis]
    data: np.ndarray
    logs: list[DSXLogEntry] = field(default_factory=list)
    trailer: bytes = b""

    @property
    def channel_names(self) -> list[str]:
        return [ch.name for ch in self.channels]

    @property
    def axis_names(self) -> list[str]:
        return [ax.name for ax in self.axes]

    @property
    def shape(self) -> tuple[int, ...]:
        return tuple(self.data.shape)


def _parse_spec_tokens(raw_spec: str) -> tuple[str, dict[str, str | bool]]:
    """Split a ProBinaryX descriptor like ``'Wavelength -en 1.0 -iter'``."""
    tokens = raw_spec.strip().split()
    if not tokens:
        return "", {}
    name = tokens[0]
    flags: dict[str, str | bool] = {}
    idx = 1
    while idx < len(tokens):
        tok = tokens[idx]
        if tok.startswith("-"):
            key = tok.lstrip("-")
            if idx + 1 < len(tokens) and not tokens[idx + 1].startswith("-"):
                flags[key] = tokens[idx + 1]
                idx += 2
            else:
                flags[key] = True
                idx += 1
        else:
            idx += 1
    return name, flags


def _infer_channel_unit(name: str, flags: dict[str, str | bool], cd_unit: str = "mdeg") -> str:
    lower = name.lower()
    if lower == "circulardichroism":
        if "mdeg" in flags:
            return "mdeg"
        if "deg" in flags:
            return "deg"
        if "deltaa" in flags or "da" in flags:
            return "ΔA"
        return "mdeg"
    if lower == "se":
        return cd_unit
    return _DEFAULT_CHANNEL_UNITS.get(lower, "")


def _infer_axis_unit(name: str) -> str:
    return _DEFAULT_AXIS_UNITS.get(name.lower(), "")


def parse_quantity(text: str | None, unit_scales: dict[str, float]) -> float | None:
    """Extract a numeric quantity from strings like ``'10 mm'`` or ``'24.61 C'``."""
    if not text:
        return None
    match = _NUMBER_WITH_UNIT_RE.match(text)
    if not match:
        return None
    value = float(match.group(1))
    unit = match.group(2).strip().lower()
    if not unit:
        return value
    scale = unit_scales.get(unit)
    if scale is None:
        return value
    return value * scale


def parse_pathlength_mm(metadata: dict[str, str]) -> float | None:
    return parse_quantity(metadata.get("Pathlength"), _UNIT_SCALE_MM)


def parse_concentration_m(metadata: dict[str, str]) -> float | None:
    return parse_quantity(metadata.get("Concentration"), _UNIT_SCALE_M)


def parse_time_per_point_s(metadata: dict[str, str]) -> float | None:
    return parse_quantity(metadata.get("Time per point"), _UNIT_SCALE_S)


def parse_temperature_c(metadata: dict[str, str]) -> float | None:
    return parse_quantity(metadata.get("Temperature"), {"c": 1.0, "°c": 1.0})


def parse_bandwidth_nm(axes: list[DSXAxis]) -> float | None:
    for axis in axes:
        if axis.name.lower() == "wavelength":
            for key in ("en", "ex", "bw"):
                raw = axis.flags.get(key)
                if isinstance(raw, str):
                    try:
                        return float(raw)
                    except ValueError:
                        pass
    return None


class _BinaryReader:
    """Bounds-checked little-endian stream reader for ProBinaryX payloads."""

    def __init__(self, buf: bytes, pos: int = 0) -> None:
        self.buf = buf
        self.pos = pos

    @property
    def remaining(self) -> int:
        return len(self.buf) - self.pos

    def read_bytes(self, n: int) -> bytes:
        if n < 0 or self.pos + n > len(self.buf):
            raise ValueError(
                f"Unexpected EOF while reading {n} bytes at offset 0x{self.pos:x}"
            )
        out = self.buf[self.pos : self.pos + n]
        self.pos += n
        return out

    def read_u8(self) -> int:
        return self.read_bytes(1)[0]

    def read_u32(self) -> int:
        val = struct.unpack_from("<I", self.buf, self.pos)[0] if self.remaining >= 4 else None
        if val is None:
            raise ValueError(f"Unexpected EOF while reading uint32 at offset 0x{self.pos:x}")
        self.pos += 4
        return val

    def read_i32(self) -> int:
        if self.remaining < 4:
            raise ValueError(f"Unexpected EOF while reading int32 at offset 0x{self.pos:x}")
        val = struct.unpack_from("<i", self.buf, self.pos)[0]
        self.pos += 4
        return val

    def read_cstr(self, max_len: int = 4096) -> str:
        end = self.buf.find(b"\x00", self.pos)
        if end == -1:
            raise ValueError(f"Unterminated C-string at offset 0x{self.pos:x}")
        if end - self.pos > max_len:
            raise ValueError(f"C-string exceeds maximum length ({max_len}) at offset 0x{self.pos:x}")
        raw = self.buf[self.pos : end]
        self.pos = end + 1
        return raw.decode("latin1")

    def read_f32_array(self, count: int) -> np.ndarray:
        nbytes = count * 4
        chunk = self.read_bytes(nbytes)
        return np.frombuffer(chunk, dtype="<f4").astype(np.float64, copy=True)


def _decode_tm(ints: tuple[int, ...]) -> datetime | None:
    if len(ints) < 6:
        return None
    year, mon, mday, hour, minute, second = ints[:6]
    try:
        return datetime(year + 1900, mon + 1, mday, hour, minute, second)
    except ValueError:
        return None


def _parse_body_from(
    buf: bytes,
    meta_offset: int,
    *,
    file_timestamp: str,
    guid: str,
    creation_timestamp: str,
    header_flags: bytes,
    pre_metadata: bytes,
) -> ParsedDSX:
    """Parse everything starting at ``n_meta`` (offset ``meta_offset``)."""
    reader = _BinaryReader(buf, meta_offset)

    n_meta = reader.read_u32()
    if n_meta > 1000:
        raise ValueError(f"Implausible metadata count {n_meta} at 0x{meta_offset:x}")
    metadata_lines = [reader.read_cstr() for _ in range(n_meta)]

    metadata: dict[str, str] = {}
    for line in metadata_lines:
        cleaned = line.lstrip("#").strip()
        if ":" in cleaned:
            key, _, value = cleaned.partition(":")
            metadata[key.strip()] = value.strip()
        elif cleaned:
            metadata[cleaned] = ""

    n_misc = reader.read_u32()
    if n_misc > 1000:
        raise ValueError(f"Implausible misc count {n_misc} at 0x{reader.pos:x}")
    misc_lines = [reader.read_cstr() for _ in range(n_misc)]
    misc: dict[str, str] = {}
    for line in misc_lines:
        if ":" in line:
            key, _, value = line.partition(":")
            misc[key.strip()] = value.strip()
        elif line.strip():
            misc[line.strip()] = ""

    n_channels = reader.read_u32()
    if n_channels == 0 or n_channels > 256:
        raise ValueError(f"Implausible channel count {n_channels} at 0x{reader.pos:x}")
    raw_channels = [reader.read_cstr() for _ in range(n_channels)]

    # Determine CD unit first so an accompanying SE channel inherits the same unit.
    cd_unit = "mdeg"
    parsed_channel_tokens = [_parse_spec_tokens(spec) for spec in raw_channels]
    for name, flags in parsed_channel_tokens:
        if name.lower() == "circulardichroism":
            cd_unit = _infer_channel_unit(name, flags)
            break

    channels = [
        DSXChannel(
            raw_spec=raw_spec,
            name=name,
            flags=flags,
            unit=_infer_channel_unit(name, flags, cd_unit=cd_unit),
        )
        for raw_spec, (name, flags) in zip(raw_channels, parsed_channel_tokens)
    ]

    n_axes = reader.read_u32()
    if n_axes == 0 or n_axes > 16:
        raise ValueError(f"Implausible axis count {n_axes} at 0x{reader.pos:x}")
    axes: list[DSXAxis] = []
    for _ in range(n_axes):
        raw_axis = reader.read_cstr()
        ax_name, ax_flags = _parse_spec_tokens(raw_axis)
        n_pts = reader.read_u32()
        if n_pts == 0 or n_pts > 10_000_000:
            raise ValueError(f"Implausible axis point count {n_pts} for {ax_name!r}")
        coords = reader.read_f32_array(n_pts)
        axes.append(
            DSXAxis(
                raw_spec=raw_axis,
                name=ax_name,
                values=coords,
                flags=ax_flags,
                unit=_infer_axis_unit(ax_name),
            )
        )

    axis_shape = tuple(len(ax.values) for ax in axes)
    expected_floats = n_channels * math.prod(axis_shape)
    expected_nbytes = expected_floats * 4

    data_nbytes = reader.read_u32()
    if data_nbytes != expected_nbytes:
        raise ValueError(
            f"Data block size mismatch: header declares {data_nbytes} bytes, "
            f"expected {expected_nbytes} ({n_channels} channels x {axis_shape} x 4)"
        )
    flat_data = reader.read_f32_array(expected_floats)
    data = flat_data.reshape((n_channels, *axis_shape))

    logs: list[DSXLogEntry] = []
    trailer = b""
    if reader.remaining >= 4:
        n_logs = reader.read_u32()
        if n_logs > 10_000:
            raise ValueError(f"Implausible log entry count {n_logs}")
        for _ in range(n_logs):
            flag = reader.read_u8()
            title = reader.read_cstr()
            message = reader.read_cstr()
            raw_tm = tuple(reader.read_i32() for _ in range(9))
            user = reader.read_cstr()
            logs.append(
                DSXLogEntry(
                    flag=flag,
                    title=title,
                    message=message,
                    timestamp=_decode_tm(raw_tm),
                    raw_tm=raw_tm,
                    user=user,
                )
            )
        trailer = reader.read_bytes(reader.remaining)

    return ParsedDSX(
        file_timestamp=file_timestamp,
        guid=guid,
        creation_timestamp=creation_timestamp,
        header_flags=header_flags,
        pre_metadata=pre_metadata,
        metadata_lines=metadata_lines,
        metadata=metadata,
        misc=misc,
        channels=channels,
        axes=axes,
        data=data,
        logs=logs,
        trailer=trailer,
    )


def parse_dsx_bytes(raw: bytes) -> ParsedDSX:
    """Parse raw bytes of an Applied Photophysics ``ProBinaryX`` ``.dsx`` file."""
    if not raw.startswith(DSX_MAGIC_PREFIX):
        raise ValueError(
            f"Not a Chirascan ProBinaryX .dsx file (expected header starting with "
            f"{DSX_MAGIC_PREFIX!r}, got {raw[:16]!r})"
        )

    reader = _BinaryReader(raw, 0)
    header1 = reader.read_cstr()
    _, _, file_timestamp = header1.partition("\n")
    file_timestamp = file_timestamp.strip()

    header_flags = reader.read_bytes(2)
    guid = reader.read_cstr()
    creation_timestamp = reader.read_cstr().strip()

    after_ts_pos = reader.pos
    standard_meta_offset = after_ts_pos + _STANDARD_PRE_METADATA_LEN

    # 1. Fast path: exact standard 33-byte pre-metadata block.
    if standard_meta_offset + 4 <= len(raw):
        try:
            return _parse_body_from(
                raw,
                standard_meta_offset,
                file_timestamp=file_timestamp,
                guid=guid,
                creation_timestamp=creation_timestamp,
                header_flags=header_flags,
                pre_metadata=raw[after_ts_pos:standard_meta_offset],
            )
        except ValueError as strict_exc:
            first_error = strict_exc
    else:
        first_error = ValueError("File is truncated inside the pre-metadata header")

    # 2. Resilient fallback: locate ``n_meta`` right before a ``"#..."`` metadata
    #    sequence in case a variant file stores extra strings in the header.
    search_end = min(len(raw) - 4, after_ts_pos + _MAX_PRE_METADATA_SCAN)
    idx = raw.find(b"#", after_ts_pos, search_end)
    while idx != -1:
        candidate = idx - 4
        if candidate >= after_ts_pos:
            try:
                return _parse_body_from(
                    raw,
                    candidate,
                    file_timestamp=file_timestamp,
                    guid=guid,
                    creation_timestamp=creation_timestamp,
                    header_flags=header_flags,
                    pre_metadata=raw[after_ts_pos:candidate],
                )
            except ValueError:
                pass
        idx = raw.find(b"#", idx + 1, search_end)

    raise ValueError(f"Failed to parse Chirascan .dsx payload: {first_error}") from first_error


def parse_dsx(path: str | Path) -> ParsedDSX:
    """Read and parse a Chirascan ``.dsx`` file from disk."""
    file_path = Path(path)
    return parse_dsx_bytes(file_path.read_bytes())


__all__ = [
    "DSX_MAGIC_PREFIX",
    "DSXAxis",
    "DSXChannel",
    "DSXLogEntry",
    "ParsedDSX",
    "parse_bandwidth_nm",
    "parse_concentration_m",
    "parse_dsx",
    "parse_dsx_bytes",
    "parse_pathlength_mm",
    "parse_quantity",
    "parse_temperature_c",
    "parse_time_per_point_s",
]
