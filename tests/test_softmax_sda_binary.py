"""Tests for the generic SoftMax Pro ``.sda`` binary parser (``_sda.py``).

The tests exercise the low-level ``Binary File`` record parser (all tag
types, nested streams, container lengths, error handling) and the typed
section-parsing layer (CuvetteSet, Group, Note, unknown sections) using
synthetic ``.sda`` bytes built from scratch by ``build_sda_bytes``.

``build_sda_bytes`` / the individual record builders are intentionally
importable so that later test modules (``test_softmax_sda_project.py``,
``test_softmax_cuvette_set.py``) can reuse the same fixture builders.
"""

from __future__ import annotations

import struct
from pathlib import Path

import numpy as np
import pytest

from dvrazer.instruments.MolecularDevices.softmax_pro._sda import (
    SECTION_PARSERS,
    ParsedSdaCuvetteSet,
    ParsedSdaDocument,
    ParsedSdaExperiment,
    ParsedSdaGroup,
    ParsedSdaNote,
    SdaNode,
    SdaStream,
    parse_sda_binary,
    parse_sda_bytes,
    parse_sda_file,
)

# ---------------------------------------------------------------------------
# Synthetic ``.sda`` binary builder
# ---------------------------------------------------------------------------

#: Record tags (mirrors the spec / ``_sda.py``).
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

BINARY_FILE_MAGIC = b"Binary File"

CUVETTE_SET_SECTION = "SoftMaxPro.DataPersistence.SerializableCuvetteSetSectionData"
GROUP_SECTION = "SoftMaxPro.DataPersistence.SerializableGroupSectionData"
NOTE_SECTION = "SoftMaxPro.DataPersistence.SerializableNoteSectionData"


def encode_str7(text: str) -> bytes:
    """Encode *text* as a .NET ``BinaryReader`` 7-bit length-prefixed string."""
    raw = text.encode("utf-8")
    length = len(raw)
    out = bytearray()
    while True:
        byte = length & 0x7F
        length >>= 7
        if length:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            break
    return bytes(out) + raw


def _tagged_record(tag: int, payload: bytes) -> bytes:
    return struct.pack("<I", tag) + payload


def rec_str(name: str, value: str) -> bytes:
    """A ``0x0400`` string record."""
    return _tagged_record(TAG_STR, encode_str7(name) + encode_str7(value))


def rec_f64(name: str, value: float) -> bytes:
    return _tagged_record(TAG_F64, encode_str7(name) + struct.pack("<d", value))


def rec_f32(name: str, value: float) -> bytes:
    return _tagged_record(TAG_F32, encode_str7(name) + struct.pack("<f", value))


def rec_i32(name: str, value: int) -> bytes:
    return _tagged_record(TAG_I32, encode_str7(name) + struct.pack("<i", value))


def rec_i64(name: str, value: int) -> bytes:
    return _tagged_record(TAG_I64, encode_str7(name) + struct.pack("<q", value))


def rec_i16(name: str, value: int) -> bytes:
    return _tagged_record(TAG_I16, encode_str7(name) + struct.pack("<h", value))


def rec_bool(name: str, value: bool) -> bytes:
    return _tagged_record(TAG_BOOL, encode_str7(name) + struct.pack("<B", 1 if value else 0))


def rec_u8(name: str, value: int) -> bytes:
    return _tagged_record(TAG_U8, encode_str7(name) + struct.pack("<B", value))


def rec_bytes(name: str, raw: bytes) -> bytes:
    """A ``0x1000`` bytes record (raw payload, no embedded-stream check)."""
    return _tagged_record(
        TAG_BYTES, encode_str7(name) + struct.pack("<Q", len(raw)) + raw
    )


def rec_container(name: str, children: bytes, version: int = 1) -> bytes:
    """A ``0x1400`` container record with an inclusive ``total_length``.

    ``total_length`` counts the 4-byte tag, 8-byte length field, the 7-bit
    name and the 4-byte version, plus the children payload.
    """
    body = encode_str7(name) + struct.pack("<I", version) + children
    total_length = 4 + 8 + len(body)
    return struct.pack("<IQ", TAG_CONTAINER, total_length) + body


def binary_stream(records: bytes, version: int = 1) -> bytes:
    """Wrap *records* in a ``Binary File`` stream header + version."""
    return encode_str7(BINARY_FILE_MAGIC.decode("utf-8")) + struct.pack("<I", version) + records


# -- semantic builders ------------------------------------------------------


