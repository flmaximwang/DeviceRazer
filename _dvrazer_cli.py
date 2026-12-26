"""Fast, stdlib-only command line interface for ``dvrazer``.

The entry point is intentionally import-light: it resolves the bundled docs
and examples through :func:`importlib.util.find_spec` without executing
``dvrazer/__init__.py`` (so ``numpy``, ``pandas``, ``matplotlib``, ``scipy``
and friends are not imported for ``docs``, ``examples``, ``path``, ``info`` or
``--version``).  Only ``dvrazer inspect`` imports the parser for the matched
file format, lazily, inside the per-format helper.

Subcommands
-----------
- ``dvrazer info [--json]``
- ``dvrazer path <docs|examples|python>``
- ``dvrazer docs [topic] [--search <query>] [--json]``
- ``dvrazer examples [target] [--copy-to <dir>] [--force] [--json]``
- ``dvrazer inspect <file> [--format auto|...] [--json]``
"""

from __future__ import annotations

import argparse
import ast
import importlib.metadata
import importlib.util
import json
import pathlib
import re
import shutil
import sys
import tomllib

__all__ = ["main"]

_BUNDLE_KINDS: tuple[str, ...] = ("docs", "examples")


class _CliError(Exception):
    """A user-facing error that should be printed to stderr and exit with 1."""


# ---------------------------------------------------------------------------
# Bundle / version discovery (mirrors ``dvrazer/bundle.py`` without importing)
# ---------------------------------------------------------------------------


def _package_dir() -> pathlib.Path | None:
    """Directory of the installed ``dvrazer`` package, found without importing it."""
    spec = importlib.util.find_spec("dvrazer")
    if spec is None:
        return None
    locations = spec.submodule_search_locations
    if not locations:
        return None
    return pathlib.Path(next(iter(locations)))


def _find_bundle_dir(kind: str) -> pathlib.Path:
    """Locate the bundled ``docs`` / ``examples`` directory.

    Resolution order mirrors :func:`dvrazer.bundle_path`:

    1. ``<package>/_bundle/<kind>`` (installed wheel / ``uv tool``);
    2. walk up from the package directory (and this script's directory)
       looking for ``pyproject.toml`` next to ``<kind>/`` (development
       checkout);
    3. raise :class:`FileNotFoundError`.
    """
    if kind not in _BUNDLE_KINDS:
        raise ValueError(
            f"unknown bundle kind {kind!r}; valid kinds are: "
            + ", ".join(repr(k) for k in _BUNDLE_KINDS)
        )

    package_dir = _package_dir()
    if package_dir is not None:
        installed = package_dir / "_bundle" / kind
        if installed.is_dir():
            return installed

    roots: list[pathlib.Path] = []
    if package_dir is not None:
        roots.append(package_dir.resolve())
    roots.append(pathlib.Path(__file__).resolve().parent)
    for root in roots:
        for candidate_root in (root, *root.parents):
            if (
                (candidate_root / "pyproject.toml").is_file()
                and (candidate_root / kind).is_dir()
            ):
                return candidate_root / kind

    raise FileNotFoundError(
        f"the dvrazer {kind!r} bundle was not found; looked for an installed "
        f"copy at dvrazer/_bundle/{kind} and for a development checkout at "
        f"<project-root>/{kind}."
    )


def _get_version() -> str:
    """Installed ``dvrazer`` version, falling back to ``pyproject.toml``."""
    try:
        return importlib.metadata.version("dvrazer")
    except importlib.metadata.PackageNotFoundError:
        pass
    roots: list[pathlib.Path] = []
    package_dir = _package_dir()
    if package_dir is not None:
        roots.append(package_dir.resolve())
    roots.append(pathlib.Path(__file__).resolve().parent)
    for root in roots:
        for candidate_root in (root, *root.parents):
            pyproject = candidate_root / "pyproject.toml"
            if pyproject.is_file():
                try:
                    data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
                    version = data.get("project", {}).get("version")
                except (OSError, tomllib.TOMLDecodeError):
                    version = None
                if isinstance(version, str) and version:
                    return version
    return "unknown"


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _relative_posix(path: pathlib.Path, root: pathlib.Path) -> str:
    return path.relative_to(root).as_posix()


def _strip_extension(rel: str, suffix: str) -> str:
    if rel.lower().endswith(suffix.lower()):
        return rel[: -len(suffix)]
    return rel


def _markdown_title(text: str) -> str:
    """First ``#`` heading of a Markdown document (or an empty string)."""
    for line in text.splitlines():
        match = re.match(r"^\s{0,3}#{1,6}\s+(.*?)\s*#*\s*$", line)
        if match:
            return match.group(1).strip()
    return ""


def _python_title(text: str) -> str:
    """First line of a Python module docstring, with a safe fallback."""
    try:
        docstring = ast.get_docstring(ast.parse(text))
    except (SyntaxError, ValueError):
        docstring = None
    if docstring:
        for line in docstring.splitlines():
            if line.strip():
                return line.strip()
    for line in text.splitlines():
        match = re.match(r"^\s*#\s*(.*)$", line)
        if match and match.group(1).strip():
            return match.group(1).strip()
    return ""


