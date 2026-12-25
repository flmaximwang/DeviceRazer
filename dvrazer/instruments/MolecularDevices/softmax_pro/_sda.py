"""Generic parser for SoftMax Pro ``.sda`` native binary files.

SoftMax Pro stores experiments in a recursive tagged-record binary format
(``Binary File``).  This module is a standalone, dependency-light
(``numpy`` only) reader that:

1. parses the low-level record stream into :class:`SdaNode` trees
   (:func:`parse_sda_binary`),
2. converts the SoftMax Pro section containers into typed intermediate
   dataclasses (:class:`ParsedSdaCuvetteSet`, :class:`ParsedSdaGroup`,
   :class:`ParsedSdaNote`, ...), and
3. dispatches each section through the extensible
   :data:`SECTION_PARSERS` registry (keyed by SoftMax Pro section class
   name) so future sections (e.g. Microplate sections) can plug in without
   changing the container parser.

The typed dataclasses are pure Python + ``numpy`` and are intentionally
decoupled from ``dvrazer`` signal classes: the ``SoftMaxPro_CuvetteSet`` /
``SoftMaxPro_Group`` / ``SoftMaxPro_Project`` domain layer is built on top
of these in the rest of the ``softmax_pro`` package.

Container format reference
--------------------------

Every binary stream (the top-level ``.sda`` file and embedded blobs such as
``Document`` / ``ReaderSettings``) starts with:

1. a 7-bit length-prefixed UTF-8 string ``"Binary File"`` (``0x0b`` + 11
   ASCII bytes), then
2. a ``uint32`` little-endian format version (``1``), then
3. a sequence of tagged records until the stream end.

Each record starts with a 4-byte little-endian ``uint32`` tag:

========  ===========  =============================================================
Tag       Type         Payload
========  ===========  =============================================================
``0x0400`` ``str``     ``name: str7``, ``value: str7``
``0x0800`` ``f64``     ``name: str7``, ``float64 LE``
``0x0c00`` ``i32``     ``name: str7``, ``int32 LE``
``0x1000`` ``bytes``   ``name: str7``, ``uint64 LE len``, raw bytes
``0x1400`` ``container`` ``uint64 LE total_length`` (inclusive of the tag and
                        length field), ``name: str7``, ``uint32 LE version``,
                        children until ``record_start + total_length``
``0x1800`` ``i64``     ``name: str7``, ``int64 LE``
``0x1c00`` ``f32``     ``name: str7``, ``float32 LE``
``0x2000`` ``bool``    ``name: str7``, ``uint8 != 0``
``0x2400`` ``u8``      ``name: str7``, ``uint8``
``0x2800`` ``i16``     ``name: str7``, ``int16 LE``
========  ===========  =============================================================

``str7`` is a .NET ``BinaryReader.ReadString()`` UTF-8 string preceded by an
unsigned LEB128 (7-bit encoded) byte length.

A ``bytes`` record whose payload is longer than 12 bytes and starts with
``0x0b "Binary File"`` is a nested ``Binary File`` stream and is parsed
recursively into a :class:`SdaStream` stored as the node's ``value``.
"""

from __future__ import annotations

import struct
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import numpy as np

__all__ = [
    "SdaNode",
    "SdaStream",
    "ParsedSdaCuvetteMeta",
    "ParsedSdaTemplateAssignment",
    "ParsedSdaCuvetteSet",
    "ParsedSdaGroupColumn",
    "ParsedSdaGroup",
    "ParsedSdaNote",
    "ParsedSdaExperiment",
    "ParsedSdaDocument",
    "SECTION_PARSERS",
    "parse_sda_binary",
    "parse_sda_embedded",
    "is_binary_file",
    "parse_sda_bytes",
    "parse_sda_file",
]

# ---------------------------------------------------------------------------
# Low-level record tags
# ---------------------------------------------------------------------------

TAG_STR = 0x0400
TAG_F64 = 0x0800
TAG_I32 = 0x0C00
TAG_BYTES = 0x1000
TAG_CONTAINER = 0x1400
TAG_I64 = 0x1800
TAG_F32 = 0x1C00
TAG_BOOL = 0x2000
TAG_U8 = 0x2400
TAG_I16 = 0x2800

#: Fixed payload size for the scalar record types (name length excluded).
_FIXED_PAYLOAD_SIZE = {
    TAG_F64: 8,
    TAG_I32: 4,
    TAG_I64: 8,
    TAG_F32: 4,
    TAG_BOOL: 1,
    TAG_U8: 1,
    TAG_I16: 2,
}

_BINARY_FILE_HEADER = "Binary File"
_BINARY_FILE_HEADER_BYTES = b"Binary File"

#: SoftMax Pro section class names handled by the built-in parsers.
CUVETTE_SET_SECTION = "SoftMaxPro.DataPersistence.SerializableCuvetteSetSectionData"
GROUP_SECTION = "SoftMaxPro.DataPersistence.SerializableGroupSectionData"
NOTE_SECTION = "SoftMaxPro.DataPersistence.SerializableNoteSectionData"


# ---------------------------------------------------------------------------
# Low-level node / stream model
# ---------------------------------------------------------------------------