def build_reader_settings(
    *,
    read_type_code: int = 2,
    read_mode_code: int = 1,
    start: float = 350.0,
    stop: float = 650.0,
    step: float = 2.0,
) -> bytes:
    """Build an embedded ``ReaderSettings`` ``Binary File`` stream."""
    read_type = rec_container("ReadType", rec_i32("value__", read_type_code))
    read_mode = rec_container("ReadMode", rec_i32("value__", read_mode_code))
    wavelength_settings = rec_container(
        "WavelengthSettings",
        rec_f64("StartWavelength", start)
        + rec_f64("StopWavelength", stop)
        + rec_f64("Step", step)
        + rec_i32("MinimumWavelength", 200)
        + rec_i32("MaximumWavelength", 1000),
    )
    settings = rec_container(
        "ReaderSettings",
        read_type + read_mode + wavelength_settings,
        version=70120,
    )
    return binary_stream(settings)


def build_cuvette_descriptor(
    row: int,
    col: int,
    well: str,
    *,
    read_time: str = "2026/12/24 17:39",
    ref_time: str = "2026/12/24 17:38",
    device_info: str = "SpectraMax M2e\nROM v3.0.22 16Feb11",
    temperature_info: str = "\r\nMean Temperature : 26.4 °C",
    read_details: str = "Start Read : 17:38 2026/12/24",
) -> bytes:
    """Build one per-cuvette descriptor container (``child[15][5][i]``)."""
    info = rec_container(
        "",
        rec_str("DeviceInfo", device_info)
        + rec_str("TemperatureInfo", temperature_info)
        + rec_str("ReadDetails", read_details),
        version=100000,
    )
    return rec_container(
        "",
        rec_i32("", row)
        + rec_i32("", col)
        + rec_str("", well)
        + rec_bool("", True)
        + rec_bool("", True)
        + rec_bool("", False)
        + rec_bool("", False)
        + rec_i32("", 1)
        + rec_str("", read_time)
        + rec_str("", ref_time)
        + rec_str("", "")
        + rec_str("", "")
        + info,
    )


def build_track_point(
    index: int,
    values: list[float],
    temperature: float = 26.4,
) -> bytes:
    """Build one data-track point container with packed float64 values."""
    packed = struct.pack(f"<{len(values)}d", *values)
    return rec_container(
        "",
        rec_i32("", index)
        + rec_f32("", temperature)
        + rec_f64("", 1.0)
        + rec_bytes("", packed)
        + rec_bool("$VN", True)
        + rec_bool("$VN", True)
        + rec_bool("$VN", True)
        + rec_bool("$VN", True)
        + rec_i32("", 0),
    )


def build_track_points(matrix: np.ndarray, temperature: float = 26.4) -> bytes:
    """Build a point-list container from a ``(n_points, n_cuvettes)`` matrix."""
    matrix = np.asarray(matrix, dtype=float)
    points = b"".join(
        build_track_point(i, list(matrix[i]), temperature=temperature)
        for i in range(matrix.shape[0])
    )
    return rec_container("", points)


def build_template(
    assignments: list[tuple[str, str, list[tuple[int, int]]]],
) -> bytes:
    """Build a CuvetteSet template container (``child[17]``).

    *assignments* is a list of ``(group, sample, [(row, col), ...])``.
    """
    entries = b""
    for group, sample, coords in assignments:
        coord_records = b"".join(
            rec_container(
                "",
                rec_i32("RowIndex", row) + rec_i32("ColumnIndex", col),
            )
            for row, col in coords
        )
        entries += rec_container(
            "",
            rec_str("", group)
            + rec_str("", sample)
            + rec_bool("", False)
            + rec_container("", coord_records),
        )
    return rec_container(
        "",
        rec_bool("$VN", True)
        + rec_bool("IsSelected", False)
        + rec_bool("IsExpanded", False)
        + rec_bool("IsSelectedSectionToBePrinted", False)
        + rec_bytes("SnapshotImage", b"")
        + rec_f64("KnownWidth", 0.0)
        + rec_f64("KnownHeight", 0.0)
        + rec_bool("IsSectionLocked", False)
        + rec_bool("$VN", True)
        + rec_container("", b"")
        + rec_container("", entries),
    )