def _print_json(value: object) -> None:
    print(json.dumps(value, indent=2, ensure_ascii=False))


def _human_size(value: object) -> str:
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return f"{value:g}"
    return str(value)


def _visible_text(value: object) -> str:
    """Render a list/dict compactly for human-readable output."""
    if isinstance(value, dict):
        return ", ".join(f"{key}={_visible_text(item)}" for key, item in value.items())
    if isinstance(value, (list, tuple, set)):
        return ", ".join(_visible_text(item) for item in value)
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "yes" if value else "no"
    return _human_size(value)


# ---------------------------------------------------------------------------
# ``dvrazer info`` / ``dvrazer path``
# ---------------------------------------------------------------------------


def _collect_info() -> dict[str, str]:
    docs = _find_bundle_dir("docs")
    examples = _find_bundle_dir("examples")
    return {
        "version": _get_version(),
        "python": sys.executable,
        "docs": str(docs),
        "examples": str(examples),
    }


def _cmd_info(args: argparse.Namespace) -> int:
    info = _collect_info()
    if args.json:
        _print_json(info)
    else:
        width = max(len(key) for key in info)
        for key, value in info.items():
            print(f"{key.ljust(width)}  {value}")
    return 0


def _cmd_path(args: argparse.Namespace) -> int:
    target = args.target
    if target == "python":
        resolved = pathlib.Path(sys.executable)
    else:
        resolved = _find_bundle_dir(target)
    print(str(resolved))
    return 0


# ---------------------------------------------------------------------------
# ``dvrazer docs``
# ---------------------------------------------------------------------------


def _doc_entries(docs_dir: pathlib.Path) -> list[dict[str, str]]:
    entries: list[dict[str, str]] = []
    for path in sorted(docs_dir.rglob("*.md")):
        if not path.is_file():
            continue
        rel = _relative_posix(path, docs_dir)
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
        entries.append({"path": rel, "title": _markdown_title(text)})
    entries.sort(key=lambda item: item["path"])
    return entries


def _resolve_doc(docs_dir: pathlib.Path, topic: str) -> dict[str, str]:
    """Resolve a docs ``topic`` by exact path, extensionless path, or unique stem."""
    entries = _doc_entries(docs_dir)
    by_path = {entry["path"]: entry for entry in entries}
    normalized = topic.replace("\\", "/").strip("/")

    files: list[dict[str, str]] = []
    if normalized in by_path:
        files = [by_path[normalized]]
    else:
        extensionless = {
            _strip_extension(entry["path"], ".md"): entry for entry in entries
        }
        if normalized in extensionless:
            files = [extensionless[normalized]]
        else:
            lowered = normalized.lower() + ".md"
            matches = [
                entry
                for entry in entries
                if pathlib.PurePosixPath(entry["path"]).stem == normalized
                or entry["path"].lower() == lowered
            ]
            if not matches:
                matches = [
                    entry
                    for entry in entries
                    if pathlib.PurePosixPath(entry["path"]).stem.lower()
                    == normalized.lower()
                ]
            files = matches

    if not files:
        candidates = [entry["path"] for entry in entries]
        raise _CliError(
            f"no documentation page matches {topic!r}; available pages: "
            + ", ".join(candidates)
        )
    if len(files) > 1:
        candidates = [entry["path"] for entry in files]
        raise _CliError(
            f"documentation topic {topic!r} is ambiguous; matching pages: "
            + ", ".join(candidates)
        )
    return files[0]


def _search_docs(docs_dir: pathlib.Path, query: str) -> list[dict[str, object]]:
    needle = query.lower()
    matches: list[dict[str, object]] = []
    for path in sorted(docs_dir.rglob("*.md")):
        if not path.is_file():
            continue
        rel = _relative_posix(path, docs_dir)
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line_no, line in enumerate(text.splitlines(), start=1):
            if needle in line.lower():
                matches.append({"path": rel, "line": line_no, "text": line})
    return matches


def _cmd_docs(args: argparse.Namespace) -> int:
    docs_dir = _find_bundle_dir("docs")

    if args.search is not None:
        matches = _search_docs(docs_dir, args.search)
        if args.json:
            _print_json(matches)
        elif matches:
            for match in matches:
                print(f"{match['path']}:{match['line']}: {match['text']}")
        else:
            print(f"no documentation matches for {args.search!r}")
        return 0

    if args.topic is None:
        entries = _doc_entries(docs_dir)
        if args.json:
            _print_json(entries)
        else:
            for entry in entries:
                title = entry["title"] or "(untitled)"
                print(f"{entry['path']}  {title}")
        return 0

    entry = _resolve_doc(docs_dir, args.topic)
    content = (docs_dir / entry["path"]).read_text(encoding="utf-8", errors="replace")
    if args.json:
        _print_json(
            {"path": entry["path"], "title": entry["title"], "content": content}
        )
    else:
        sys.stdout.write(content)
        if content and not content.endswith("\n"):
            sys.stdout.write("\n")
    return 0


# ---------------------------------------------------------------------------
# ``dvrazer examples``
# ---------------------------------------------------------------------------

_EXPLICIT_TAGS_RE = re.compile(r"^\s*Tags\s*:\s*(.+)$", re.IGNORECASE)

