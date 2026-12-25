# SoftMax Pro `.sda` native binary support and unified interface

Status: implemented (shipped in dvrazer 0.8.0).

## Motivation

Molecular Devices SoftMax Pro stores experiments natively in `.sda` binary files
(`ProtocolAndData`), whereas `dvrazer.instruments.MolecularDevices.softmax_pro`
currently only reads UTF-16 LE `.txt` / `.xls` plate exports (`##BLOCKS=N`) and
clipboard-pasted single-cuvette text (`SoftMaxPro_CuvetteData.from_clipboard`).
Users currently must manually export every section from SoftMax Pro before
loading it in Python, losing experiment grouping, raw/reference tracks,
timestamps, instrument settings, and template sample assignments.

This specification adds direct `.sda` reading to the SoftMax Pro package while
keeping a single shared domain model and interface between `from_txt` and
`from_sda`.

## Goals and non-goals

### Goals

- Implement a clean, standalone parser for SoftMax Pro's recursive tagged
  `Binary File` container format (`_sda.py`).
- Support all content present in real `.sda` files exemplified by
  `20261224.sda`:
  - Document and Experiment hierarchy,
  - `SerializableCuvetteSetSectionData` (single-cuvette and multi-cuvette
    absorbance spectra, Raw + Ref tracks, ReaderSettings, device/temperature/read
    metadata, and Template sample assignments),
  - `SerializableGroupSectionData` + Experiment template group definitions
    (group metadata, column formula table, and sample/well mapping),
  - `SerializableNoteSectionData` (captured as document/project metadata).
- Design `_sda.py` around an extensible section-parser registry so future
  Microplate sections (Endpoint, Kinetic, Spectrum) plug in without changing the
  container parser or project API.
- Share domain classes (`SoftMaxPro_Project`, `SoftMaxPro_CuvetteData`,
  `SoftMaxPro_Group`, `SoftMaxPro_Plate_*`, `SoftMaxPro_Protocol`) across
  `from_txt`, `from_xls`, `from_sda`, and `from_file` with zero duplicate data
  structures.
- Refactor the 1,900-line `softmax_pro.py` module into a cohesive
  `dvrazer/instruments/MolecularDevices/softmax_pro/` subpackage with 100%
  backwards-compatible imports and behavior.

### Non-goals

- Parsing Microplate `.sda` binary sections in this iteration (no Plate `.sda`
  fixture is available yet; extensible dispatch hooks will be provided).
- Implementing a full SoftMax Pro formula evaluation engine for `Group` columns
  (such as evaluating arbitrary `!StartSweep+!StepSweep*(IndexOfMax(!Lm1))`
  expressions).
- Writing or modifying `.sda` files.

## `.sda` binary container specification

Reverse-engineered and verified to 100% byte coverage on `20261224.sda`
(935,668 bytes, 0 unknown tags, exact EOF alignment):

### File header

Every binary stream (the top-level `.sda` file as well as embedded binary blobs
such as `Document` and `ReaderSettings`) begins with:

1. 7-bit length-prefixed UTF-8 string `"Binary File"` (`0x0b` + 11 ASCII bytes).
2. `uint32` little-endian format version (`1`).
3. Sequence of tagged records until the stream end.

### Tagged record types

Each record starts with a 4-byte little-endian `uint32` tag (multiples of
`0x0400`):

| Tag | Type | Payload layout |
|-----|------|----------------|
| `0x0400` | `str` | `name: str7`, `value: str7` |
| `0x0800` | `f64` | `name: str7`, `value: float64 LE` |
| `0x0c00` | `i32` | `name: str7`, `value: int32 LE` |
| `0x1000` | `bytes` | `name: str7`, `length: uint64 LE`, `raw: bytes[length]` (if `raw` starts with `0x0b "Binary File"`, recursively parsed as an embedded stream) |
| `0x1400` | `container` | `total_length: uint64 LE` (inclusive of the 4-byte tag and 8-byte length field), `name: str7`, `version: uint32 LE`, child records until `record_start + total_length` |
| `0x1800` | `i64` | `name: str7`, `value: int64 LE` |
| `0x1c00` | `f32` | `name: str7`, `value: float32 LE` |
| `0x2000` | `bool` | `name: str7`, `value: uint8` (`name == "$VN"` with `True` denotes a null field marker) |
| `0x2400` | `u8` | `name: str7`, `value: uint8` |
| `0x2800` | `i16` | `name: str7`, `value: int16 LE` |

`str7` is a .NET `BinaryReader.ReadString()` UTF-8 string preceded by an
unsigned LEB128 (7-bit encoded) byte length.