@dataclass
class SdaNode:
    """One tagged record of a SoftMax Pro ``Binary File`` stream.

    Attributes
    ----------
    kind : str
        Record type name: ``"str"``, ``"f64"``, ``"i32"``, ``"bytes"``,
        ``"container"``, ``"i64"``, ``"f32"``, ``"bool"``, ``"u8"`` or
        ``"i16"``.
    name : str
        Record field name (may be ``""`` for positional values).
    value : Any
        Decoded payload.  For ``"container"`` it is a list of :class:`SdaNode`
        children; for ``"bytes"`` it is ``bytes`` *unless* the payload is a
        nested ``Binary File`` stream, in which case it is an :class:`SdaStream`
        (use :meth:`is_embedded_stream` to test).
    version : int | None
        Container format version (``uint32``) for ``"container"`` records,
        otherwise ``None``.
    """

    kind: str
    name: str
    value: Any
    version: int | None = None

    def is_embedded_stream(self) -> bool:
        """Return ``True`` when this is a ``bytes`` node holding a nested stream."""
        return self.kind == "bytes" and isinstance(self.value, SdaStream)


@dataclass
class SdaStream:
    """A parsed ``Binary File`` stream: format version plus top-level records."""

    version: int
    nodes: list[SdaNode] = field(default_factory=list)

    def find(self, name: str) -> SdaNode | None:
        """Return the first top-level node called *name*, or ``None``."""
        for node in self.nodes:
            if node.name == name:
                return node
        return None

    def find_value(self, name: str, default: Any = None) -> Any:
        """Return the value of the first top-level node called *name*."""
        node = self.find(name)
        return default if node is None else node.value

    @property
    def containers(self) -> list[SdaNode]:
        """Top-level container nodes only."""
        return [node for node in self.nodes if node.kind == "container"]

    def __len__(self) -> int:
        return len(self.nodes)


# ---------------------------------------------------------------------------
# Low-level binary parser
# ---------------------------------------------------------------------------


def _read_str7(buf: memoryview, pos: int, end: int) -> tuple[str, int]:
    """Read a 7-bit length-prefixed UTF-8 string (``BinaryReader.ReadString``)."""
    length = 0
    shift = 0
    while True:
        if pos >= end:
            raise ValueError("truncated stream while reading 7-bit string length")
        byte = buf[pos]
        pos += 1
        length |= (byte & 0x7F) << shift
        if not byte & 0x80:
            break
        shift += 7
        if shift > 35:
            raise ValueError("invalid 7-bit string length (too many continuation bytes)")
    stop = pos + length
    if stop > end:
        raise ValueError(
            f"truncated stream: 7-bit string promises {length} bytes at offset "
            f"{pos}, only {end - pos} available"
        )
    try:
        text = bytes(buf[pos:stop]).decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"invalid UTF-8 in 7-bit string at offset {pos}: {exc}") from exc
    return text, stop


def _is_binary_file_payload(raw: bytes | bytearray | memoryview) -> bool:
    """Return ``True`` when *raw* starts with the ``Binary File`` magic header."""
    if len(raw) <= 12:
        return False
    return raw[0] == len(_BINARY_FILE_HEADER_BYTES) and bytes(raw[1:12]) == _BINARY_FILE_HEADER_BYTES


def is_binary_file(raw: bytes | bytearray | memoryview) -> bool:
    """Public alias for the nested ``Binary File`` magic check."""
    return _is_binary_file_payload(raw)


def _unpack(fmt: str, buf: memoryview, pos: int, end: int, what: str) -> tuple[Any, int]:
    size = struct.calcsize(fmt)
    if pos + size > end:
        raise ValueError(
            f"truncated stream while reading {what} at offset {pos}: "
            f"need {size} bytes, only {end - pos} available"
        )
    return struct.unpack_from(fmt, buf, pos)[0], pos + size