_HEURISTIC_SOURCE_TAGS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("plot", re.compile(r"\.plot\s*\(|\.plot_at\s*\(")),
    ("average", re.compile(r"\baverage(?:_similar_signals)?\s*\(")),
    ("std-band", re.compile(r"\bvalue_std\b", re.IGNORECASE)),
    ("peak", re.compile(r"\bplot_peak_at\b|\bget_peak_between\b|\bpeaks?\b", re.IGNORECASE)),
    ("cv", re.compile(r"(?:^|/|\b)cv(?:/|\b)|\bcyclic voltammetry\b", re.IGNORECASE)),
    ("eis", re.compile(r"(?:^|/|\b)eis(?:/|\b)|\bimpedance\b", re.IGNORECASE)),
    ("plate", re.compile(r"\bplate\b|microplate", re.IGNORECASE)),
    ("kinetics", re.compile(r"\bkinetics?\b", re.IGNORECASE)),
    ("spectrum", re.compile(r"\bspectr(?:um|al|a)\b", re.IGNORECASE)),
    ("sda", re.compile(r"\.sda\b|\bsda\b", re.IGNORECASE)),
    ("csv", re.compile(r"\bto_csv\b|\bfrom_csv\b|2csv|\.csv\b", re.IGNORECASE)),
    ("hplc", re.compile(r"\bhplc\b", re.IGNORECASE)),
    ("chromatography", re.compile(r"\bchromatograph", re.IGNORECASE)),
)
_SEC_PATH_RE = re.compile(r"(?:^|/|_|\b)sec(?:\.py|/|_|\b)", re.IGNORECASE)
_SEC_TEXT_RE = re.compile(r"\bSEC\b")


def _extract_docstring_tags(text: str) -> list[str]:
    """Parse explicit ``Tags: a, b, c`` lines from a Python module docstring."""
    try:
        docstring = ast.get_docstring(ast.parse(text))
    except (SyntaxError, ValueError):
        docstring = None
    if not docstring:
        return []
    tags: list[str] = []
    seen: set[str] = set()
    for line in docstring.splitlines():
        match = _EXPLICIT_TAGS_RE.match(line)
        if not match:
            continue
        for raw in match.group(1).split(","):
            tag = raw.strip().lower()
            if tag and tag not in seen:
                seen.add(tag)
                tags.append(tag)
    return tags


def _example_tags(rel_path: str, text: str) -> list[str]:
    """Extract explicit docstring tags or derive stdlib capability heuristics."""
    explicit = _extract_docstring_tags(text)
    if explicit:
        return explicit

    combined = f"{rel_path}\n{text}"
    tags: list[str] = []
    for tag, pattern in _HEURISTIC_SOURCE_TAGS:
        target = text if tag in ("plot", "average", "std-band", "peak") else combined
        if pattern.search(target):
            tags.append(tag)
    if _SEC_PATH_RE.search(rel_path) or _SEC_TEXT_RE.search(text):
        tags.append("sec")
    return sorted(set(tags))


def _example_entries(examples_dir: pathlib.Path) -> list[dict[str, object]]:
    entries: list[dict[str, object]] = []
    for path in sorted(examples_dir.rglob("*.py")):
        if not path.is_file():
            continue
        rel = _relative_posix(path, examples_dir)
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
        entries.append(
            {
                "path": rel,
                "instrument": rel.split("/", 1)[0],
                "title": _python_title(text),
                "tags": _example_tags(rel, text),
            }
        )
    entries.sort(key=lambda item: str(item["path"]))
    return entries


def _normalize_name(value: str) -> str:
    return value.strip().lower().replace("-", "_")


def _filter_example_entries(
    examples_dir: pathlib.Path,
    entries: list[dict[str, object]],
    *,
    instrument: str | None = None,
    tags: list[str] | None = None,
    search: str | None = None,
) -> list[dict[str, object]]:
    filtered = list(entries)

    if instrument is not None:
        wanted = _normalize_name(instrument)
        filtered = [
            entry
            for entry in filtered
            if _normalize_name(str(entry["instrument"])) == wanted
            or _normalize_name(str(entry["instrument"])).startswith(wanted)
        ]

    if tags:
        wanted_tags = [
            token.strip().lower()
            for raw in tags
            for token in raw.split(",")
            if token.strip()
        ]
        if wanted_tags:
            filtered = [
                entry
                for entry in filtered
                if all(
                    wanted in {str(tag).lower() for tag in entry.get("tags", ())}
                    for wanted in wanted_tags
                )
            ]

    if search is not None:
        needle = search.lower()
        matched: list[dict[str, object]] = []
        for entry in filtered:
            haystack = " ".join(
                [
                    str(entry["path"]),
                    str(entry["title"]),
                    " ".join(str(tag) for tag in entry.get("tags", ())),
                ]
            ).lower()
            if needle in haystack:
                matched.append(entry)
                continue
            try:
                source = (examples_dir / str(entry["path"])).read_text(
                    encoding="utf-8", errors="replace"
                )
            except OSError:
                source = ""
            if needle in source.lower():
                matched.append(entry)
        filtered = matched

    return filtered