def build_cuvette_set(
    name: str,
    *,
    raw: np.ndarray,
    ref: np.ndarray | None = None,
    wells: list[tuple[int, int, str]] | None = None,
    read_type_code: int = 2,
    read_mode_code: int = 1,
    start: float = 350.0,
    stop: float = 650.0,
    step: float = 2.0,
    template: list[tuple[str, str, list[tuple[int, int]]]] | None = None,
    reader_settings_type: str = "SoftMaxPro.Readers.SettingsModel.SpectraMaxM2eCuvetteSettings",
    device_info: str = "SpectraMax M2e\nROM v3.0.22 16Feb11",
    temperature_info: str = "\r\nMean Temperature : 26.4 °C",
    read_details: str = "Start Read : 17:38 2026/12/24",
) -> bytes:
    """Build one ``SerializableCuvetteSetSectionData`` container."""
    raw = np.asarray(raw, dtype=float)
    n_points, n_cuvettes = raw.shape
    if wells is None:
        wells = [(0, i, f"A{i + 1}") for i in range(n_cuvettes)]

    descriptors = b"".join(
        build_cuvette_descriptor(row, col, well)
        for row, col, well in wells
    )
    cuvette_list = rec_container("", descriptors)

    raw_points = build_track_points(raw)
    if ref is not None:
        ref_points = build_track_points(np.asarray(ref, dtype=float))
    else:
        ref_points = b""
    # d15[6] holds one track container indexed '0' whose children are the
    # point list for Raw (child[1]) and for Ref (child[2]).
    tracks = rec_container(
        "",
        rec_container(
            "0",
            rec_i32("", 0) + raw_points + ref_points,
            version=1,
        ),
        version=1,
    )

    data_container = rec_container(
        "",
        rec_bool("", False)
        + rec_f64("", float("nan"))
        + rec_container("", rec_i32("value__", 1))
        + rec_container("", rec_i32("value__", 1))
        + rec_bool("", False)
        + rec_bool("", False)
        + rec_bool("", False)
        + rec_bool("", False)
        + rec_f64("", stop)
        + rec_f64("", start)
        + rec_f64("", step)
        + rec_f64("", 0.0)
        + rec_f64("", 0.1)
        + rec_i16("", n_points)
        + rec_container("", rec_i32("value__", 15))
        + rec_f64("", 0.0)
        + rec_f64("", 0.0)
        + rec_f64("", 0.0)
        + rec_f64("", 0.0)
        + rec_f64("", 0.0)
        + rec_f64("", 0.0)
        + rec_bool("", False)
        + rec_bool("", False)
        + rec_str("", "!Lm1")
        + rec_str("", "!Lm1")
        + rec_str("", "!StartSweep+!StepSweep*(IndexOfMax(!Lm1))")
        + rec_bool("", False)
        + rec_container("", rec_i32("value__", 0))
        + rec_i16("", 1)
        + rec_f64("", 1.0)
        + rec_i16("", 1)
        + rec_bool("", True),
        version=60555,
    )

    template_container = build_template(template or [])
    section_meta = rec_container(
        "",
        rec_str("DeviceInfo", device_info)
        + rec_str("TemperatureInfo", temperature_info)
        + rec_str("ReadDetails", read_details),
        version=100000,
    )

    return rec_container(
        "",
        rec_str("Name", name)
        + rec_bool("IsSelected", False)
        + rec_bool("IsExpanded", True)
        + rec_bool("IsSelectedSectionToBePrinted", True)
        + rec_bytes("SnapshotImage", b"")
        + rec_f64("KnownWidth", 710.0)
        + rec_f64("KnownHeight", 272.0)
        + rec_bool("IsSectionLocked", False)
        + rec_bool("$VN", True)
        + rec_i32("", n_cuvettes)
        + rec_str("", reader_settings_type)
        + rec_bytes(
            "",
            build_reader_settings(
                read_type_code=read_type_code,
                read_mode_code=read_mode_code,
                start=start,
                stop=stop,
                step=step,
            ),
        )
        + rec_container("", b"", version=60503)
        + data_container
        + rec_i32("", 0)
        + rec_container(
            "",
            rec_str("Name", name)
            + rec_i32("", 0)
            + rec_i32("", 1)
            + rec_i32("", n_points)
            + rec_i32("", n_cuvettes)
            + cuvette_list
            + tracks,
            version=60555,
        )
        + section_meta
        + template_container
        + rec_str("", ""),
        version=60555,
    )


def build_group_definition(
    name: str,
    group_type: str,
    *,
    sample_names: list[str],
    columns: list[tuple[str, str, str]] | None = None,
) -> bytes:
    """Build one template group-definition container."""
    if columns is None:
        columns = [
            ("Sample", "!SampleNames", "Sample"),
            ("Values", "!WellValues", "Values"),
            ("MeanValue", "Average(!WellValues)", "MeanValue"),
        ]
    column_data = b""
    for col_name, formula, formula_name in columns:
        column_data += rec_container(
            "ColumnData",
            rec_str("", col_name)
            + rec_str("", formula)
            + rec_str("", formula_name)
            + rec_bool("", True)
            + rec_f64("", float("nan"))
            + rec_bool("", False)
            + rec_bool("", False)
            + rec_bool("", True)
            + rec_bool("", True)
            + rec_bool("", False)
            + rec_bool("", True)
            + rec_str("", ""),
            version=60555,
        )

    samples = b"".join(
        rec_container(
            "SerializedSamples",
            rec_str("Name", sample_name)
            + rec_bool("$VN", True)
            + rec_bool("$VN", True)
            + rec_f64("Description1StepByValue", 2.0)
            + rec_f64("Description2StepByValue", 2.0)
            + rec_i32("Description1Operator", 2)
            + rec_i32("Description2Operator", 2)
            + rec_i32("SeriesDirection", 0)
            + rec_bool("ReverseSeriesEnabled", False)
            + rec_i32("InitialXDirection", 0)
            + rec_i32("InitialYDirection", 0),
            version=60555,
        )
        for sample_name in sample_names
    )
    samples_container = rec_container("SerializedSamples", samples)

    return rec_container(
        "",
        rec_str("Name", name)
        + rec_str("TypeName", group_type)
        + rec_bool("$VN", True)
        + rec_bool("$VN", True)
        + rec_bool("IsDescription1Enabled", False)
        + rec_container(
            "Description1",
            rec_str("", "") + rec_str("", "None") + rec_bool("", False),
        )
        + rec_bool("IsDescription2Enabled", False)
        + rec_container(
            "Description2",
            rec_str("", "") + rec_str("", "None") + rec_bool("", False),
        )
        + rec_container("Color", b"", version=1)
        + samples_container
        + rec_i32("ColumnsCount", len(columns))
        + column_data,
        version=60555,
    )