def _parse_records(buf: memoryview, pos: int, end: int) -> tuple[list[SdaNode], int]:
    """Parse tagged records from *pos* until *end* (exclusive)."""
    nodes: list[SdaNode] = []
    while pos < end:
        if end - pos < 4:
            raise ValueError(
                f"truncated stream: {end - pos} trailing byte(s) at offset {pos} "
                "cannot form a record tag"
            )
        record_start = pos
        tag = struct.unpack_from("<I", buf, pos)[0]
        pos += 4

        if tag == TAG_CONTAINER:
            total_length, pos = _unpack("<Q", buf, pos, end, "container length")
            if total_length < 16:
                raise ValueError(
                    f"invalid container length {total_length} at offset "
                    f"{record_start} (minimum is 16 bytes)"
                )
            target = record_start + total_length
            if target > end:
                raise ValueError(
                    f"invalid container length {total_length} at offset "
                    f"{record_start}: record ends at {target}, past stream end {end}"
                )
            name, pos = _read_str7(buf, pos, target)
            version, pos = _unpack("<I", buf, pos, target, "container version")
            children, pos = _parse_records(buf, pos, target)
            if pos != target:
                raise ValueError(
                    f"container {name!r} at offset {record_start} did not align "
                    f"to its declared end ({pos} != {target})"
                )
            nodes.append(SdaNode("container", name, children, version))
            continue

        if tag == TAG_BYTES:
            name, pos = _read_str7(buf, pos, end)
            length, pos = _unpack("<Q", buf, pos, end, "bytes length")
            stop = pos + length
            if stop > end:
                raise ValueError(
                    f"truncated stream: bytes record {name!r} at offset "
                    f"{record_start} promises {length} bytes, only {end - pos} "
                    "available"
                )
            raw = bytes(buf[pos:stop])
            pos = stop
            if _is_binary_file_payload(raw):
                nodes.append(SdaNode("bytes", name, parse_sda_binary(raw)))
            else:
                nodes.append(SdaNode("bytes", name, raw))
            continue

        if tag == TAG_STR:
            name, pos = _read_str7(buf, pos, end)
            value, pos = _read_str7(buf, pos, end)
            nodes.append(SdaNode("str", name, value))
            continue

        fixed = _FIXED_PAYLOAD_SIZE.get(tag)
        if fixed is not None:
            name, pos = _read_str7(buf, pos, end)
            if tag == TAG_F64:
                value, pos = _unpack("<d", buf, pos, end, "float64")
                nodes.append(SdaNode("f64", name, value))
            elif tag == TAG_F32:
                value, pos = _unpack("<f", buf, pos, end, "float32")
                nodes.append(SdaNode("f32", name, value))
            elif tag == TAG_I32:
                value, pos = _unpack("<i", buf, pos, end, "int32")
                nodes.append(SdaNode("i32", name, value))
            elif tag == TAG_I64:
                value, pos = _unpack("<q", buf, pos, end, "int64")
                nodes.append(SdaNode("i64", name, value))
            elif tag == TAG_I16:
                value, pos = _unpack("<h", buf, pos, end, "int16")
                nodes.append(SdaNode("i16", name, value))
            elif tag == TAG_BOOL:
                value, pos = _unpack("<B", buf, pos, end, "bool")
                nodes.append(SdaNode("bool", name, bool(value)))
            else:  # TAG_U8
                value, pos = _unpack("<B", buf, pos, end, "uint8")
                nodes.append(SdaNode("u8", name, value))
            continue

        raise ValueError(
            f"unknown record tag {tag:#010x} at offset {record_start}"
        )
    return nodes, pos


def parse_sda_binary(
    buf: bytes | bytearray | memoryview,
) -> SdaStream:
    """Parse a complete SoftMax Pro ``Binary File`` stream.

    Validates the ``Binary File`` magic header and the ``uint32 LE`` format
    version, then parses all tagged records up to the exact end of *buf*.
    Nested ``Binary File`` byte payloads are parsed recursively into
    :class:`SdaStream` values.

    Raises
    ------
    ValueError
        On bad magic, truncated stream, invalid container length or an
        unknown record tag.
    """
    view = memoryview(buf).cast("B") if not isinstance(buf, memoryview) else buf.cast("B")
    if len(view) == 0:
        raise ValueError("empty buffer: not a SoftMax Pro binary file")
    end = len(view)
    magic, pos = _read_str7(view, 0, end)
    if magic != _BINARY_FILE_HEADER:
        raise ValueError(
            f"bad magic: expected 'Binary File', got {magic!r}"
        )
    version, pos = _unpack("<I", view, pos, end, "format version")
    nodes, pos = _parse_records(view, pos, end)
    if pos != end:
        raise ValueError(
            f"parsed {pos} bytes of a {end}-byte stream; trailing data present"
        )
    return SdaStream(version=version, nodes=nodes)


def parse_sda_embedded(raw: bytes | bytearray | memoryview) -> SdaStream:
    """Parse an embedded ``Binary File`` byte payload."""
    return parse_sda_binary(raw)


# ---------------------------------------------------------------------------
# Typed intermediate dataclasses
# ---------------------------------------------------------------------------


@dataclass
class ParsedSdaCuvetteMeta:
    """Per-cuvette descriptor stored in a CuvetteSet data container."""

    row: int
    col: int
    well: str
    read_time: str
    ref_time: str
    device_info: str
    temperature_info: str
    read_details: str


@dataclass
class ParsedSdaTemplateAssignment:
    """A template sample assignment: a sample name mapped to cuvette wells."""

    group: str
    sample: str
    wells: list[str]


@dataclass
class ParsedSdaCuvetteSet:
    """A parsed ``SerializableCuvetteSetSectionData`` section.

    ``raw_values`` and (when present) ``ref_values`` are 2D float64 arrays of
    shape ``(n_points, n_cuvettes)``.
    """

    experiment: str
    name: str
    canonical_name: str
    reader_settings_type: str
    read_type_code: int
    read_type: str
    read_mode_code: int
    read_mode: str
    wavelengths: np.ndarray
    wavelength_start: float
    wavelength_stop: float
    wavelength_step: float
    well_names: list[str]
    raw_values: np.ndarray
    ref_values: np.ndarray | None
    temperatures: np.ndarray
    cuvettes: list[ParsedSdaCuvetteMeta]
    template: list[ParsedSdaTemplateAssignment]
    device_info: str
    temperature_info: str
    read_details: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class ParsedSdaGroupColumn:
    """One column definition of a template group (name, formula, ...)."""

    column: int
    name: str
    formula_name: str
    formula: str