### Logical document structure

1. Root container `"Doc"` contains an embedded `Binary File` holding container
   `"Document"`.
2. `"Document"` stores document metadata (`ProtocolAndData`, document name,
   original Windows path, `DocumentGuid`) and a container of Experiment records.
3. Each Experiment has `Name`, `ID`, an ordered sequence of `(section_type_str,
   section_container)` pairs, and a trailing template group-definitions
   container (`Standards`, `Unknowns`, `Custom`).
4. `SerializableCuvetteSetSectionData` contains:
   - `Name` and UI state fields,
   - Reader settings type name (e.g.
     `SoftMaxPro.Readers.SettingsModel.SpectraMaxM2eCuvetteSettings`) plus an
     embedded `Binary File` (`ReaderSettings`) with `ReadType` (`value__ = 2`
     for Spectrum), `ReadMode` (`value__ = 1` for Absorbance),
     `WavelengthSettings` (`StartWavelength`, `StopWavelength`, `Step`,
     `MinimumWavelength`, `MaximumWavelength`), `MoreSettings`, and
     `PathCheckSettings`,
   - Data container with `n_points`, `n_cuvettes`, per-cuvette descriptors
     (row/col index, well label `A1..B9`, read timestamps, `DeviceInfo`,
     `TemperatureInfo`, `ReadDetails`), and data tracks:
     - Track 1 (`Raw`): `n_points` containers, each holding point index,
       temperature (`f32`), scale (`f64`), and `bytes` containing `n_cuvettes`
       packed `float64 LE` values.
     - Track 2 (`Ref`, optional): identical layout storing reference/blank
       readings per wavelength and cuvette.
   - Section-level `DeviceInfo`, `TemperatureInfo`, `ReadDetails`,
   - Template assignment container mapping `(group_name, sample_name)` to lists
     of `(RowIndex, ColumnIndex)` coordinates (mapped to cuvette IDs using the
     12-column row-major convention: row 0 cols 0..11 → `A1..A12`, row 1 cols
     0..11 → `B1..B12`, matching SoftMax Pro's well names in the cuvette
     descriptors).
5. `SerializableGroupSectionData` pairs with the Experiment's group-definition
   container (`Name`, `TypeName`, `SerializedSamples`, `ColumnData` with column
   title, formula, and formula name).

## Package layout

Replace the monolithic `dvrazer/instruments/MolecularDevices/softmax_pro.py`
with a package at the exact same import path:

```
dvrazer/instruments/MolecularDevices/softmax_pro/
├── __init__.py    # Public re-exports + read_file / read_txt / read_sda helpers
├── _sda.py        # Generic SDA binary parser, intermediate AST/DTOs, section registry
├── _txt.py        # UTF-16 LE .txt/.xls block splitting and text/clipboard helpers
├── plates.py      # SoftMaxPro_Plate, _Endpoint, _Kinetic, _Spectrum, well/time helpers
├── cuvette.py     # SoftMaxPro_CuvetteData, SoftMaxPro_CuvetteSet
├── group.py       # SoftMaxPro_Group (shared by .txt and .sda)
├── protocol.py    # SoftMaxPro_Protocol
└── project.py     # SoftMaxPro_Project (shared by .txt, .xls, .sda)
```

All existing import paths remain 100% compatible:

- `from dvrazer.instruments import SoftMaxPro_Project, SoftMaxPro_CuvetteSet, ...`
- `from dvrazer.instruments.MolecularDevices import SoftMaxPro_Project, SoftMaxPro_CuvetteSet, ...`
- `from dvrazer.instruments.MolecularDevices.softmax_pro import ...`

## Shared API & domain model contracts

### 1. Naming and flat project layout (`SoftMaxPro_Project`)

`SoftMaxPro_Project` remains flat across both `from_txt` and `from_sda`:

- **From `.sda`**: every parsed section block (CuvetteSet, Group, and future
  Plate) uses the canonical name `"{experiment}/{section_name}"` unconditionally
  (e.g. `"enzyme-20m/1"`, `"enzyme-pre/capped"`, `"enzyme-pre/Peak"`), so no
  experiment label assigned by the user is ever dropped or made ambiguous.
- **From `.txt` / `.xls`**: block names remain unchanged (e.g. `"Plate1"`,
  `"Standards"`) for full backwards compatibility.
- Every block from `.sda` records `experiment` and `section_name` in its
  `metadata`.

Entry points on `SoftMaxPro_Project`:

- `from_sda(path, *, section="Raw-Ref", mode="OD") -> SoftMaxPro_Project`
  (alias `read_sda`)