def build_group_definition_buckets(
    groups: list[tuple[str, list[bytes]]] | None = None,
) -> bytes:
    """Build the trailing template group-definitions container.

    *groups* is a list of ``(bucket_type, [group_def_bytes, ...])``; buckets
    default to ``Standards`` / ``Unknowns`` / ``Custom`` (empty).
    """
    if groups is None:
        groups = [
            ("Standards", []),
            ("Unknowns", []),
            ("Custom", []),
        ]
    bucket_records = b""
    for bucket_type, defs in groups:
        bucket_records += rec_container(
            "",
            rec_str("", bucket_type) + rec_container("", b"".join(defs)),
            version=60555,
        )
    return rec_container("", bucket_records, version=1)


def build_group_section(name: str) -> bytes:
    """Build a minimal ``SerializableGroupSectionData`` section container."""
    return rec_container(
        "",
        rec_str("Name", name)
        + rec_bool("IsSelected", False)
        + rec_bool("IsExpanded", True)
        + rec_bool("IsSelectedSectionToBePrinted", True)
        + rec_bytes("SnapshotImage", b"")
        + rec_f64("KnownWidth", 710.0)
        + rec_f64("KnownHeight", 340.0)
        + rec_bool("IsSectionLocked", False)
        + rec_bool("$VN", True)
        + rec_bool("", True)
        + rec_bytes("", b"<controls />")
        + rec_bool("", False),
        version=60555,
    )


def build_note_section(name: str, text: str = "<controls />") -> bytes:
    """Build a minimal ``SerializableNoteSectionData`` section container."""
    return rec_container(
        "",
        rec_str("Name", name)
        + rec_bool("IsSelected", False)
        + rec_bool("IsExpanded", False)
        + rec_bool("IsSelectedSectionToBePrinted", True)
        + rec_bytes("SnapshotImage", b"")
        + rec_f64("KnownWidth", 710.0)
        + rec_f64("KnownHeight", 1.0)
        + rec_bool("IsSectionLocked", False)
        + rec_bool("$VN", True)
        + rec_bytes("", text.encode("utf-8"))
        + rec_bool("", False),
        version=60555,
    )


def build_experiment(
    name: str,
    *,
    experiment_id: str = "Experiment_00000000-0000-0000-0000-000000000000",
    sections: list[tuple[str, bytes]] | None = None,
    group_definitions: bytes | None = None,
) -> bytes:
    """Build one Experiment container."""
    header = (
        rec_str("Name", name)
        + rec_bool("IsSelected", False)
        + rec_bool("IsExpanded", False)
        + rec_bool("IsSelectedSectionToBePrinted", True)
        + rec_bytes("SnapshotImage", b"")
        + rec_f64("KnownWidth", 710.0)
        + rec_f64("KnownHeight", -38.0)
        + rec_bool("IsSectionLocked", False)
        + rec_str("ID", experiment_id)
        + rec_i32("", len(sections or []))
    )
    section_records = b""
    for section_type, section in sections or []:
        section_records += rec_str("", section_type) + section
    defs = group_definitions if group_definitions is not None else build_group_definition_buckets()
    return rec_container(
        "",
        header
        + section_records
        + defs
        + rec_bool("$VN", True)
        + rec_str("", "#FFCDEDFF")
        + rec_i32("", 0),
        version=60555,
    )


def build_document(
    *,
    document_name: str = "SyntheticDoc",
    document_type: str = "ProtocolAndData",
    document_guid: str = "00000000-0000-0000-0000-000000000000",
    original_path: str = r"C:\Synthetic\test.sda",
    experiments: list[bytes] | None = None,
) -> bytes:
    """Build the top-level ``Doc``-wrapped ``Binary File`` stream."""
    experiments_container = rec_container("", b"".join(experiments or []), version=1)
    document = rec_container(
        "Document",
        rec_str("", document_type)
        + rec_str("", document_name)
        + experiments_container
        + rec_str("", document_name)
        + rec_str("", original_path)
        + rec_str("", original_path)
        + rec_bool("", True)
        + rec_bool("", False)
        + rec_bool("$VN", True)
        + rec_i32("", 100)
        + rec_str("DocumentGuid", document_guid),
        version=60555,
    )
    embedded = rec_bytes("", binary_stream(document))
    doc_container = rec_container("Doc", embedded, version=60555)
    return binary_stream(doc_container)