def _format_example_entry(entry: dict[str, object]) -> str:
    title = str(entry["title"] or "(untitled)")
    tags = entry.get("tags") or []
    if tags:
        tag_list = ", ".join(str(tag) for tag in tags)
        return f"{entry['path']}  [{tag_list}]  {title}"
    return f"{entry['path']}  {title}"


def _print_example_list(
    entries: list[dict[str, object]], *, as_json: bool, filtered: bool
) -> None:
    if as_json:
        _print_json(entries)
    elif entries:
        for entry in entries:
            print(_format_example_entry(entry))
    elif filtered:
        print("no examples match the given filters")


def _resolve_example(
    examples_dir: pathlib.Path, target: str
) -> tuple[str, object]:
    """Resolve ``target`` to a script (``dict``) or a directory filter (``list``).

    Returns ``("script", entry)`` or ``("directory", [entries...])``.
    """
    entries = _example_entries(examples_dir)
    normalized = target.replace("\\", "/").strip("/")
    by_path = {str(entry["path"]): entry for entry in entries}

    if normalized in by_path:
        return "script", by_path[normalized]

    without_suffix = normalized[:-3] if normalized.lower().endswith(".py") else normalized
    extensionless = {
        _strip_extension(str(entry["path"]), ".py"): entry for entry in entries
    }
    if without_suffix in extensionless:
        return "script", extensionless[without_suffix]

    # Directory prefix, e.g. ``softmax_pro`` or ``softmax_pro/cuvette``.
    lowered_dir = normalized.lower()
    subtree = [
        entry
        for entry in entries
        if str(entry["path"]).lower().startswith(lowered_dir + "/")
    ]
    if subtree:
        return "directory", subtree

    # Unique stem match (``example`` matches several scripts -> ambiguous).
    matches = [
        entry
        for entry in entries
        if pathlib.PurePosixPath(str(entry["path"])).stem == normalized
    ]
    if not matches:
        matches = [
            entry
            for entry in entries
            if pathlib.PurePosixPath(str(entry["path"])).stem.lower() == lowered_dir
        ]
    if len(matches) == 1:
        return "script", matches[0]
    if len(matches) > 1:
        candidates = [str(entry["path"]) for entry in matches]
        raise _CliError(
            f"example target {target!r} is ambiguous; matching scripts: "
            + ", ".join(candidates)
        )

    candidates = [str(entry["path"]) for entry in entries]
    raise _CliError(
        f"no example matches {target!r}; available examples: " + ", ".join(candidates)
    )


def _copy_example(
    examples_dir: pathlib.Path,
    entry: dict[str, object],
    copy_to: pathlib.Path,
    force: bool,
) -> list[pathlib.Path]:
    """Copy one example script (and its sibling ``data/``) into ``copy_to``."""
    source = examples_dir / str(entry["path"])
    destination_dir = copy_to
    destination_dir.mkdir(parents=True, exist_ok=True)

    destination = destination_dir / source.name
    data_source = source.parent / "data"
    data_destination = destination_dir / "data"

    conflicts: list[pathlib.Path] = []
    if destination.exists():
        conflicts.append(destination)
    if data_source.is_dir() and data_destination.exists():
        conflicts.append(data_destination)
    if conflicts and not force:
        raise _CliError(
            "refusing to overwrite existing path(s) without --force: "
            + ", ".join(str(path) for path in conflicts)
        )

    copied: list[pathlib.Path] = []
    shutil.copy2(source, destination)
    copied.append(destination)
    if data_source.is_dir():
        if data_destination.exists():
            if data_destination.is_dir():
                shutil.rmtree(data_destination)
            else:
                data_destination.unlink()
        shutil.copytree(data_source, data_destination)
        copied.append(data_destination)
    return copied


def _cmd_examples(args: argparse.Namespace) -> int:
    examples_dir = _find_bundle_dir("examples")

    if args.print_script and args.copy_to is not None:
        raise _CliError("--print and --copy-to cannot be used together")

    has_filters = any(
        (args.search is not None, args.instrument is not None, bool(args.tag))
    )

    if args.target is None:
        if args.print_script:
            raise _CliError("--print requires an example script target")
        entries = _example_entries(examples_dir)
        if has_filters:
            entries = _filter_example_entries(
                examples_dir,
                entries,
                instrument=args.instrument,
                tags=args.tag,
                search=args.search,
            )
        _print_example_list(entries, as_json=args.json, filtered=has_filters)
        return 0

    kind, resolved = _resolve_example(examples_dir, args.target)
    if kind == "directory":
        if args.print_script:
            raise _CliError(
                f"--print requires a single script target, not directory {args.target!r}"
            )
        entries = resolved
        assert isinstance(entries, list)
        if has_filters:
            entries = _filter_example_entries(
                examples_dir,
                entries,
                instrument=args.instrument,
                tags=args.tag,
                search=args.search,
            )
        _print_example_list(entries, as_json=args.json, filtered=has_filters)
        return 0

    entry = resolved
    assert isinstance(entry, dict)
    if args.copy_to is not None:
        copied = _copy_example(
            examples_dir, entry, pathlib.Path(args.copy_to).expanduser(), args.force
        )
        if args.json:
            _print_json({"copied": [str(path) for path in copied]})
        else:
            for path in copied:
                print(str(path))
        return 0

    content = (examples_dir / str(entry["path"])).read_text(
        encoding="utf-8", errors="replace"
    )
    if args.json:
        _print_json(
            {
                "path": entry["path"],
                "title": entry["title"],
                "tags": entry["tags"],
                "content": content,
            }
        )
    else:
        sys.stdout.write(content)
        if content and not content.endswith("\n"):
            sys.stdout.write("\n")
    return 0


