"""SoftMax Pro UTF-16 LE ``.txt`` / ``.xls`` block and clipboard text helpers.

The SoftMax Pro text export is a UTF-16 LE file that starts with
``##BLOCKS=N`` and contains ``N`` blocks, each terminated by a line starting
with ``~End``.  A block is either a ``Plate:`` read (Endpoint, Kinetic or
Spectrum) or a ``Group:`` reduction-table section.

Clipboard / pasted single-cuvette text uses a different layout: several
tab-separated sections separated by blank lines, where the first line of each
section is the header whose first column names the section (``Wavelength``,
``Ref`` or ``Raw-Ref``).
"""

import re
from io import StringIO


def split_txt_blocks(text: str) -> list[StringIO]:
    """Split a UTF-16 LE ``##BLOCKS=N`` text export into per-block streams.

    Each returned :class:`io.StringIO` contains the lines of one block up to
    (but not including) the terminating ``~End`` line.  The stream position is
    reset to 0 so it can be passed straight to ``parse_block``.
    """
    lines = text.splitlines(keepends=True)
    if not lines:
        raise ValueError("Empty SoftMax Pro text export.")
    match = re.search(r"##BLOCKS= (\d+).*", lines[0])
    if match is None:
        raise ValueError(f"Missing '##BLOCKS=N' header in: {lines[0]!r}")
    block_num = int(match.group(1))

    blocks: list[StringIO] = []
    index = 1
    while len(blocks) < block_num:
        block = StringIO()
        while index < len(lines):
            line = lines[index]
            index += 1
            if line.startswith("~End"):
                break
            block.write(line)
        blocks.append(block)

    for block in blocks:
        block.seek(0)
    return blocks


def parse_txt_blocks(text: str, parse_block):
    """Parse every block of a ``.txt`` export using ``parse_block``.

    ``parse_block`` is the callable that turns one block stream into a plate or
    group object (``SoftMaxPro_Plate.parse_block``).  It is passed in to avoid
    a circular import between this module and the plate/group models.
    """
    return [parse_block(block) for block in split_txt_blocks(text)]


def split_clipboard_sections(text: str) -> dict[str, list[str]]:
    """Split pasted single-cuvette text into ``{section_name: lines}``.

    Sections are separated by blank lines; the first line of each section is
    its header and the first tab-separated field of that header names the
    section (e.g. ``Wavelength``, ``Ref``, ``Raw-Ref``).  The header line is
    kept as the first line of the section.
    """
    sections: dict[str, list[str]] = {}
    current_name: str | None = None
    current_lines: list[str] = []

    for line in text.splitlines():
        stripped = line.rstrip("\n\r")
        if stripped == "":
            if current_name is not None and current_lines:
                sections[current_name] = current_lines
                current_name = None
                current_lines = []
            continue
        if current_name is None:
            # First line is the header -> first column is the section name.
            header_parts = stripped.split("\t")
            current_name = header_parts[0].strip()
            current_lines = [stripped]
        else:
            current_lines.append(stripped)

    # Flush the final section.
    if current_name is not None and current_lines:
        sections[current_name] = current_lines
    return sections