- `from_txt(path) -> SoftMaxPro_Project` (alias `read_txt`, existing signature
  preserved)
- `from_xls(path) -> SoftMaxPro_Project` (alias `read_xls`, existing signature
  preserved)
- `from_file(path, **kwargs) -> SoftMaxPro_Project` (alias `read_file`):
  dispatches by case-insensitive suffix (`.sda` → `from_sda`, `.txt` →
  `from_txt`, `.xls` → `from_xls`; raises `ValueError` for unsupported suffixes)

Module-level helpers in `dvrazer.instruments.MolecularDevices.softmax_pro`:

- `read_file(path, **kwargs) -> SoftMaxPro_Project`
- `read_txt(path) -> SoftMaxPro_Project`
- `read_sda(path, *, section="Raw-Ref", mode="OD") -> SoftMaxPro_Project`

Properties and lookup methods on `SoftMaxPro_Project`:

- `project.blocks`: ordered list of all parsed blocks (plates, cuvette sets,
  groups).
- `project.plates`: plate blocks only (`SoftMaxPro_Plate_*`).
- `project.cuvette_sets`: cuvette-set blocks only (`SoftMaxPro_CuvetteSet`).
- `project.groups`: group blocks only (`SoftMaxPro_Group`).
- `project.notes`: list of parsed note dicts (`{"experiment", "name", "text"}`)
  from `.sda` (empty list for `.txt`).
- `project.experiments`: ordered list of unique experiment names present in the
  project (empty list for `.txt`).
- `project.experiment(name) -> SoftMaxPro_Project`: returns a filtered
  `SoftMaxPro_Project` containing only blocks and notes from `name` (raises
  `KeyError` if not found).
- `project.plate_name`: list of plate names (backwards compatible).
- `project.cuvette_set_names`: list of cuvette-set names.
- `project.group_names`: list of group names.
- `project.block_names`: list of all block names in order.
- `project.metadata`: list of plate metadata dicts (backwards compatible) and
  `project.project_metadata`: document-level metadata dict (document name,
  source format, source path, GUID, etc.).
- `project.group(name) -> SoftMaxPro_Group`: lookup by group name.
- `project[key]`: unified lookup across `plates`, `cuvette_sets`, and `groups`
  by canonical name; raises `KeyError` listing available names on miss.

### 2. `SoftMaxPro_CuvetteData` and `SoftMaxPro_CuvetteSet`

`SoftMaxPro_CuvetteData` (`ContinuousSignal1D`):

- Preserves `from_clipboard(txt=..., text=..., section="Raw-Ref", mode="OD")`
  and `_extra_metadata` unchanged.
- Adds a shared factory `from_spectrum(wavelengths, values, *, name, section="Raw-Ref", mode="OD", metadata=None)`
  used by both `from_clipboard` and `SoftMaxPro_CuvetteSet`.
- Exposes `.metadata` property backed by `_extra_metadata`.

`SoftMaxPro_CuvetteSet` (`ContinuousSignal1DCollection`):

- Represents one `SerializableCuvetteSetSectionData` section (1 or many
  cuvettes, e.g. `["A1"]` or `["A1", ..., "A12", "B1", ..., "B9"]`).
- Collection `name` is the canonical block name (e.g. `"enzyme-pre/capped"`).
- Signals are `SoftMaxPro_CuvetteData` objects named by their cuvette ID
  (`"A1"`, `"A2"`, ..., `"B9"`), sharing the exact same indexing and plotting UX
  as `SoftMaxPro_Plate_Spectrum`.
- Axis annotation: `Wavelength (nm)`; value annotation: `Absorbance (OD) (cm⁻¹)`
  for `mode="OD"` or `Transmission (%)` for `mode="Transmission"`.
- Stores underlying `wavelengths`, `raw_matrix` (`(n_points, n_cuvettes)`), and
  optional `ref_matrix` (`(n_points, n_cuvettes)`) so view switching requires no
  file re-reading:
  - `cuvette_set.section`: current section (`"Raw-Ref"`, `"Raw"`, or `"Ref"`).
  - `cuvette_set.mode`: current mode (`"OD"` or `"Transmission"`).
  - `cuvette_set.view(section=None, mode=None) -> SoftMaxPro_CuvetteSet`:
    returns a new `SoftMaxPro_CuvetteSet` for the requested track and mode:
    - `"Raw-Ref"`: `raw - ref` (falls back to `raw` with a warning if no Ref
      track exists),
    - `"Raw"`: `raw`,
    - `"Ref"`: `ref` (raises `ValueError` if no Ref track exists),
    - `"OD"`: absorbance values as stored,
    - `"Transmission"`: `100.0 * 10.0 ** (-od)`.
  - Convenience properties: `.raw` (`view(section="Raw")`), `.ref`
    (`view(section="Ref")`), `.raw_ref` (`view(section="Raw-Ref")`).