# ---------------------------------------------------------------------------
# ``dvrazer inspect``
# ---------------------------------------------------------------------------

_FORMATS: tuple[str, ...] = (
    "auto",
    "softmax",
    "chi650f",
    "nanodrop",
    "unicorn7",
    "cary",
    "multiscan",
)


def _read_header_lines(path: pathlib.Path, limit: int = 4096) -> str:
    """Decode a lightweight prefix of a file (UTF-16 LE or UTF-8/ASCII)."""
    with path.open("rb") as handle:
        head = handle.read(limit)
    if head.startswith(b"\xff\xfe"):
        return head.decode("utf-16", errors="replace")
    if head.startswith(b"\xfe\xff"):
        return head.decode("utf-16", errors="replace")
    if head.startswith(b"\xef\xbb\xbf"):
        return head.decode("utf-8-sig", errors="replace")
    return head.decode("utf-8", errors="replace")


def _decode_utf16_lines(path: pathlib.Path, limit: int = 8192) -> str | None:
    """Return the prefix of a UTF-16 LE text file, or ``None`` when it is not one."""
    with path.open("rb") as handle:
        head = handle.read(limit)
    if not head:
        return None
    # UTF-16 LE files start with a BOM or have NUL bytes in every ASCII code unit.
    if head.startswith(b"\xff\xfe"):
        return head.decode("utf-16", errors="replace")
    if len(head) >= 4 and head[1::2].count(0) > len(head) // 4:
        return head.decode("utf-16-le", errors="replace")
    return None


def _detect_format(path: pathlib.Path) -> str:
    """Inspect extension + lightweight header bytes to pick a parser."""
    suffix = path.suffix.lower()

    if suffix == ".sda":
        return "softmax"

    if suffix == ".bin":
        return "chi650f"

    if suffix == ".tsv":
        return "nanodrop"

    if suffix == ".csv":
        return "cary"

    with path.open("rb") as handle:
        head = handle.read(64)
    if head.startswith(b"\x0bBinary File"):
        return "softmax"

    utf16 = _decode_utf16_lines(path)
    if utf16 is not None:
        stripped = utf16.lstrip("\ufeff")
        if stripped.startswith("##BLOCKS="):
            return "softmax"
        if stripped.startswith("Chrom."):
            return "unicorn7"

    text = _read_header_lines(path)
    if suffix == ".xls":
        if "##BLOCKS=" in text:
            return "softmax"
        return "softmax"

    if suffix == ".txt":
        if "##BLOCKS=" in text:
            return "softmax"
        if "Potential/V" in text or "Freq/Hz" in text:
            return "chi650f"
        if re.search(r"\t1\t2\t3", text):
            return "multiscan"
        if "Chrom." in text:
            return "unicorn7"

    raise _CliError(
        f"could not recognize the format of {path}; pass --format explicitly "
        f"(one of: {', '.join(_FORMATS[1:])})"
    )


def _inspect_softmax_sda(path: pathlib.Path) -> dict[str, object]:
    """Summary for a SoftMax Pro ``.sda`` binary project."""
    from dvrazer.instruments.MolecularDevices.softmax_pro import SoftMaxPro_Project

    project = SoftMaxPro_Project.from_file(path)
    metadata = project.project_metadata

    cuvette_sets: list[dict[str, object]] = []
    for cuvette_set in project.cuvette_sets:
        meta = cuvette_set.metadata or {}
        cuvette_sets.append(
            {
                "name": cuvette_set.name,
                "experiment": meta.get("experiment"),
                "section_name": meta.get("section_name"),
                "read_type": meta.get("method") or meta.get("read_type"),
                "read_mode": meta.get("read_mode"),
                "wavelength_min": meta.get("wavelength_min"),
                "wavelength_max": meta.get("wavelength_max"),
                "wavelength_step": meta.get("wavelength_interval"),
                "data_points": (
                    meta.get("data_point_num")
                    if meta.get("data_point_num") is not None
                    else len(cuvette_set.wavelengths)
                ),
                "cuvette_count": (
                    meta.get("cuvette_count")
                    if meta.get("cuvette_count") is not None
                    else len(cuvette_set.well_names)
                ),
                "wells": list(cuvette_set.well_names),
                "has_ref": bool(cuvette_set.has_ref),
                "samples": cuvette_set.samples,
            }
        )

    groups: list[dict[str, object]] = []
    for group in project.groups:
        meta = group.metadata or {}
        groups.append(
            {
                "name": group.name,
                "experiment": meta.get("experiment"),
                "group_type": meta.get("group_type"),
                "columns": (
                    len(group.columns) if group.columns is not None else 0
                ),
                "assignment_count": len(group.data) if group.data is not None else 0,
            }
        )

    return {
        "format": "softmax_sda",
        "path": str(path),
        "document_name": metadata.get("document_name"),
        "experiments": list(project.experiments),
        "cuvette_sets": cuvette_sets,
        "groups": groups,
        "notes_count": len(project.notes),
    }