@dataclass
class ParsedSdaGroup:
    """A parsed ``SerializableGroupSectionData`` section plus its template definition."""

    experiment: str
    name: str
    canonical_name: str
    group_type: str
    columns: list[ParsedSdaGroupColumn]
    sample_names: list[str]
    assignments: list[tuple[str, str]]
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class ParsedSdaNote:
    """A parsed ``SerializableNoteSectionData`` section."""

    experiment: str
    name: str
    text: str


@dataclass
class ParsedSdaExperiment:
    """One experiment: its sections (cuvette sets, groups, notes)."""

    name: str
    experiment_id: str
    cuvette_sets: list[ParsedSdaCuvetteSet] = field(default_factory=list)
    groups: list[ParsedSdaGroup] = field(default_factory=list)
    notes: list[ParsedSdaNote] = field(default_factory=list)


@dataclass
class ParsedSdaDocument:
    """Top-level parsed ``.sda`` document."""

    document_name: str
    document_type: str
    document_guid: str
    original_path: str
    source_path: str | None
    experiments: list[ParsedSdaExperiment] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Small tree helpers
# ---------------------------------------------------------------------------


def _child(container: SdaNode, index: int) -> SdaNode | None:
    """Return the positional child *index* of a container node, or ``None``."""
    if container.kind != "container" or not isinstance(container.value, list):
        return None
    if 0 <= index < len(container.value):
        return container.value[index]
    return None


def _value(child: SdaNode | None, default: Any = None) -> Any:
    """Return a scalar child's value (or *default* when missing/non-scalar)."""
    if child is None:
        return default
    if child.kind == "container" or child.is_embedded_stream():
        return default
    return child.value


def _named_child(container: SdaNode, name: str) -> SdaNode | None:
    """Return the first child of *container* whose name is *name*."""
    if container.kind != "container" or not isinstance(container.value, list):
        return None
    for child in container.value:
        if child.name == name:
            return child
    return None


def _children_of(container: SdaNode | None) -> list[SdaNode]:
    """Return the children list of a container (empty when absent/non-container)."""
    if container is None or container.kind != "container":
        return []
    return container.value if isinstance(container.value, list) else []


def _as_stream(node: SdaNode | None) -> SdaStream | None:
    """Return the embedded :class:`SdaStream` of a bytes node, or ``None``."""
    if node is None:
        return None
    if node.kind == "bytes" and isinstance(node.value, SdaStream):
        return node.value
    return None


# ---------------------------------------------------------------------------
# Section parsers
# ---------------------------------------------------------------------------


def _map_well(row: int, col: int) -> str:
    """Map SoftMax Pro ``(RowIndex, ColumnIndex)`` to a cuvette well label."""
    return f"{chr(ord('A') + int(row))}{int(col) + 1}"


def _parse_template_container(template_node: SdaNode | None) -> list[ParsedSdaTemplateAssignment]:
    """Parse the CuvetteSet template assignments container (``child[17]``).

    Layout: the container's last child is the list of assignment containers;
    each assignment has ``(group, sample, <bool>, [(RowIndex, ColumnIndex), ...])``.
    """
    if template_node is None or template_node.kind != "container":
        return []
    children = template_node.value
    if not isinstance(children, list) or not children:
        return []
    # The assignments list is the final child container.
    assignments_node = children[-1]
    if assignments_node.kind != "container":
        return []

    result: list[ParsedSdaTemplateAssignment] = []
    for entry in assignments_node.value:
        if entry.kind != "container":
            continue
        entry_children = entry.value
        if len(entry_children) < 4:
            continue
        group = str(_value(entry_children[0], ""))
        sample = str(_value(entry_children[1], ""))
        coords_node = entry_children[3]
        wells: list[str] = []
        if coords_node.kind == "container":
            for coord in coords_node.value:
                if coord.kind != "container":
                    continue
                row = _value(_child(coord, 0), 0)
                col = _value(_child(coord, 1), 0)
                try:
                    wells.append(_map_well(int(row), int(col)))
                except (TypeError, ValueError):
                    continue
        result.append(
            ParsedSdaTemplateAssignment(group=group, sample=sample, wells=wells)
        )
    return result


def _parse_cuvette_descriptor(node: SdaNode) -> ParsedSdaCuvetteMeta | None:
    """Parse one per-cuvette descriptor container from ``child[15][5]``."""
    if node.kind != "container" or len(node.value) < 13:
        return None
    children = node.value
    row = int(_value(children[0], 0))
    col = int(_value(children[1], 0))
    well = str(_value(children[2], ""))
    read_time = str(_value(children[8], ""))
    ref_time = str(_value(children[9], ""))
    info_node = children[12]
    device_info = ""
    temperature_info = ""
    read_details = ""
    if info_node.kind == "container":
        device_info = str(_value(_named_child(info_node, "DeviceInfo"), ""))
        temperature_info = str(_value(_named_child(info_node, "TemperatureInfo"), ""))
        read_details = str(_value(_named_child(info_node, "ReadDetails"), ""))
    return ParsedSdaCuvetteMeta(
        row=row,
        col=col,
        well=well,
        read_time=read_time,
        ref_time=ref_time,
        device_info=device_info,
        temperature_info=temperature_info,
        read_details=read_details,
    )