def build_sda_bytes(
    *,
    document_name: str = "SyntheticDoc",
    document_type: str = "ProtocolAndData",
    document_guid: str = "00000000-0000-0000-0000-000000000000",
    original_path: str = r"C:\Synthetic\test.sda",
    experiments: list[dict] | None = None,
) -> bytes:
    """Build a complete, valid synthetic ``.sda`` file.

    Parameters
    ----------
    experiments : list[dict], optional
        Each entry is a dict with ``name``, optional ``experiment_id``,
        optional ``sections`` (list of ``(section_type, section_bytes)``) and
        optional ``group_definitions`` (bytes).
    """
    built = []
    for exp in experiments or []:
        built.append(
            build_experiment(
                exp["name"],
                experiment_id=exp.get(
                    "experiment_id",
                    "Experiment_00000000-0000-0000-0000-000000000000",
                ),
                sections=exp.get("sections"),
                group_definitions=exp.get("group_definitions"),
            )
        )
    return build_document(
        document_name=document_name,
        document_type=document_type,
        document_guid=document_guid,
        original_path=original_path,
        experiments=built,
    )


# ---------------------------------------------------------------------------
# Low-level record parsing tests
# ---------------------------------------------------------------------------


def test_parse_all_scalar_tag_types():
    """Every scalar record tag is decoded with the right type and value."""
    records = (
        rec_str("s", "hello")
        + rec_f64("d", 3.25)
        + rec_i32("i", -123)
        + rec_i64("q", -9_000_000_000)
        + rec_f32("f", 1.5)
        + rec_bool("b", True)
        + rec_bool("b2", False)
        + rec_u8("u", 250)
        + rec_i16("h", -300)
        + rec_bytes("raw", b"\x01\x02\x03")
    )
    stream = parse_sda_binary(binary_stream(records, version=7))
    assert stream.version == 7
    by_name = {node.name: node for node in stream.nodes}
    assert by_name["s"].kind == "str" and by_name["s"].value == "hello"
    assert by_name["d"].kind == "f64" and by_name["d"].value == pytest.approx(3.25)
    assert by_name["i"].kind == "i32" and by_name["i"].value == -123
    assert by_name["q"].kind == "i64" and by_name["q"].value == -9_000_000_000
    assert by_name["f"].kind == "f32" and by_name["f"].value == pytest.approx(1.5)
    assert by_name["b"].kind == "bool" and by_name["b"].value is True
    assert by_name["b2"].kind == "bool" and by_name["b2"].value is False
    assert by_name["u"].kind == "u8" and by_name["u"].value == 250
    assert by_name["h"].kind == "i16" and by_name["h"].value == -300
    assert by_name["raw"].kind == "bytes" and by_name["raw"].value == b"\x01\x02\x03"


def test_parse_7bit_string_lengths():
    """Long 7-bit length-prefixed strings (>= 128 bytes) round-trip."""
    long_text = "x" * 300
    stream = parse_sda_binary(binary_stream(rec_str("long", long_text)))
    assert stream.find("long").value == long_text


def test_container_length_is_inclusive_and_nested():
    """Container lengths are inclusive of tag + length field and nest correctly."""
    inner = rec_container("Inner", rec_str("a", "b"))
    outer = rec_container("Outer", inner + rec_i32("n", 5), version=9)
    stream = parse_sda_binary(binary_stream(outer))
    outer_node = stream.find("Outer")
    assert outer_node.kind == "container"
    assert outer_node.version == 9
    inner_node = outer_node.value[0]
    assert inner_node.name == "Inner" and inner_node.kind == "container"
    assert inner_node.value[0].value == "b"
    assert outer_node.value[1].value == 5


def test_embedded_binary_file_is_recursively_parsed():
    """A nested ``Binary File`` bytes payload becomes a nested SdaStream."""
    inner_stream = binary_stream(rec_container("Document", rec_str("k", "v")))
    payload = rec_bytes("blob", inner_stream)
    stream = parse_sda_binary(binary_stream(payload))
    blob = stream.find("blob")
    assert blob.kind == "bytes"
    assert isinstance(blob.value, SdaStream)
    assert blob.is_embedded_stream()
    inner_doc = blob.value.find("Document")
    assert inner_doc is not None and inner_doc.value[0].value == "v"


def test_contained_bytes_not_starting_with_magic_stay_bytes():
    """A bytes record that is not a ``Binary File`` stream stays raw bytes."""
    stream = parse_sda_binary(binary_stream(rec_bytes("blob", b"plain payload")))
    blob = stream.find("blob")
    assert isinstance(blob.value, bytes)
    assert not blob.is_embedded_stream()