def _inspect_softmax_txt(path: pathlib.Path) -> dict[str, object]:
    """Summary for a SoftMax Pro ``.txt`` / ``.xls`` text export."""
    from dvrazer.instruments.MolecularDevices.softmax_pro import SoftMaxPro_Project

    project = SoftMaxPro_Project.from_file(path)

    plates: list[dict[str, object]] = []
    for plate in project.plates:
        meta = plate.metadata or {}
        plate_name = meta.get("plate_name") or getattr(plate, "name", None)
        shape = getattr(plate.data, "shape", None)
        signal_count = len(getattr(plate, "signal_names", []) or [])
        if shape is not None:
            shape_or_signals: object = list(shape)
        else:
            shape_or_signals = signal_count
        plates.append(
            {
                "name": plate_name,
                "method": meta.get("method"),
                "mode": meta.get("mode"),
                "shape": list(shape) if shape is not None else None,
                "signals": signal_count,
                "shape_or_signals": shape_or_signals,
            }
        )

    groups: list[dict[str, object]] = []
    for group in project.groups:
        columns = list(group.data.columns) if group.data is not None else []
        groups.append(
            {
                "name": group.name,
                "rows": len(group.data) if group.data is not None else 0,
                "columns": columns,
            }
        )

    return {
        "format": "softmax_txt",
        "path": str(path),
        "plates": plates,
        "groups": groups,
    }


def _inspect_chi650f(path: pathlib.Path) -> dict[str, object]:
    """Summary for a CHI650F ``.bin`` / ``.txt`` electrochemical export."""
    from dvrazer.instruments.CH_Instruments.chi650f import read_file

    signal = read_file(path)
    metadata = signal.metadata or {}
    parameters = metadata.get("parameters", {}) or {}
    technique = signal.technique or metadata.get("technique")
    data_points = len(signal.data) if signal.data is not None else 0

    summary: dict[str, object] = {
        "format": "chi650f",
        "path": str(path),
        "technique": technique,
        "instrument_model": signal.instrument_model or metadata.get("instrument_model"),
        "timestamp": signal.timestamp or metadata.get("timestamp"),
        "data_points": data_points,
    }
    if technique == "EIS":
        freq_range = parameters.get("measured_freq_range_hz")
        if not freq_range and signal.data is not None and len(signal.data.columns) > 0:
            freqs = signal.data.iloc[:, 0]
            freq_range = [float(freqs.max()), float(freqs.min())]
        summary["freq_range_hz"] = freq_range
    else:
        summary["segments"] = int(signal.n_segments)
    return summary


def _inspect_nanodrop(path: pathlib.Path) -> dict[str, object]:
    """Summary for a NanoDrop 2000 ``.tsv`` export."""
    from dvrazer.instruments.ThermoFisher.nanodrop2000 import Nanodrop2000Workbook

    workbook = Nanodrop2000Workbook.from_tsv(path)
    samples: list[str] = []
    minimum = None
    maximum = None
    for signal in workbook.signals:
        samples.append(signal.name)
        data = signal.data
        if data is None or data.empty:
            continue
        axis = data.iloc[:, 0]
        low, high = float(axis.min()), float(axis.max())
        minimum = low if minimum is None else min(minimum, low)
        maximum = high if maximum is None else max(maximum, high)
    return {
        "format": "nanodrop",
        "path": str(path),
        "sample_count": len(samples),
        "samples": samples,
        "wavelength_range_nm": [minimum, maximum],
    }


def _inspect_unicorn7(path: pathlib.Path) -> dict[str, object]:
    """Summary for a Unicorn 7 ``.txt`` chromatogram export."""
    from dvrazer.instruments.GE_Heathcare.unicorn7 import Unicorn7Project

    chromatograms = Unicorn7Project.read_txt(path)
    return {
        "format": "unicorn7",
        "path": str(path),
        "chromatograms": [
            {
                "name": chromatogram.name,
                "signals": list(chromatogram.signal_names),
            }
            for chromatogram in chromatograms
        ],
    }


def _inspect_cary(path: pathlib.Path) -> dict[str, object]:
    """Summary for an Agilent Cary WinUV ``.csv`` export."""
    from dvrazer.instruments.Agilent.cary_winuv import CaryAbsSpecCollection

    collection = CaryAbsSpecCollection.from_csv(path)
    spectra: list[str] = []
    minimum = None
    maximum = None
    for signal in collection.signals:
        spectra.append(signal.name)
        data = signal.data
        if data is None or data.empty:
            continue
        axis = data.iloc[:, 0]
        low, high = float(axis.min()), float(axis.max())
        minimum = low if minimum is None else min(minimum, low)
        maximum = high if maximum is None else max(maximum, high)
    return {
        "format": "cary",
        "path": str(path),
        "spectrum_count": len(spectra),
        "spectra": spectra,
        "wavelength_range_nm": [minimum, maximum],
    }