def _parse_track_points(track_node: SdaNode) -> tuple[np.ndarray, np.ndarray]:
    """Parse one point-list container into ``(values_matrix, temperatures)``.

    The track is a container whose children are point containers; each point
    container holds ``[index, temperature(f32), scale(f64), raw_bytes, ...]``.
    ``raw_bytes`` packs one ``float64 LE`` per cuvette.
    """
    if track_node.kind != "container":
        return np.empty((0, 0), dtype=float), np.empty((0,), dtype=float)
    points = track_node.value
    if not points:
        return np.empty((0, 0), dtype=float), np.empty((0,), dtype=float)

    values_rows: list[list[float]] = []
    temperatures: list[float] = []
    n_cuvettes: int | None = None
    for point in points:
        if point.kind != "container" or len(point.value) < 4:
            continue
        pchildren = point.value
        temperature = float(_value(pchildren[1], float("nan")))
        blob = pchildren[3]
        raw = blob.value if blob.kind == "bytes" else b""
        if isinstance(raw, SdaStream):
            raw = b""
        count = len(raw) // 8
        if n_cuvettes is None:
            n_cuvettes = count
        if count == 0:
            values_rows.append([float("nan")] * (n_cuvettes or 0))
        else:
            row = list(struct.unpack(f"<{count}d", bytes(raw[: count * 8])))
            if n_cuvettes is not None and len(row) != n_cuvettes:
                row = (row + [float("nan")] * n_cuvettes)[:n_cuvettes]
            values_rows.append(row)
        temperatures.append(temperature)

    if not values_rows:
        return np.empty((0, 0), dtype=float), np.empty((0,), dtype=float)
    width = n_cuvettes or 0
    matrix = np.array(
        [row + [float("nan")] * (width - len(row)) for row in values_rows],
        dtype=float,
    )
    return matrix, np.array(temperatures, dtype=float)


