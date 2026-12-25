"""SoftMax Pro project reader: unified ``.txt`` / ``.xls`` / ``.sda`` project.

A :class:`SoftMaxPro_Project` is a flat, ordered list of blocks parsed from
any of the supported SoftMax Pro sources:

- ``.txt`` / ``.xls`` exports (UTF-16 LE, ``##BLOCKS=N``) produce plate blocks
  (:class:`SoftMaxPro_Plate_Endpoint`, :class:`SoftMaxPro_Plate_Kinetic`,
  :class:`SoftMaxPro_Plate_Spectrum`) and reduction-group blocks
  (:class:`SoftMaxPro_Group`), with their original block names.
- ``.sda`` native binary protocol-and-data files produce cuvette-set blocks
  (:class:`SoftMaxPro_CuvetteSet`), group blocks (:class:`SoftMaxPro_Group`)
  and note dicts, where every block uses the canonical
  ``"{experiment}/{section_name}"`` name.

Entry points
------------
``from_file`` / ``read_file`` dispatch by file suffix; ``from_sda``,
``from_txt`` and ``from_xls`` (aliases ``read_sda``, ``read_txt``,
``read_xls``) read a specific format.

Lookup
------
``project[name]``, ``project.group(name)`` and ``project.cuvette_set(name)``
find blocks by canonical name; ``project.experiment(name)`` returns a filtered
project with only the blocks and notes of that experiment.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ._sda import (
    CUVETTE_SET_SECTION,
    GROUP_SECTION,
    SdaNode,
    SdaStream,
    _as_stream,
    parse_sda_binary,
    parse_sda_file,
)
from ._txt import split_txt_blocks
from .cuvette import SoftMaxPro_CuvetteSet
from .group import SoftMaxPro_Group
from .plates import (
    SoftMaxPro_Plate,
    SoftMaxPro_Plate_Endpoint,
    SoftMaxPro_Plate_Kinetic,
    SoftMaxPro_Plate_Spectrum,
)

#: File suffixes accepted by :meth:`SoftMaxPro_Project.from_file`.
_DISPATCH_SUFFIXES = (".sda", ".txt", ".xls")


def _block_name(block: Any) -> str:
    """Canonical name of *block*: plate metadata, cuvette-set name or group name."""
    if isinstance(block, (SoftMaxPro_Group, SoftMaxPro_CuvetteSet)):
        return str(block.name)
    metadata = getattr(block, "metadata", None)
    if isinstance(metadata, dict) and metadata.get("plate_name"):
        return str(metadata["plate_name"])
    return str(getattr(block, "name", ""))


def _block_metadata(block: Any) -> dict:
    metadata = getattr(block, "metadata", None)
    return metadata if isinstance(metadata, dict) else {}


@dataclass
class SoftMaxPro_Project:
    """
    An object to read data from Molecular Devices SoftMax Pro software.

    The project is a *flat* ordered list of blocks (``self.blocks``):

    - from ``.txt`` / ``.xls`` exports: plate blocks (``Plate:`` sections) and
      reduction-group blocks (``Group:`` sections), named as in the export;
    - from ``.sda`` native files: :class:`SoftMaxPro_CuvetteSet` blocks,
      :class:`SoftMaxPro_Group` blocks and note dicts, named
      ``"{experiment}/{section_name}"`` unconditionally.

    ``project.experiments`` lists the experiment names of an ``.sda`` project
    (empty for ``.txt``), ``project.experiment(name)`` returns a filtered
    project, and ``project[key]`` looks up a block by canonical name across
    plates, cuvette sets and groups.
    """

    blocks: list[
        SoftMaxPro_Plate_Kinetic
        | SoftMaxPro_Plate_Spectrum
        | SoftMaxPro_Plate_Endpoint
        | SoftMaxPro_CuvetteSet
        | SoftMaxPro_Group
    ] = field(default_factory=list)
    notes: list[dict[str, Any]] = field(default_factory=list)
    project_metadata: dict[str, Any] = field(default_factory=dict)

    # ============================ Entry points ============================

    @classmethod
    def from_txt(cls, txt_file: str | Path) -> "SoftMaxPro_Project":
        """Read a SoftMax Pro ``.txt`` export (UTF-16 LE, ``##BLOCKS=N``)."""
        return cls._from_text_export(txt_file, source_format="txt")

    @classmethod
    def _from_text_export(
        cls,
        txt_file: str | Path,
        *,
        source_format: str,
    ) -> "SoftMaxPro_Project":
        """Parse a SoftMax Pro text export (``.txt`` or ``.xls``)."""
        with open(txt_file, "r", encoding="utf-16le") as f:
            text = f.read()

        blocks = split_txt_blocks(text)
        block_results = []
        for block in blocks:
            block_result = SoftMaxPro_Plate.parse_block(block)
            block_results.append(block_result)

        return cls(
            blocks=block_results,
            project_metadata={
                "source_format": source_format,
                "source_path": str(txt_file),
            },
        )

    @classmethod
    def read_txt(cls, txt_file: str | Path) -> "SoftMaxPro_Project":
        """Alias of :meth:`from_txt` (backwards compatible name)."""
        return cls.from_txt(txt_file=txt_file)

    @classmethod
    def from_xls(cls, xls_file: str | Path) -> "SoftMaxPro_Project":
        """Read a SoftMax Pro ``.xls`` export (same text format as ``.txt``)."""
        return cls._from_text_export(xls_file, source_format="xls")

    @classmethod
    def read_xls(cls, xls_file: str | Path) -> "SoftMaxPro_Project":
        """Alias of :meth:`from_xls` (backwards compatible name)."""
        return cls.from_xls(xls_file=xls_file)

    @classmethod
    def from_sda(
        cls,
        sda_file: str | Path,
        *,
        section: str = "Raw-Ref",
        mode: str = "OD",
    ) -> "SoftMaxPro_Project":
        """Read a SoftMax Pro ``.sda`` native binary file.

        Parameters
        ----------
        sda_file : str | Path
            Path to the ``.sda`` file.
        section : str, default="Raw-Ref"
            Initial track for every :class:`SoftMaxPro_CuvetteSet`:
            ``"Raw-Ref"``, ``"Raw"`` or ``"Ref"``.
        mode : str, default="OD"
            Initial mode for every cuvette set: ``"OD"`` or
            ``"Transmission"``.
        """
        document = parse_sda_file(sda_file)

        blocks: list[Any] = []
        notes: list[dict[str, Any]] = []
        experiments: list[str] = []
        for experiment in document.experiments:
            if experiment.name not in experiments:
                experiments.append(experiment.name)

            # Preserve the original section order of the experiment; the
            # parser keeps cuvette sets and groups in separate lists, so we
            # interleave them by where they appear in the source experiment.
            for cuvette_set in experiment.cuvette_sets:
                blocks.append(
                    _cuvette_set_from_parsed(
                        cuvette_set, section=section, mode=mode
                    )
                )
            for group in experiment.groups:
                blocks.append(SoftMaxPro_Group.from_sda_group(group))
            for note in experiment.notes:
                notes.append(
                    {
                        "experiment": note.experiment,
                        "name": note.name,
                        "text": note.text,
                    }
                )

        blocks = _order_blocks_by_source(sda_file, blocks)

        project_metadata: dict[str, Any] = {
            "source_format": "sda",
            "source_path": document.source_path or str(sda_file),
            "document_name": document.document_name,
            "document_type": document.document_type,
            "document_guid": document.document_guid,
            "original_path": document.original_path,
            "experiments": experiments,
        }
        for key, value in document.metadata.items():
            project_metadata.setdefault(key, value)

        return cls(
            blocks=blocks,
            notes=notes,
            project_metadata=project_metadata,
        )

    @classmethod
    def read_sda(
        cls,
        sda_file: str | Path,
        *,
        section: str = "Raw-Ref",
        mode: str = "OD",
    ) -> "SoftMaxPro_Project":
        """Alias of :meth:`from_sda`."""
        return cls.from_sda(sda_file, section=section, mode=mode)

    @classmethod
    def from_file(cls, path: str | Path, **kwargs: Any) -> "SoftMaxPro_Project":
        """Read a SoftMax Pro file, dispatching by case-insensitive suffix.

        ``.sda`` → :meth:`from_sda` (accepts ``section`` / ``mode``),
        ``.txt`` → :meth:`from_txt`, ``.xls`` → :meth:`from_xls`.
        """
        file_path = Path(path)
        suffix = file_path.suffix.lower()
        if suffix == ".sda":
            return cls.from_sda(file_path, **kwargs)
        if suffix == ".txt":
            if kwargs:
                raise TypeError(
                    f"Unexpected keyword argument(s) {sorted(kwargs)} for a "
                    f".txt SoftMax Pro file."
                )
            return cls.from_txt(file_path)
        if suffix == ".xls":
            if kwargs:
                raise TypeError(
                    f"Unexpected keyword argument(s) {sorted(kwargs)} for an "
                    f".xls SoftMax Pro file."
                )
            return cls.from_xls(file_path)
        raise ValueError(
            f"Unsupported SoftMax Pro file extension {suffix!r} for "
            f"{file_path}; expected one of {list(_DISPATCH_SUFFIXES)}."
        )

    @classmethod
    def read_file(cls, path: str | Path, **kwargs: Any) -> "SoftMaxPro_Project":
        """Alias of :meth:`from_file`."""
        return cls.from_file(path, **kwargs)

    # ============================ Block views ============================

    @property
    def plates(
        self,
    ) -> list[
        SoftMaxPro_Plate_Endpoint | SoftMaxPro_Plate_Kinetic | SoftMaxPro_Plate_Spectrum
    ]:
        """Plate blocks only (``Plate:`` sections)."""
        return [
            block
            for block in self.blocks
            if isinstance(
                block,
                (
                    SoftMaxPro_Plate_Endpoint,
                    SoftMaxPro_Plate_Kinetic,
                    SoftMaxPro_Plate_Spectrum,
                ),
            )
        ]

    @property
    def cuvette_sets(self) -> list[SoftMaxPro_CuvetteSet]:
        """Cuvette-set blocks only (``.sda`` ``CuvetteSet`` sections)."""
        return [
            block for block in self.blocks if isinstance(block, SoftMaxPro_CuvetteSet)
        ]

    @property
    def groups(self) -> list[SoftMaxPro_Group]:
        """Reduction-group blocks only (``Group:`` sections)."""
        return [block for block in self.blocks if isinstance(block, SoftMaxPro_Group)]

    @property
    def experiments(self) -> list[str]:
        """Ordered unique experiment names present in this project.

        Empty for ``.txt`` / ``.xls`` projects (which have no experiment
        hierarchy).
        """
        metadata_experiments = self.project_metadata.get("experiments")
        if metadata_experiments:
            return list(dict.fromkeys(metadata_experiments))
        seen: list[str] = []
        for block in self.blocks:
            experiment = _block_metadata(block).get("experiment")
            if experiment and experiment not in seen:
                seen.append(experiment)
        for note in self.notes:
            experiment = note.get("experiment")
            if experiment and experiment not in seen:
                seen.append(experiment)
        return seen

    def experiment(self, name: str) -> "SoftMaxPro_Project":
        """Return a filtered project with only the blocks/notes of experiment *name*."""
        if name not in self.experiments:
            raise KeyError(
                f"Experiment {name!r} not found in this project. "
                f"Available experiments: {self.experiments}"
            )
        blocks = [
            block
            for block in self.blocks
            if _block_metadata(block).get("experiment") == name
        ]
        notes = [note for note in self.notes if note.get("experiment") == name]
        project_metadata = dict(self.project_metadata)
        project_metadata["experiments"] = [name]
        return SoftMaxPro_Project(
            blocks=blocks,
            notes=notes,
            project_metadata=project_metadata,
        )

    # ============================ Names ============================

    @property
    def metadata(self):
        """Plate metadata dicts only (backwards compatible)."""
        return [block.metadata for block in self.plates]

    @property
    def plate_name(self) -> list[str]:
        return [metadata["plate_name"] for metadata in self.metadata]

    @property
    def cuvette_set_names(self) -> list[str]:
        """Names of cuvette-set blocks, in block order."""
        return [cuvette_set.name for cuvette_set in self.cuvette_sets]

    @property
    def group_names(self) -> list[str]:
        """Names of group blocks, in block order."""
        return [group.name for group in self.groups]

    @property
    def block_names(self) -> list[str]:
        """Canonical names of every block, in block order."""
        return [_block_name(block) for block in self.blocks]

    # ============================ Lookup ============================

    def group(self, name: str) -> SoftMaxPro_Group:
        """Look up a reduction group by its name."""
        for group in self.groups:
            if group.name == name:
                return group
        raise KeyError(
            f"Group {name!r} not found in this project. "
            f"Available groups: {self.group_names}"
        )

    def cuvette_set(self, name: str) -> SoftMaxPro_CuvetteSet:
        """Look up a cuvette set by its canonical name."""
        for cuvette_set in self.cuvette_sets:
            if cuvette_set.name == name:
                return cuvette_set
        raise KeyError(
            f"Cuvette set {name!r} not found in this project. "
            f"Available cuvette sets: {self.cuvette_set_names}"
        )

    def _lookup(self, key: str) -> Any:
        """Return the block whose canonical name is *key*, else raise ``KeyError``."""
        for block in self.blocks:
            if _block_name(block) == key:
                return block
        raise KeyError(
            f"Block {key!r} not found in this project. "
            f"Available blocks: {self.block_names}"
        )

    def __getitem__(self, key: str):
        return self._lookup(key)

    def __contains__(self, key: str) -> bool:
        return key in self.block_names


# ---------------------------------------------------------------------------
# ``.sda`` block conversion helpers
# ---------------------------------------------------------------------------


def _cuvette_metadata_list(parsed: Any) -> list[dict[str, Any]]:
    """Per-cuvette metadata dicts for a parsed ``.sda`` cuvette set."""
    result: list[dict[str, Any]] = []
    for meta in parsed.cuvettes:
        result.append(
            {
                "row": meta.row,
                "col": meta.col,
                "well": meta.well,
                "read_time": meta.read_time,
                "ref_time": meta.ref_time,
                "device_info": meta.device_info,
                "temperature_info": meta.temperature_info,
                "read_details": meta.read_details,
            }
        )
    return result


def _cuvette_set_from_parsed(
    parsed: Any,
    *,
    section: str = "Raw-Ref",
    mode: str = "OD",
) -> SoftMaxPro_CuvetteSet:
    """Convert a :class:`ParsedSdaCuvetteSet` into a :class:`SoftMaxPro_CuvetteSet`."""
    if section == "Raw-Ref" and parsed.ref_values is None:
        # No reference track: start from Raw instead of raising/warning on
        # every load.  ``.raw`` / ``.view(section="Raw-Ref")`` still work.
        section = "Raw"

    template = [
        {
            "group": entry.group,
            "sample": entry.sample,
            "wells": list(entry.wells),
        }
        for entry in parsed.template
    ]
    metadata: dict[str, Any] = {
        "name": parsed.canonical_name,
        "experiment": parsed.experiment,
        "section_name": parsed.name,
        "method": parsed.read_type,
        # ``SoftMaxPro_CuvetteSet.from_arrays`` stores the *view* mode
        # (``"OD"`` / ``"Transmission"``) under ``metadata["mode"]``; the
        # instrument read mode from the ``.sda`` ReaderSettings
        # (``"Absorbance"`` / ``"Fluorescence"`` / ``"Luminescence"``) is kept
        # separately as ``read_mode`` so the two never collide.
        "read_mode": parsed.read_mode,
        "wavelength_min": parsed.metadata.get("wavelength_min", parsed.wavelength_start),
        "wavelength_max": parsed.metadata.get("wavelength_max", parsed.wavelength_stop),
        "wavelength_interval": parsed.metadata.get(
            "wavelength_interval", parsed.wavelength_step
        ),
        "data_point_num": parsed.metadata.get("data_point_num", len(parsed.wavelengths)),
        "cuvette_count": parsed.metadata.get("cuvette_count", len(parsed.well_names)),
        "device_info": parsed.device_info,
        "temperature_info": parsed.temperature_info,
        "read_details": parsed.read_details,
        "cuvettes": _cuvette_metadata_list(parsed),
        "template": template,
        "source_format": "sda",
    }
    for key in ("reader_settings_type", "read_type_code", "read_mode_code"):
        if key in parsed.metadata:
            metadata[key] = parsed.metadata[key]

    return SoftMaxPro_CuvetteSet.from_arrays(
        parsed.wavelengths,
        parsed.raw_values,
        ref_values=parsed.ref_values,
        well_names=parsed.well_names,
        name=parsed.canonical_name,
        section=section,
        mode=mode,
        template=template,
        metadata=metadata,
        cuvette_metadata=_cuvette_metadata_list(parsed),
    )


def _order_blocks_by_source(
    sda_file: str | Path,
    blocks: list[Any],
) -> list[Any]:
    """Interleave cuvette-set and group blocks in their original section order.

    ``parse_sda_file`` returns each experiment's cuvette sets, groups and
    notes in separate lists.  The experiment containers themselves store the
    sections in source order, so we read the ``(section_type, name)`` pairs
    from the raw file to place each block exactly where it appeared.
    """
    order = _source_section_order(sda_file)
    if not order:
        return blocks

    rank: dict[tuple[str, str], int] = {}
    for index, (experiment, section_type, name) in enumerate(order):
        rank.setdefault((experiment, section_type, name), index)

    def sort_key(block: Any) -> int:
        metadata = _block_metadata(block)
        experiment = metadata.get("experiment", "")
        section_name = metadata.get("section_name", "")
        if isinstance(block, SoftMaxPro_CuvetteSet):
            section_type = CUVETTE_SET_SECTION
        elif isinstance(block, SoftMaxPro_Group):
            section_type = GROUP_SECTION
        else:
            return len(order) + len(blocks)
        return rank.get((experiment, section_type, section_name), len(order))

    return sorted(blocks, key=sort_key)


def _source_section_order(sda_file: str | Path) -> list[tuple[str, str, str]]:
    """Return ``(experiment, section_type, section_name)`` pairs in file order."""
    try:
        stream = parse_sda_binary(Path(sda_file).read_bytes())
    except (OSError, ValueError):
        return []

    def _find_document(node: SdaStream) -> SdaNode | None:
        document_node = node.find("Document")
        if document_node is not None:
            return document_node
        for top in node.nodes:
            if top.kind != "container" or not isinstance(top.value, list):
                continue
            for child in top.value:
                embedded = _as_stream(child)
                if embedded is None:
                    continue
                found = _find_document(embedded)
                if found is not None:
                    return found
        # Bare document stream: first container.
        for top in node.nodes:
            if top.kind == "container":
                return top
        return None

    document_node = _find_document(stream)
    if document_node is None or document_node.kind != "container":
        return []
    document_children = document_node.value
    if not isinstance(document_children, list) or len(document_children) < 3:
        return []
    experiments_node = document_children[2]
    result: list[tuple[str, str, str]] = []
    for exp in experiments_node.value if isinstance(experiments_node.value, list) else []:
        if exp.kind != "container" or not isinstance(exp.value, list):
            continue
        children = exp.value
        experiment_name = ""
        if children and children[0].kind == "str":
            experiment_name = str(children[0].value)
        index = 0
        while index + 1 < len(children):
            child = children[index]
            nxt = children[index + 1]
            if (
                child.kind == "str"
                and isinstance(child.value, str)
                and child.value in (CUVETTE_SET_SECTION, GROUP_SECTION)
                and nxt.kind == "container"
                and isinstance(nxt.value, list)
                and nxt.value
                and nxt.value[0].kind == "str"
            ):
                result.append(
                    (experiment_name, str(child.value), str(nxt.value[0].value))
                )
                index += 2
                continue
            index += 1
    return result