def test_empty_stream_is_valid_zero_records():
    stream = parse_sda_binary(binary_stream(b""))
    assert stream.nodes == []
    assert len(stream) == 0


# ---------------------------------------------------------------------------
# Error handling tests
# ---------------------------------------------------------------------------


def test_bad_magic_raises_value_error():
    with pytest.raises(ValueError, match="magic"):
        parse_sda_binary(encode_str7("Not A Binary") + struct.pack("<I", 1))


def test_empty_buffer_raises_value_error():
    with pytest.raises(ValueError):
        parse_sda_binary(b"")


def test_truncated_scalar_record_raises_value_error():
    full = binary_stream(rec_f64("d", 3.25))
    with pytest.raises(ValueError, match="truncated"):
        parse_sda_binary(full[:-2])


def test_truncated_container_raises_value_error():
    """A container declaring more bytes than the stream holds is invalid."""
    container = rec_container("Outer", rec_str("a", "b"))
    # Corrupt only the stream-level container: chop off the last bytes so the
    # declared total_length overruns the available data.
    with pytest.raises(ValueError):
        parse_sda_binary(binary_stream(container[:-3]))


def test_container_with_too_small_length_raises_value_error():
    payload = encode_str7("") + struct.pack("<I", 1)
    bad = struct.pack("<IQ", TAG_CONTAINER, 8) + payload
    with pytest.raises(ValueError, match="invalid container length"):
        parse_sda_binary(binary_stream(bad))


def test_unknown_tag_raises_value_error():
    bad = struct.pack("<I", 0x7C00) + encode_str7("x")
    with pytest.raises(ValueError, match="unknown record tag"):
        parse_sda_binary(binary_stream(bad))


# ---------------------------------------------------------------------------
# Section registry / unknown section handling
# ---------------------------------------------------------------------------


def test_section_parsers_registry_contains_known_sections():
    assert CUVETTE_SET_SECTION in SECTION_PARSERS
    assert GROUP_SECTION in SECTION_PARSERS
    assert NOTE_SECTION in SECTION_PARSERS


def test_section_parsers_registry_is_extensible():
    """A custom section parser can be registered without changing the core."""
    calls = []

    def custom_parser(section, experiment_name):
        calls.append((section.value[0].value, experiment_name))
        return {"name": section.value[0].value}

    section_type = "SoftMaxPro.DataPersistence.SerializableCustomSectionData"
    custom = rec_container("", rec_str("Name", "Custom"), version=60555)
    data = build_document(
        experiments=[
            build_experiment(
                "Exp1",
                sections=[(section_type, custom)],
            )
        ]
    )
    SECTION_PARSERS[section_type] = custom_parser
    try:
        doc = parse_sda_bytes(data)
    finally:
        SECTION_PARSERS.pop(section_type, None)
    assert calls == [("Custom", "Exp1")]
    assert doc.experiments[0].name == "Exp1"


def test_unknown_section_warns_and_is_skipped_not_fatal():
    """An unknown section type warns but does not break sibling sections."""
    note = build_note_section("Intro", "<controls />")
    unknown = rec_container("", rec_str("Name", "Mystery"), version=60555)
    data = build_document(
        experiments=[
            build_experiment(
                "Exp1",
                sections=[
                    ("SoftMaxPro.DataPersistence.SerializableUnknownSectionData", unknown),
                    (NOTE_SECTION, note),
                ],
            )
        ]
    )
    with pytest.warns(UserWarning, match="Unknown SoftMax Pro section type"):
        document = parse_sda_bytes(data)
    exp_parsed = document.experiments[0]
    assert exp_parsed.name == "Exp1"
    # The note sibling still parsed.
    assert [n.name for n in exp_parsed.notes] == ["Intro"]


# ---------------------------------------------------------------------------
# Synthetic document tests
# ---------------------------------------------------------------------------


def _two_point_raw():
    return np.array([[0.1, 0.2], [0.3, 0.4]], dtype=float)