def _parse_cuvette_set(
    section: SdaNode,
    experiment_name: str,
) -> ParsedSdaCuvetteSet:
    """Convert one ``SerializableCuvetteSetSectionData`` container."""
    name = str(section.value[0].value) if section.value else ""

    # --- reader settings (embedded Binary File at child[11]) ---
    reader_settings_type = ""
    reader_node = _child(section, 10)
    if reader_node is not None and reader_node.kind == "str":
        reader_settings_type = str(reader_node.value)

    read_type_code = 0
    read_mode_code = 0
    wavelength_start = 0.0
    wavelength_stop = 0.0
    wavelength_step = 0.0
    n_points_settings = 0
    settings_stream = _as_stream(_child(section, 11))
    if settings_stream is not None:
        # The embedded stream holds a single ``ReaderSettings`` container.
        settings_node = settings_stream.find("ReaderSettings")
        if settings_node is None:
            settings_node = next(
                (n for n in settings_stream.nodes if n.kind == "container"), None
            )
        if settings_node is not None:
            rt = _named_child(settings_node, "ReadType")
            if rt is not None:
                read_type_code = int(_value(_named_child(rt, "value__"), 0))
            rm = _named_child(settings_node, "ReadMode")
            if rm is not None:
                read_mode_code = int(_value(_named_child(rm, "value__"), 0))
            ws = _named_child(settings_node, "WavelengthSettings")
            if ws is not None:
                wavelength_start = float(_value(_named_child(ws, "StartWavelength"), 0.0))
                wavelength_stop = float(_value(_named_child(ws, "StopWavelength"), 0.0))
                wavelength_step = float(_value(_named_child(ws, "Step"), 0.0))

    # --- data container (child[15]) ---
    data_children = _children_of(_child(section, 15))
    # [0] name, [1] ?, [2] ?, [3] n_points, [4] n_cuvettes, [5] cuvette list, [6] tracks
    n_points = int(_value(data_children[3], 0)) if len(data_children) > 3 else 0
    n_cuvettes = int(_value(data_children[4], 0)) if len(data_children) > 4 else 0
    if n_points == 0:
        n_points = n_points_settings

    cuvettes: list[ParsedSdaCuvetteMeta] = []
    cuvette_list = data_children[5] if len(data_children) > 5 else None
    for descriptor in _children_of(cuvette_list):
        meta = _parse_cuvette_descriptor(descriptor)
        if meta is not None:
            cuvettes.append(meta)
    if n_cuvettes == 0:
        n_cuvettes = len(cuvettes)

    # --- tracks: child[15][6] -> first track stream -> [0] index -> ... ---
    raw_values = np.empty((n_points, n_cuvettes), dtype=float)
    ref_values: np.ndarray | None = None
    temperatures = np.empty((n_points,), dtype=float)

    tracks_node = data_children[6] if len(data_children) > 6 else None
    track_streams = _children_of(tracks_node)
    if track_streams:
        # track_streams[0] is the track container (named '0') holding
        # [index, raw point list, ref point list].
        track_children = _children_of(track_streams[0])
        if len(track_children) >= 2:
            raw_matrix, temps = _parse_track_points(track_children[1])
            if raw_matrix.size:
                raw_values = raw_matrix
                temperatures = temps
        if len(track_children) >= 3:
            ref_matrix, _ = _parse_track_points(track_children[2])
            if ref_matrix.size:
                ref_values = ref_matrix

    # Trust the actual track data shape when present.
    if raw_values.ndim == 2 and raw_values.size:
        if n_points == 0:
            n_points = raw_values.shape[0]
        if n_cuvettes == 0:
            n_cuvettes = raw_values.shape[1]

    # --- wavelengths ---
    if wavelength_step != 0.0 and n_points > 0:
        wavelengths = wavelength_start + wavelength_step * np.arange(n_points, dtype=float)
    elif wavelength_stop > wavelength_start and n_points > 1:
        wavelengths = np.linspace(wavelength_start, wavelength_stop, n_points)
    else:
        wavelengths = np.linspace(
            wavelength_start, wavelength_stop, max(n_points, 0)
        ) if n_points else np.empty((0,), dtype=float)
    if wavelengths.size and wavelength_stop == 0.0:
        wavelength_stop = float(wavelengths[-1])
    if wavelengths.size == 0:
        wavelengths = np.empty((0,), dtype=float)

    well_names = [c.well for c in cuvettes]
    if not well_names and raw_values.ndim == 2 and raw_values.shape[1]:
        well_names = [f"#{i}" for i in range(raw_values.shape[1])]

    # --- section-level metadata (child[16]) ---
    device_info = ""
    temperature_info = ""
    read_details = ""
    meta_node = _child(section, 16)
    if meta_node is not None and meta_node.kind == "container":
        device_info = str(_value(_named_child(meta_node, "DeviceInfo"), ""))
        temperature_info = str(_value(_named_child(meta_node, "TemperatureInfo"), ""))
        read_details = str(_value(_named_child(meta_node, "ReadDetails"), ""))

    # --- template assignments (child[17]) ---
    template = _parse_template_container(_child(section, 17))

    read_type = _READ_TYPE_MAP.get(read_type_code, f"Unknown({read_type_code})")
    read_mode = _READ_MODE_MAP.get(read_mode_code, f"Unknown({read_mode_code})")

    metadata: dict[str, Any] = {
        "experiment": experiment_name,
        "section_name": name,
        "reader_settings_type": reader_settings_type,
        "read_type_code": read_type_code,
        "read_type": read_type,
        "read_mode_code": read_mode_code,
        "read_mode": read_mode,
        "wavelength_min": wavelength_start,
        "wavelength_max": wavelength_stop,
        "wavelength_interval": wavelength_step,
        "data_point_num": int(n_points),
        "cuvette_count": int(n_cuvettes),
        "device_info": device_info,
        "temperature_info": temperature_info,
        "read_details": read_details,
    }

    return ParsedSdaCuvetteSet(
        experiment=experiment_name,
        name=name,
        canonical_name=f"{experiment_name}/{name}",
        reader_settings_type=reader_settings_type,
        read_type_code=read_type_code,
        read_type=read_type,
        read_mode_code=read_mode_code,
        read_mode=read_mode,
        wavelengths=wavelengths,
        wavelength_start=wavelength_start,
        wavelength_stop=wavelength_stop,
        wavelength_step=wavelength_step,
        well_names=well_names,
        raw_values=raw_values,
        ref_values=ref_values,
        temperatures=temperatures,
        cuvettes=cuvettes,
        template=template,
        device_info=device_info,
        temperature_info=temperature_info,
        read_details=read_details,
        metadata=metadata,
    )


_READ_TYPE_MAP = {2: "Spectrum", 1: "Kinetic", 0: "Endpoint"}
_READ_MODE_MAP = {1: "Absorbance", 2: "Fluorescence", 3: "Luminescence"}


def _parse_group_section(
    section: SdaNode,
    experiment_name: str,
) -> dict[str, Any]:
    """Extract the minimal group-section info (name) from the section container.

    The group section data itself (columns, sample list) lives in the
    experiment's trailing template group-definition container, which is
    resolved by :func:`_parse_group_definitions`.
    """
    name = str(section.value[0].value) if section.value else ""
    return {"name": name, "section": section}


