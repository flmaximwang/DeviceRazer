"""SoftMax Pro reduction groups (``Group:`` blocks).

The same :class:`SoftMaxPro_Group` domain model is shared by the ``.txt`` /
``.xls`` export reader (:meth:`SoftMaxPro_Group.parse_block`) and the native
``.sda`` reader (:meth:`SoftMaxPro_Group.from_sda_group`).
"""

from __future__ import annotations

from io import StringIO
from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from ._sda import ParsedSdaGroup


#: Column schema shared with the ``.txt`` ``Group Column`` table.
GROUP_COLUMN_SCHEMA = ["Column", "Formula Name", "Formula", "Precision", "Notation"]


@dataclass
class SoftMaxPro_Group:
    """
    A reduction group in a SoftMax Pro export (a ``Group:`` block).

    SoftMax Pro templates define reduction groups that summarize groups of
    wells.  In a BCA protein-assay export, for example, the file contains a
    ``Standards`` group (the standard curve, with columns such as ``Conc``,
    ``Value`` and ``MeanValue``) and one group per sample (columns such as
    ``Values`` and ``Result`` — the interpolated concentration).

    Attributes
    ----------
    name : str
        The group name, e.g. ``"Standards"`` or a sample name.
    data : pandas.DataFrame
        The parsed per-well data table.  The sample number in the first column
        is forward-filled across replicate wells; purely numeric columns are
        converted to ``float`` while text columns (e.g. well IDs) are kept as
        strings.
    columns : pandas.DataFrame
        The ``Group Column`` formula table (column name, formula name,
        formula, precision, notation) as reported by SoftMax Pro.
    summaries : pandas.DataFrame
        The ``Group Summaries`` rows (empty DataFrame when none are present).
    metadata : dict
        Extra metadata.  Empty for ``.txt`` groups; ``.sda`` groups record
        ``experiment``, ``section_name``, ``group_type``, ``samples`` and
        ``source_format="sda"``.
    """

    name: str
    data: pd.DataFrame
    columns: pd.DataFrame = None
    summaries: pd.DataFrame = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_sda_group(cls, parsed: ParsedSdaGroup) -> "SoftMaxPro_Group":
        """Build a :class:`SoftMaxPro_Group` from a parsed ``.sda`` group section.

        The column table mirrors the ``.txt`` ``Group Column`` schema
        (``Column``, ``Formula Name``, ``Formula``, ``Precision``,
        ``Notation``) so both sources expose the same domain model.  ``data``
        holds the template sample/well assignments; no formula evaluation is
        performed.
        """
        if parsed.columns:
            columns = pd.DataFrame(
                [
                    {
                        "Column": column.column,
                        "Formula Name": column.formula_name,
                        "Formula": column.formula,
                        "Precision": pd.NA,
                        "Notation": pd.NA,
                    }
                    for column in parsed.columns
                ],
                columns=GROUP_COLUMN_SCHEMA,
            )
        else:
            columns = pd.DataFrame(columns=GROUP_COLUMN_SCHEMA)

        if parsed.assignments:
            data = pd.DataFrame(
                [
                    {"Sample": sample, "Well": well}
                    for sample, well in parsed.assignments
                ],
                columns=["Sample", "Well"],
            )
        else:
            data = pd.DataFrame(columns=["Sample", "Well"])

        metadata = dict(parsed.metadata)
        metadata.update(
            {
                "experiment": parsed.experiment,
                "section_name": parsed.name,
                "group_type": parsed.group_type,
                "samples": list(parsed.sample_names),
                "source_format": "sda",
            }
        )

        return cls(
            name=parsed.canonical_name,
            data=data,
            columns=columns,
            summaries=pd.DataFrame(),
            metadata=metadata,
        )

    @classmethod
    def parse_block(cls, textIO: StringIO) -> "SoftMaxPro_Group":
        """
        Parse a ``Group:`` block.

        Block layout::

            Group: <name>
            <column header line>
            <data rows>          # empty first cell = continuation of previous sample
            Group Column ...     # column formula definitions
            Group Summaries      # optional summary rows
            ~End

        Returns
        -------
        SoftMaxPro_Group
        """
        textIO.seek(0)
        first_line = textIO.readline()
        name = first_line.split(":", 1)[1].strip()

        header_line = textIO.readline()
        header = [c.strip() for c in header_line.rstrip("\n").split("\t")]
        while header and header[-1] == "":
            header.pop()

        remaining = textIO.readlines()
        # --- split into data / column-formula / summaries sections ---
        data_lines: list[str] = []
        column_lines: list[str] = []
        summary_lines: list[str] = []
        section = "data"
        for line in remaining:
            stripped = line.rstrip("\n")
            if stripped.startswith("Group Column"):
                section = "columns"
                continue
            if stripped.startswith("Group Summaries"):
                section = "summaries"
                continue
            if stripped.strip() == "":
                continue
            if section == "data":
                data_lines.append(stripped)
            elif section == "columns":
                column_lines.append(stripped)
            else:
                summary_lines.append(stripped)

        rows = []
        for line in data_lines:
            cells = [c.strip() for c in line.split("\t")]
            cells = (cells + [""] * len(header))[: len(header)]
            rows.append(cells)
        data = pd.DataFrame(rows, columns=header)
        data = data.replace("", pd.NA)
        if header:
            data[header[0]] = data[header[0]].ffill()
        for col in data.columns:
            data[col] = cls._coerce_numeric(data[col])

        # --- Group Column section ---
        columns = pd.DataFrame()
        if column_lines:
            col_header = GROUP_COLUMN_SCHEMA
            col_rows = []
            for line in column_lines:
                cells = line.split("\t")
                cells = (cells + [""] * len(col_header))[: len(col_header)]
                col_rows.append(cells)
            columns = pd.DataFrame(col_rows, columns=col_header)
            columns = columns.replace("", pd.NA)
            for col in columns.columns:
                columns[col] = cls._coerce_numeric(columns[col])

        # --- Group Summaries section ---
        summaries = pd.DataFrame()
        if summary_lines:
            max_cells = max(len(l.split("\t")) for l in summary_lines)
            sum_rows = []
            for line in summary_lines:
                cells = line.split("\t")
                cells = (cells + [""] * max_cells)[:max_cells]
                sum_rows.append(cells)
            summaries = pd.DataFrame(sum_rows)

        return cls(name=name, data=data, columns=columns, summaries=summaries)

    @staticmethod
    def _coerce_numeric(series: pd.Series) -> pd.Series:
        """Convert a column to numeric only if every value is numeric, so text
        columns (e.g. well IDs like ``A4``) are preserved."""
        nonempty = series.dropna()
        if nonempty.empty:
            return series
        try:
            converted = pd.to_numeric(nonempty)
        except (ValueError, TypeError):
            return series
        if converted.notna().all():
            return converted.reindex(series.index)
        return series