def test_synthetic_cuvette_set_with_ref_track():
    raw = _two_point_raw()
    ref = np.array([[0.01, 0.02], [0.03, 0.04]], dtype=float)
    section = build_cuvette_set(
        "1",
        raw=raw,
        ref=ref,
        wells=[(0, 0, "A1"), (0, 1, "A2")],
        start=400.0,
        stop=402.0,
        step=2.0,
    )
    data = build_sda_bytes(
        experiments=[
            {
                "name": "Exp1",
                "sections": [(CUVETTE_SET_SECTION, section)],
            }
        ]
    )
    doc = parse_sda_bytes(data)
    assert isinstance(doc, ParsedSdaDocument)
    assert doc.document_name == "SyntheticDoc"
    exp = doc.experiments[0]
    assert isinstance(exp, ParsedSdaExperiment)
    assert len(exp.cuvette_sets) == 1
    cs = exp.cuvette_sets[0]
    assert isinstance(cs, ParsedSdaCuvetteSet)
    assert cs.experiment == "Exp1"
    assert cs.name == "1"
    assert cs.canonical_name == "Exp1/1"
    assert cs.read_type == "Spectrum" and cs.read_type_code == 2
    assert cs.read_mode == "Absorbance" and cs.read_mode_code == 1
    assert cs.wavelength_start == 400.0
    assert cs.wavelength_stop == 402.0
    assert cs.wavelength_step == 2.0
    np.testing.assert_allclose(cs.wavelengths, [400.0, 402.0])
    assert cs.well_names == ["A1", "A2"]
    np.testing.assert_allclose(cs.raw_values, raw)
    assert cs.ref_values is not None
    np.testing.assert_allclose(cs.ref_values, ref)
    assert cs.temperatures.shape == (2,)
    assert len(cs.cuvettes) == 2
    assert cs.cuvettes[0].well == "A1"
    assert cs.device_info.startswith("SpectraMax M2e")


def test_synthetic_cuvette_set_without_ref_track():
    raw = _two_point_raw()
    section = build_cuvette_set("1", raw=raw, ref=None, wells=[(0, 0, "A1"), (0, 1, "A2")])
    data = build_sda_bytes(
        experiments=[{"name": "Exp1", "sections": [(CUVETTE_SET_SECTION, section)]}]
    )
    doc = parse_sda_bytes(data)
    cs = doc.experiments[0].cuvette_sets[0]
    assert cs.ref_values is None
    np.testing.assert_allclose(cs.raw_values, raw)


def test_synthetic_template_and_group_assignments():
    raw = np.arange(9.0).reshape(3, 3)
    template = [
        ("Peak", "pre", [(0, 0), (0, 1), (0, 2)]),
        ("Peak", "post", [(0, 3), (0, 4), (0, 5)]),
    ]
    wells = [(0, i, f"A{i + 1}") for i in range(6)]
    section = build_cuvette_set("capped", raw=raw, ref=raw * 0.1, wells=wells, template=template)
    group_def = build_group_definition(
        "Peak",
        "Standards",
        sample_names=["pre", "post"],
        columns=[
            ("Sample", "!SampleNames", "Sample"),
            ("Well", "!WellIDs", "Well"),
            ("Values", "!WellValues", "Values"),
        ],
    )
    exp = build_experiment(
        "enzyme-pre",
        sections=[
            (GROUP_SECTION, build_group_section("Peak")),
            (CUVETTE_SET_SECTION, section),
        ],
        group_definitions=build_group_definition_buckets(
            [
                ("Standards", [group_def]),
                ("Unknowns", []),
                ("Custom", []),
            ]
        ),
    )
    data = build_document(experiments=[exp])
    doc = parse_sda_bytes(data)
    exp_parsed = doc.experiments[0]

    cs = exp_parsed.cuvette_sets[0]
    assert cs.canonical_name == "enzyme-pre/capped"
    assert cs.well_names == ["A1", "A2", "A3", "A4", "A5", "A6"]
    assert [(t.group, t.sample, t.wells) for t in cs.template] == [
        ("Peak", "pre", ["A1", "A2", "A3"]),
        ("Peak", "post", ["A4", "A5", "A6"]),
    ]

    assert len(exp_parsed.groups) == 1
    group = exp_parsed.groups[0]
    assert isinstance(group, ParsedSdaGroup)
    assert group.canonical_name == "enzyme-pre/Peak"
    assert group.group_type == "Standards"
    assert group.sample_names == ["pre", "post"]
    assert [c.name for c in group.columns] == ["Sample", "Well", "Values"]
    assert group.columns[2].formula == "!WellValues"
    assert group.assignments == [
        ("pre", "A1"),
        ("pre", "A2"),
        ("pre", "A3"),
        ("post", "A4"),
        ("post", "A5"),
        ("post", "A6"),
    ]


def test_synthetic_note_section():
    section = build_note_section("Intro", "<controls>hello</controls>")
    data = build_sda_bytes(
        experiments=[{"name": "Exp1", "sections": [(NOTE_SECTION, section)]}]
    )
    doc = parse_sda_bytes(data)
    note = doc.experiments[0].notes[0]
    assert isinstance(note, ParsedSdaNote)
    assert note.experiment == "Exp1"
    assert note.name == "Intro"
    assert note.text == "<controls>hello</controls>"


def test_read_type_and_mode_maps():
    # Unknown codes produce Unknown(code) labels.
    section = build_cuvette_set(
        "1",
        raw=_two_point_raw(),
        wells=[(0, 0, "A1"), (0, 1, "A2")],
        read_type_code=99,
        read_mode_code=5,
    )
    data = build_sda_bytes(
        experiments=[{"name": "Exp1", "sections": [(CUVETTE_SET_SECTION, section)]}]
    )
    cs = parse_sda_bytes(data).experiments[0].cuvette_sets[0]
    assert cs.read_type == "Unknown(99)"
    assert cs.read_mode == "Unknown(5)"