def _parse_group_definition(
    def_node: SdaNode,
    experiment_name: str,
    group_type: str,
    template_assignments: list[ParsedSdaTemplateAssignment],
) -> ParsedSdaGroup:
    """Parse one template group-definition container into a :class:`ParsedSdaGroup`."""
    name = str(_value(_named_child(def_node, "Name"), ""))
    if not name and def_node.value:
        # Fallback: first string child.
        name = str(_value(def_node.value[0], ""))

    type_name = str(_value(_named_child(def_node, "TypeName"), group_type or ""))

    columns: list[ParsedSdaGroupColumn] = []
    column_data_nodes = [
        child
        for child in _children_of(def_node)
        if child.kind == "container" and child.name == "ColumnData"
    ]
    for index, col_node in enumerate(column_data_nodes, start=1):
        cols = col_node.value
        if not isinstance(cols, list) or len(cols) < 3:
            continue
        columns.append(
            ParsedSdaGroupColumn(
                column=index,
                name=str(_value(cols[0], "")),
                formula_name=str(_value(cols[2], "")),
                formula=str(_value(cols[1], "")),
            )
        )

    sample_names: list[str] = []
    samples_node = _named_child(def_node, "SerializedSamples")
    for sample in _children_of(samples_node):
        if sample.kind != "container":
            continue
        sample_name = str(_value(_named_child(sample, "Name"), ""))
        if not sample_name and sample.value:
            sample_name = str(_value(sample.value[0], ""))
        if sample_name:
            sample_names.append(sample_name)

    assignments: list[tuple[str, str]] = []
    for entry in template_assignments:
        if entry.group != name:
            continue
        for well in entry.wells:
            assignments.append((entry.sample, well))

    metadata: dict[str, Any] = {
        "experiment": experiment_name,
        "section_name": name,
        "group_type": type_name,
        "samples": list(sample_names),
    }

    return ParsedSdaGroup(
        experiment=experiment_name,
        name=name,
        canonical_name=f"{experiment_name}/{name}",
        group_type=type_name,
        columns=columns,
        sample_names=sample_names,
        assignments=assignments,
        metadata=metadata,
    )


def _parse_note_section(section: SdaNode, experiment_name: str) -> ParsedSdaNote:
    """Convert a ``SerializableNoteSectionData`` section into a :class:`ParsedSdaNote`.

    The note text is stored as a ``bytes`` child (a small XML ``<controls>``
    document).  We keep the raw XML text as the note's ``text``.
    """
    name = str(_value(_child(section, 0), ""))
    text = ""
    # child[9] is the controls XML payload in observed files; fall back to
    # scanning for the first non-empty bytes child after the header fields.
    for candidate in section.value[8:]:
        if candidate.kind == "bytes" and not candidate.is_embedded_stream():
            raw = candidate.value
            if raw:
                try:
                    text = bytes(raw).decode("utf-8")
                except UnicodeDecodeError:
                    text = bytes(raw).decode("utf-8", "replace")
                break
    return ParsedSdaNote(experiment=experiment_name, name=name, text=text)


def _parse_group_definitions(
    defs_container: SdaNode,
    experiment_name: str,
    template_assignments: list[ParsedSdaTemplateAssignment],
) -> list[ParsedSdaGroup]:
    """Parse the experiment's trailing template group-definition container.

    Layout: three child containers named ``Standards`` / ``Unknowns`` /
    ``Custom``; each holds a container of group-definition containers.
    """
    groups: list[ParsedSdaGroup] = []
    for bucket in _children_of(defs_container):
        if bucket.kind != "container":
            continue
        bucket_type = str(_value(_child(bucket, 0), bucket.name or ""))
        defs_list = _child(bucket, 1)
        for def_node in _children_of(defs_list):
            if def_node.kind != "container":
                continue
            groups.append(
                _parse_group_definition(
                    def_node, experiment_name, bucket_type, template_assignments
                )
            )
    return groups


#: Registry mapping SoftMax Pro section class names to section-parser callables.
#:
#: A parser has the signature
#: ``parser(section: SdaNode, experiment_name: str, ...) -> object`` and is
#: invoked by :func:`_parse_experiment` for every ``(section_type,
#: section_container)`` pair in an experiment.  Future sections (e.g.
#: ``SerializablePlateSectionData``) can be registered here without touching
#: the container parser or the document builder.

SECTION_PARSERS: dict[str, Callable[..., Any]] = {
    CUVETTE_SET_SECTION: _parse_cuvette_set,
    GROUP_SECTION: _parse_group_section,
    NOTE_SECTION: _parse_note_section,
}