def _inspect_multiscan(path: pathlib.Path) -> dict[str, object]:
    """Summary for a Multiskan FC ``.txt`` plate export."""
    from dvrazer.instruments.ThermoFisher.multiscan_fc import MultiWellPlateFC

    plate = MultiWellPlateFC.from_exported_file(path)
    shape = list(plate.data.shape) if plate.data is not None else [0, 0]
    return {
        "format": "multiscan_fc",
        "path": str(path),
        "shape": shape,
        "well_count": int(shape[0] * shape[1]),
    }


_INSPECTORS = {
    "softmax": (_inspect_softmax_sda, _inspect_softmax_txt),
    "chi650f": (_inspect_chi650f,),
    "nanodrop": (_inspect_nanodrop,),
    "unicorn7": (_inspect_unicorn7,),
    "cary": (_inspect_cary,),
    "multiscan": (_inspect_multiscan,),
}


def _inspect_file(path: pathlib.Path, fmt: str) -> dict[str, object]:
    if fmt == "auto":
        fmt = _detect_format(path)

    if fmt == "softmax":
        with path.open("rb") as handle:
            head = handle.read(16)
        suffix = path.suffix.lower()
        if suffix == ".sda" or head.startswith(b"\x0bBinary File"):
            return _inspect_softmax_sda(path)
        return _inspect_softmax_txt(path)

    inspectors = _INSPECTORS.get(fmt)
    if inspectors is None:
        raise _CliError(
            f"unknown format {fmt!r}; valid formats: {', '.join(_FORMATS)}"
        )
    return inspectors[0](path)


def _render_inspect_text(summary: dict[str, object]) -> str:
    """Render an inspect summary as aligned human-readable lines."""
    lines: list[str] = []
    fmt = summary.get("format", "")
    lines.append(f"format: {fmt}")
    lines.append(f"path: {summary.get('path', '')}")

    def key_value(key: str, value: object) -> None:
        if value is None:
            return
        lines.append(f"{key}: {_visible_text(value)}")

    if fmt == "softmax_sda":
        lines.append(f"document: {summary.get('document_name')}")
        experiments = summary.get("experiments") or []
        lines.append(f"experiments ({len(experiments)}): {', '.join(map(str, experiments))}")
        cuvettes = summary.get("cuvette_sets") or []
        lines.append(f"cuvette sets ({len(cuvettes)}):")
        for cuvette in cuvettes:
            lines.append(
                "  "
                + str(cuvette["name"])
                + f"  experiment={cuvette['experiment']}"
                + f"  section={cuvette['section_name']}"
                + f"  mode={cuvette['read_mode']}"
                + f"  wavelength={_human_size(cuvette['wavelength_min'])}-"
                + f"{_human_size(cuvette['wavelength_max'])} nm step "
                + f"{_human_size(cuvette['wavelength_step'])}"
                + f"  points={cuvette['data_points']}"
                + f"  cuvettes={cuvette['cuvette_count']}"
                + f"  ref={'yes' if cuvette['has_ref'] else 'no'}"
            )
            if cuvette["wells"]:
                lines.append(f"    wells: {', '.join(map(str, cuvette['wells']))}")
            samples = cuvette.get("samples") or {}
            if samples:
                lines.append(f"    samples: {_visible_text(samples)}")
        groups = summary.get("groups") or []
        lines.append(f"groups ({len(groups)}):")
        for group in groups:
            lines.append(
                "  "
                + str(group["name"])
                + f"  experiment={group['experiment']}"
                + f"  type={group['group_type']}"
                + f"  columns={group['columns']}"
                + f"  assignments={group['assignment_count']}"
            )
        lines.append(f"notes: {summary.get('notes_count', 0)}")
        return "\n".join(lines) + "\n"

    if fmt == "softmax_txt":
        plates = summary.get("plates") or []
        lines.append(f"plates ({len(plates)}):")
        for plate in plates:
            parts = [str(plate["name"])]
            for key in ("method", "mode"):
                if plate.get(key) is not None:
                    parts.append(f"{key}={plate[key]}")
            if plate.get("shape"):
                parts.append(f"shape={_visible_text(plate['shape'])}")
            if plate.get("signals"):
                parts.append(f"signals={plate['signals']}")
            lines.append("  " + "  ".join(parts))
        groups = summary.get("groups") or []
        lines.append(f"groups ({len(groups)}):")
        for group in groups:
            lines.append(
                f"  {group['name']}  rows={group['rows']}"
                + f"  columns={', '.join(map(str, group['columns']))}"
            )
        return "\n".join(lines) + "\n"

    if fmt == "chi650f":
        lines.append(f"technique: {summary.get('technique')}")
        if summary.get("instrument_model") is not None:
            lines.append(f"instrument: {summary.get('instrument_model')}")
        if summary.get("timestamp") is not None:
            lines.append(f"timestamp: {summary.get('timestamp')}")
        lines.append(f"data points: {summary.get('data_points')}")
        if "segments" in summary:
            lines.append(f"segments: {summary.get('segments')}")
        if "freq_range_hz" in summary:
            lines.append(f"frequency range (Hz): {_visible_text(summary.get('freq_range_hz'))}")
        return "\n".join(lines) + "\n"

    if fmt in ("nanodrop", "cary"):
        if fmt == "nanodrop":
            lines.append(f"samples: {summary.get('sample_count')}")
            lines.append(f"sample names: {_visible_text(summary.get('samples'))}")
        else:
            lines.append(f"spectra: {summary.get('spectrum_count')}")
            lines.append(f"spectrum names: {_visible_text(summary.get('spectra'))}")
        lines.append(
            f"wavelength range (nm): {_visible_text(summary.get('wavelength_range_nm'))}"
        )
        return "\n".join(lines) + "\n"

    if fmt == "unicorn7":
        chromatograms = summary.get("chromatograms") or []
        lines.append(f"chromatograms: {len(chromatograms)}")
        for chromatogram in chromatograms:
            lines.append(
                f"  {chromatogram['name']}  signals: "
                + ", ".join(map(str, chromatogram["signals"]))
            )
        return "\n".join(lines) + "\n"

    if fmt == "multiscan_fc":
        lines.append(f"shape: {_visible_text(summary.get('shape'))}")
        lines.append(f"wells: {summary.get('well_count')}")
        return "\n".join(lines) + "\n"

    for key, value in summary.items():
        if key not in ("format", "path"):
            key_value(str(key), value)
    return "\n".join(lines) + "\n"