def test_parse_sda_binary_accepts_bytearray_and_memoryview():
    data = build_sda_bytes(
        experiments=[{"name": "Exp1", "sections": [(NOTE_SECTION, build_note_section("N"))]}]
    )
    s1 = parse_sda_binary(bytearray(data))
    s2 = parse_sda_binary(memoryview(data))
    assert [n.name for n in s1.nodes] == [n.name for n in s2.nodes]


# ---------------------------------------------------------------------------
# Real-file verification
# ---------------------------------------------------------------------------

REAL_SDA = Path("/Users/maxim/Downloads/20261224.sda")


@pytest.mark.skipif(not REAL_SDA.exists(), reason="real .sda fixture not present")
def test_real_file_document_structure():
    doc = parse_sda_file(REAL_SDA)
    assert doc.document_type == "ProtocolAndData"
    assert doc.document_name == "20261224"
    assert doc.document_guid == "f32e5d44-fa88-4333-9b80-63ac2bdb7779"
    assert "20261224.sda" in doc.original_path
    names = [exp.name for exp in doc.experiments]
    assert names == [
        "BasicEndpoint",
        "enzyme-20m",
        "enzyme-120m",
        "enzyme-180m",
        "no-enzyme-0m",
        "no-enzyme-30m",
        "enzyme-pre",
        "no-enzyme-pre",
    ]
    assert sum(len(exp.cuvette_sets) for exp in doc.experiments) == 17
    assert sum(len(exp.groups) for exp in doc.experiments) == 7
    assert sum(len(exp.notes) for exp in doc.experiments) == 1


@pytest.mark.skipif(not REAL_SDA.exists(), reason="real .sda fixture not present")
def test_real_file_enzyme_20m_first_cuvette_set():
    doc = parse_sda_file(REAL_SDA)
    exp = next(e for e in doc.experiments if e.name == "enzyme-20m")
    cs = exp.cuvette_sets[0]
    assert cs.canonical_name == "enzyme-20m/1"
    assert cs.read_type == "Spectrum"
    assert cs.read_mode == "Absorbance"
    assert len(cs.wavelengths) == 151
    assert cs.wavelengths[0] == pytest.approx(350.0)
    assert cs.wavelengths[-1] == pytest.approx(650.0)
    assert cs.wavelength_step == pytest.approx(2.0)
    np.testing.assert_allclose(cs.wavelengths, np.linspace(350.0, 650.0, 151))
    assert cs.well_names == ["A1"]
    assert cs.raw_values.shape == (151, 1)
    assert cs.ref_values is not None and cs.ref_values.shape == (151, 1)
    assert cs.raw_values[0, 0] == pytest.approx(0.5689)
    assert cs.ref_values[0, 0] == pytest.approx(0.0438)
    assert cs.cuvettes[0].well == "A1"
    assert cs.cuvettes[0].read_time == "2026/12/24 17:39"
    assert cs.device_info.startswith("SpectraMax M2e")
    assert cs.temperature_info.strip().startswith("Mean Temperature : 26.4")
    assert cs.read_details.startswith("Start Read")


@pytest.mark.skipif(not REAL_SDA.exists(), reason="real .sda fixture not present")
def test_real_file_enzyme_pre_capped_template():
    doc = parse_sda_file(REAL_SDA)
    exp = next(e for e in doc.experiments if e.name == "enzyme-pre")
    cs = exp.cuvette_sets[0]
    assert cs.canonical_name == "enzyme-pre/capped"
    assert len(cs.well_names) == 21
    assert cs.well_names == [
        "A1", "A2", "A3", "A4", "A5", "A6", "A7", "A8", "A9", "A10", "A11", "A12",
        "B1", "B2", "B3", "B4", "B5", "B6", "B7", "B8", "B9",
    ]
    assert cs.raw_values.shape == (151, 21)
    assert cs.ref_values is not None and cs.ref_values.shape == (151, 21)
    assert [(t.group, t.sample, t.wells) for t in cs.template] == [
        ("Peak", "pre", ["A1", "A2", "A3"]),
        ("Peak", "post-0m", ["A4", "A5", "A6"]),
        ("Peak", "post-30m", ["A7", "A8", "A9"]),
        ("Peak", "post-60m", ["A10", "A11", "A12"]),
        ("Peak", "post-12h", ["B1", "B2", "B3"]),
    ]
    # Group definition paired with the experiment.
    assert len(exp.groups) == 1
    group = exp.groups[0]
    assert group.canonical_name == "enzyme-pre/Peak"
    assert group.group_type == "Standards"
    assert group.sample_names == ["pre", "post-0m", "post-30m", "post-60m", "post-12h"]
    assert [c.name for c in group.columns][:2] == ["Sample", "Well"]
    assert group.columns[1].formula == "!WellIDs"