def _parse_experiment(exp_node: SdaNode) -> ParsedSdaExperiment:
    """Convert one Experiment container into a :class:`ParsedSdaExperiment`."""
    children = exp_node.value
    name = str(_value(_child(exp_node, 0), ""))
    experiment_id = str(_value(_named_child(exp_node, "ID"), ""))

    experiment = ParsedSdaExperiment(name=name, experiment_id=experiment_id)

    # The experiment body is a sequence of (section_type_str, section_container)
    # pairs after the header metadata, followed by a trailing template
    # group-definitions container.
    section_pairs: list[tuple[str, SdaNode]] = []
    group_defs_node: SdaNode | None = None

    i = 0
    n = len(children)
    while i < n:
        child = children[i]
        if (
            child.kind == "str"
            and isinstance(child.value, str)
            and child.value.startswith("SoftMaxPro.DataPersistence.Serializable")
            and i + 1 < n
            and children[i + 1].kind == "container"
        ):
            section_pairs.append((child.value, children[i + 1]))
            i += 2
            continue
        # The trailing group-definitions container is the 3-child container
        # whose children are the Standards / Unknowns / Custom buckets.
        if (
            child.kind == "container"
            and isinstance(child.value, list)
            and len(child.value) == 3
            and all(
                grand.kind == "container"
                and isinstance(grand.value, list)
                and len(grand.value) >= 2
                and grand.value[0].kind == "str"
                and grand.value[0].value in ("Standards", "Unknowns", "Custom")
                for grand in child.value
            )
        ):
            group_defs_node = child
        i += 1

    # --- pass 1: dispatch every section through the registry ---
    # Cuvette sets are parsed first because the group definitions below need
    # the template assignments they carry.  Group sections are paired with
    # the template group definitions at the end of the experiment.
    for section_type, section in section_pairs:
        if section_type == GROUP_SECTION:
            # Handled together with the template definition below.
            continue
        parser = SECTION_PARSERS.get(section_type)
        if parser is None:
            warnings.warn(
                f"Unknown SoftMax Pro section type {section_type!r} in "
                f"experiment {name!r}; section skipped.",
                UserWarning,
                stacklevel=2,
            )
            continue
        parsed = parser(section, name)
        if section_type == CUVETTE_SET_SECTION:
            experiment.cuvette_sets.append(parsed)
        elif section_type == NOTE_SECTION:
            experiment.notes.append(parsed)
        # Parsers for future section types are called for their side effects
        # (e.g. emitting a warning); the generic document model has no slot
        # for them yet.

    # --- collect template assignments across all cuvette sets of the exp ---
    template_assignments: list[ParsedSdaTemplateAssignment] = []
    for cuvette_set in experiment.cuvette_sets:
        template_assignments.extend(cuvette_set.template)

    # --- groups: template definitions carry columns/samples; section carries name ---
    section_group_names = [
        str(_value(_child(section, 0), ""))
        for section_type, section in section_pairs
        if section_type == GROUP_SECTION
    ]

    if group_defs_node is not None:
        groups = _parse_group_definitions(
            group_defs_node, name, template_assignments
        )
    else:
        groups = []

    # Keep only groups that have a matching group section (when sections exist).
    if section_group_names:
        by_name = {group.name: group for group in groups}
        ordered_groups: list[ParsedSdaGroup] = []
        for group_name in section_group_names:
            group = by_name.get(group_name)
            if group is not None:
                ordered_groups.append(group)
        # Any groups defined in the template but without a section are still useful.
        ordered_names = {g.name for g in ordered_groups}
        for group in groups:
            if group.name not in ordered_names:
                ordered_groups.append(group)
        experiment.groups = ordered_groups
    else:
        experiment.groups = groups

    return experiment


def _parse_document(stream: SdaStream, source_path: str | None) -> ParsedSdaDocument:
    """Build a :class:`ParsedSdaDocument` from the parsed ``Document`` stream."""
    document_node = stream.find("Document")
    if document_node is None:
        # The top-level stream is a single ``Doc`` container wrapping an
        # embedded ``Binary File`` stream that holds the ``Document`` container.
        for node in stream.nodes:
            if node.kind == "container":
                for child in node.value:
                    embedded = _as_stream(child)
                    if embedded is not None:
                        found = embedded.find("Document")
                        if found is not None:
                            document_node = found
                            break
                        for inner in embedded.nodes:
                            if inner.kind == "container":
                                document_node = inner
                                break
                if document_node is not None:
                    break
    if document_node is None:
        # Tolerate a bare document stream (first container child).
        for node in stream.nodes:
            if node.kind == "container":
                document_node = node
                break
    if document_node is None or document_node.kind != "container":
        raise ValueError("SDA document stream has no 'Document' container")

    children = document_node.value
    document_type = str(_value(_child(document_node, 0), ""))
    document_name = str(_value(_child(document_node, 1), ""))
    original_path = str(_value(_child(document_node, 4), ""))
    document_guid = str(_value(_named_child(document_node, "DocumentGuid"), ""))

    experiments_node = _child(document_node, 2)
    experiments = [
        _parse_experiment(exp) for exp in _children_of(experiments_node)
    ]

    metadata: dict[str, Any] = {
        "document_type": document_type,
        "document_name": document_name,
        "document_guid": document_guid,
        "original_path": original_path,
        "source_path": source_path,
        "sda_version": stream.version,
        "experiment_names": [exp.name for exp in experiments],
    }

    return ParsedSdaDocument(
        document_name=document_name,
        document_type=document_type,
        document_guid=document_guid,
        original_path=original_path,
        source_path=source_path,
        experiments=experiments,
        metadata=metadata,
    )


# ---------------------------------------------------------------------------
# Public entry points
# ---------------------------------------------------------------------------


def parse_sda_bytes(
    data: bytes,
    source_path: str | None = None,
) -> ParsedSdaDocument:
    """Parse raw ``.sda`` bytes into a :class:`ParsedSdaDocument`."""
    stream = parse_sda_binary(data)
    return _parse_document(stream, source_path)


def parse_sda_file(path: str | Path) -> ParsedSdaDocument:
    """Read and parse a SoftMax Pro ``.sda`` file into a :class:`ParsedSdaDocument`."""
    path_obj = Path(path)
    data = path_obj.read_bytes()
    return parse_sda_bytes(data, source_path=str(path_obj))