def _cmd_inspect(args: argparse.Namespace) -> int:
    path = pathlib.Path(args.file).expanduser()
    if not path.exists():
        raise _CliError(f"file not found: {args.file}")
    if not path.is_file():
        raise _CliError(f"not a file: {args.file}")

    try:
        summary = _inspect_file(path, args.format)
    except _CliError:
        raise
    except Exception as error:  # parser errors become a clear exit-1 message
        raise _CliError(f"failed to inspect {args.file}: {error}") from error

    if args.json:
        _print_json(summary)
    else:
        sys.stdout.write(_render_inspect_text(summary))
    return 0


# ---------------------------------------------------------------------------
# Argument parser
# ---------------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="dvrazer",
        description="Agent-oriented command line interface for dvrazer.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"dvrazer {_get_version()}",
    )

    subparsers = parser.add_subparsers(dest="command", metavar="<command>")

    info_parser = subparsers.add_parser("info", help="show version and paths")
    info_parser.add_argument("--json", action="store_true", help="emit JSON")
    info_parser.set_defaults(handler=_cmd_info)

    path_parser = subparsers.add_parser("path", help="print a resolved path")
    path_parser.add_argument(
        "target",
        choices=("docs", "examples", "python"),
        help="which path to print",
    )
    path_parser.set_defaults(handler=_cmd_path)

    docs_parser = subparsers.add_parser("docs", help="list, read, or search docs")
    docs_parser.add_argument("topic", nargs="?", help="documentation topic to print")
    docs_parser.add_argument(
        "--search", metavar="QUERY", help="case-insensitive substring search"
    )
    docs_parser.add_argument("--json", action="store_true", help="emit JSON")
    docs_parser.set_defaults(handler=_cmd_docs)

    examples_parser = subparsers.add_parser(
        "examples", help="list, search, print, or copy runnable examples"
    )
    examples_parser.add_argument(
        "target", nargs="?", help="directory prefix or script to select"
    )
    examples_parser.add_argument(
        "--search",
        metavar="KEYWORD",
        help="case-insensitive substring search across path, title, tags, and source",
    )
    examples_parser.add_argument(
        "--instrument",
        metavar="NAME",
        help="filter examples by top-level instrument or category directory",
    )
    examples_parser.add_argument(
        "--tag",
        action="append",
        metavar="TAG",
        help="filter examples by capability tag (repeatable or comma-separated)",
    )
    examples_parser.add_argument(
        "--print",
        dest="print_script",
        action="store_true",
        help="print the selected example script to stdout",
    )
    examples_parser.add_argument(
        "--copy-to", metavar="DIR", help="copy the selected script into DIR"
    )
    examples_parser.add_argument(
        "--force", action="store_true", help="overwrite existing files when copying"
    )
    examples_parser.add_argument("--json", action="store_true", help="emit JSON")
    examples_parser.set_defaults(handler=_cmd_examples)

    inspect_parser = subparsers.add_parser(
        "inspect", help="summarize an instrument data file"
    )
    inspect_parser.add_argument("file", help="file to inspect")
    inspect_parser.add_argument(
        "--format",
        choices=_FORMATS,
        default="auto",
        help="file format (default: auto-detect)",
    )
    inspect_parser.add_argument("--json", action="store_true", help="emit JSON")
    inspect_parser.set_defaults(handler=_cmd_inspect)

    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the ``dvrazer`` CLI and return a process exit code."""
    parser = _build_parser()
    args = parser.parse_args(argv)
    handler = getattr(args, "handler", None)
    if handler is None:
        parser.print_help()
        return 0
    try:
        return handler(args)
    except _CliError as error:
        print(f"dvrazer: error: {error}", file=sys.stderr)
        return 1
    except FileNotFoundError as error:
        print(f"dvrazer: error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