- Template sample groupings:
  - `cuvette_set.template`: list of assignment dicts
    `{"group": str, "sample": str, "wells": list[str]}` (also mirrored in
    `cuvette_set.metadata["template"]`).
  - `cuvette_set.samples`: `dict[str, list[str]]` mapping sample name to its
    ordered cuvette IDs (e.g. `{"pre": ["A1", "A2", "A3"], "post-0m": ["A4", "A5", "A6"], ...}`).
  - `cuvette_set.sample(name) -> SoftMaxPro_CuvetteSet`: returns a filtered
    `SoftMaxPro_CuvetteSet` containing only the cuvettes assigned to `name`,
    retaining their Raw/Ref matrices so `.raw`, `.ref`, `.view()`,
    `.average_similar_signals()`, and `.plot()` all work seamlessly.
- `cuvette_set.metadata`: dict including `name`, `experiment`, `section_name`,
  `method` (`"Spectrum"`), `read_mode` (the instrument read mode from the
  `.sda` `ReaderSettings`, e.g. `"Absorbance"`, `"Fluorescence"`,
  `"Luminescence"`), `wavelength_min`, `wavelength_max`,
  `wavelength_interval`, `data_point_num`, `cuvette_count`, `device_info`,
  `temperature_info`, `read_details`, `cuvettes` (per-cuvette
  timestamps/temperature/device info), and `template`.
  Note: `metadata["mode"]` is the *view* mode (`"OD"` or `"Transmission"`,
  written by `SoftMaxPro_CuvetteSet.from_arrays`); the instrument read mode
  lives under `metadata["read_mode"]` so the two never collide.

### 3. `SoftMaxPro_Group` from `.sda`

Reuses `SoftMaxPro_Group(name, data, columns, summaries)` with optional
`metadata: dict = field(default_factory=dict)`:

- `name`: `"{experiment}/{group_name}"` (e.g. `"enzyme-pre/Peak"`).
- `columns`: DataFrame with columns `["Column", "Formula Name", "Formula",
  "Precision", "Notation"]` matching `.txt` `Group Column` schema.
- `data`: DataFrame of `["Sample", "Well"]` rows derived from the experiment's
  template assignments for that group (empty DataFrame if no wells are assigned;
  no formula evaluation is performed).
- `summaries`: empty DataFrame.
- `metadata`: `{"experiment", "section_name", "group_type", "samples",
  "source_format": "sda"}`.

### 4. Extensibility for future `.sda` sections

`_sda.py` dispatches section containers through a `SECTION_PARSERS` registry
keyed by SoftMax Pro class name (`SerializableCuvetteSetSectionData`,
`SerializableGroupSectionData`, `SerializableNoteSectionData`). Unknown section
types (such as future `SerializablePlateSectionData` before a fixture is added)
emit a `UserWarning` or are skipped cleanly without crashing the load of other
sections in the same `.sda` file.

## Verification plan

- **Unit tests (synthetic `.sda` fixtures)**:
  - `tests/test_softmax_sda_binary.py`: binary reader round-trip tests for all
    tags, nested `Binary File`, inclusive container lengths, truncated/invalid
    file errors, CuvetteSet/Group/Note extraction, and unknown-section warning
    handling.
  - `tests/test_softmax_cuvette_set.py`: `SoftMaxPro_CuvetteSet` construction,
    `Raw` / `Ref` / `Raw-Ref` arithmetic, `OD` / `Transmission` conversion,
    `.sample()` slicing + view switching, plotting (`Agg`), and shared
    `SoftMaxPro_CuvetteData` parity with `from_clipboard`.
  - `tests/test_softmax_sda_project.py`: `from_file` / `from_sda` / `from_txt`
    dispatch, unconditional `experiment/name` naming, `project.experiment()`,
    `project.cuvette_sets`, `project.groups`, `SoftMaxPro_Group` schema parity
    between `.txt` and `.sda`, plus a real-data verification test against
    `/Users/maxim/Downloads/20261224.sda` (skipped cleanly if absent).
- **Repository guards**:
  - `tests/test_imports.py` (including `SoftMaxPro_CuvetteSet`),
  - `tests/test_docs_size.py`, `tests/test_docs_links.py`,
  - `tests/test_bundle_size.py`, `tests/test_examples_language.py`,
  - full `pytest` suite in both repo `.venv` and `/Applications/DvRazer`.
