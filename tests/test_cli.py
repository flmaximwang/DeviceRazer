"""Tests for the fast, Agent-oriented ``_dvrazer_cli.py`` entry point.

The CLI must stay import-light: ``docs``, ``examples``, ``path``, ``info`` and
``--version`` are served from the stdlib only, without executing
``dvrazer/__init__.py`` (and therefore without importing ``numpy``).  The
``inspect`` subcommand lazily imports just the parser for the matched format.
"""

from __future__ import annotations

import json
import struct
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
CLI = REPO_ROOT / "_dvrazer_cli.py"
REAL_SDA = Path("/Users/maxim/Downloads/20261224.sda")
BCA_TXT = REPO_ROOT / "tests" / "data" / "softmax_endpoint_bca.txt"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _run_cli(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    """Run ``_dvrazer_cli.py`` in a fresh interpreter and capture output."""
    return subprocess.run(
        [sys.executable, str(CLI), *args],
        cwd=str(cwd or REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def _run_cli_json(*args: str) -> object:
    result = _run_cli(*args, "--json")
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def _build_synthetic_sda_bytes() -> bytes:
    """Build a minimal two-experiment ``.sda`` using the shared test builders."""
    import numpy as np

    sys.path.insert(0, str(REPO_ROOT))
    from tests.test_softmax_sda_binary import (
        CUVETTE_SET_SECTION,
        GROUP_SECTION,
        NOTE_SECTION,
        build_cuvette_set,
        build_document,
        build_experiment,
        build_group_definition,
        build_group_definition_buckets,
        build_group_section,
        build_note_section,
    )

    def matrix(n_points: int, n_cuvettes: int) -> np.ndarray:
        return np.arange(n_points * n_cuvettes, dtype=float).reshape(
            n_points, n_cuvettes
        ) * 0.01 + 0.1

    raw = matrix(5, 3)
    ref = raw * 0.25
    group_def = build_group_definition(
        "Peak",
        "Standards",
        sample_names=["pre", "post"],
        columns=[
            ("Sample", "!SampleNames", "Sample"),
            ("Well", "!WellIDs", "Well"),
            ("Values", "!WellValues", "Values"),
            ("MeanValue", "Average(!WellValues)", "MeanValue"),
        ],
    )
    exp1 = build_experiment(
        "Exp1",
        experiment_id="Experiment_11111111-1111-1111-1111-111111111111",
        sections=[
            (
                CUVETTE_SET_SECTION,
                build_cuvette_set(
                    "1",
                    raw=raw,
                    ref=ref,
                    wells=[(0, 0, "A1"), (0, 1, "A2"), (0, 2, "A3")],
                    start=400.0,
                    stop=408.0,
                    step=2.0,
                    template=[
                        ("Peak", "pre", [(0, 0), (0, 1)]),
                        ("Peak", "post", [(0, 2)]),
                    ],
                ),
            ),
            (GROUP_SECTION, build_group_section("Peak")),
            (NOTE_SECTION, build_note_section("Intro", "<controls>hello</controls>")),
        ],
        group_definitions=build_group_definition_buckets(
            [("Standards", [group_def]), ("Unknowns", []), ("Custom", [])]
        ),
    )
    scan = matrix(4, 1)
    exp2 = build_experiment(
        "Exp2",
        experiment_id="Experiment_22222222-2222-2222-2222-222222222222",
        sections=[
            (
                CUVETTE_SET_SECTION,
                build_cuvette_set(
                    "scan",
                    raw=scan,
                    ref=scan * 0.5,
                    wells=[(0, 0, "A1")],
                    start=300.0,
                    stop=306.0,
                    step=2.0,
                ),
            ),
        ],
    )
    return build_document(
        document_name="SyntheticProject",
        document_guid="11111111-2222-3333-4444-555555555555",
        original_path=r"C:\Synthetic\project.sda",
        experiments=[exp1, exp2],
    )


@pytest.fixture
def synthetic_sda(tmp_path: Path) -> Path:
    path = tmp_path / "synthetic.sda"
    path.write_bytes(_build_synthetic_sda_bytes())
    return path


# ---------------------------------------------------------------------------
# Import hygiene
# ---------------------------------------------------------------------------


_NO_HEAVY_IMPORTS = """
import json, sys
sys.path.insert(0, {repo!r})
import _dvrazer_cli
for argv in (["info", "--json"], ["docs"], ["examples"], ["path", "docs"]):
    rc = _dvrazer_cli.main(argv)
    assert rc == 0, (argv, rc)
    assert "dvrazer" not in sys.modules, (argv, "dvrazer was imported")
    assert "numpy" not in sys.modules, (argv, "numpy was imported")
    assert "pandas" not in sys.modules, (argv, "pandas was imported")
    assert "matplotlib" not in sys.modules, (argv, "matplotlib was imported")
"""


def test_no_heavy_imports_in_fast_commands():
    """``info``, ``docs``, ``examples`` and ``path`` must not import dvrazer/numpy."""
    code = _NO_HEAVY_IMPORTS.format(repo=str(REPO_ROOT))
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 0, result.stderr


def test_version_does_not_import_dvrazer():
    code = (
        "import sys\n"
        f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
        "import _dvrazer_cli\n"
        "try:\n"
        "    _dvrazer_cli.main(['--version'])\n"
        "except SystemExit:\n"
        "    pass\n"
        "assert 'dvrazer' not in sys.modules\n"
        "assert 'numpy' not in sys.modules\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 0, result.stderr


# ---------------------------------------------------------------------------
# info / path / version
# ---------------------------------------------------------------------------


def test_version_flag():
    result = _run_cli("--version")
    assert result.returncode == 0
    assert result.stdout.strip().startswith("dvrazer ")


def test_info_text_is_aligned_and_mentions_paths():
    result = _run_cli("info")
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    keys = [line.split()[0] for line in lines[:4]]
    assert keys == ["version", "python", "docs", "examples"]
    assert str(REPO_ROOT / "docs") in result.stdout
    assert str(REPO_ROOT / "examples") in result.stdout
    assert sys.executable in result.stdout
    assert "Agent workflow:" in result.stdout


def test_info_json():
    payload = _run_cli_json("info")
    assert set(payload) == {"version", "python", "docs", "examples"}
    assert payload["python"] == sys.executable
    assert Path(payload["docs"]) == REPO_ROOT / "docs"
    assert Path(payload["examples"]) == REPO_ROOT / "examples"
    assert payload["version"]


def test_path_docs_examples_python():
    for target, expected in (
        ("docs", REPO_ROOT / "docs"),
        ("examples", REPO_ROOT / "examples"),
        ("python", Path(sys.executable)),
    ):
        result = _run_cli("path", target)
        assert result.returncode == 0, result.stderr
        assert result.stdout == f"{expected}\n"


def test_path_rejects_unknown_target():
    result = _run_cli("path", "nope")
    assert result.returncode != 0


# ---------------------------------------------------------------------------
# docs
# ---------------------------------------------------------------------------


def test_docs_lists_sorted_markdown_with_titles():
    payload = _run_cli_json("docs")
    assert isinstance(payload, list) and payload
    paths = [entry["path"] for entry in payload]
    assert paths == sorted(paths)
    assert all(path.endswith(".md") for path in paths)
    assert "instruments/softmax-pro.md" in paths
    assert all(entry["title"] for entry in payload)


def test_docs_list_text_contains_relative_paths():
    result = _run_cli("docs")
    assert result.returncode == 0
    assert "instruments/softmax-pro.md" in result.stdout
    assert "getting-started.md" in result.stdout


def test_docs_exact_path():
    result = _run_cli("docs", "instruments/softmax-pro.md")
    assert result.returncode == 0
    assert "# Molecular Devices SoftMax Pro" in result.stdout


def test_docs_extensionless_path_and_stem_are_equivalent():
    by_path = _run_cli("docs", "instruments/softmax-pro")
    by_stem = _run_cli("docs", "softmax-pro")
    payload = _run_cli_json("docs", "softmax-pro")
    assert by_path.returncode == by_stem.returncode == 0
    assert by_path.stdout == by_stem.stdout
    assert payload["path"] == "instruments/softmax-pro.md"
    assert payload["title"] == "Molecular Devices SoftMax Pro"
    assert payload["content"] == by_path.stdout


def test_docs_unique_stem_plotting():
    result = _run_cli("docs", "plotting")
    assert result.returncode == 0
    assert result.stdout.startswith("# Plotting")


def test_docs_missing_topic_exits_1_with_candidates():
    result = _run_cli("docs", "no-such-topic")
    assert result.returncode == 1
    assert "no-such-topic" in result.stderr
    assert "instruments/softmax-pro.md" in result.stderr


def _load_cli_module():
    """Import ``_dvrazer_cli`` from the repository root for direct-call tests."""
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "_dvrazer_cli_under_test", REPO_ROOT / "_dvrazer_cli.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_docs_resolves_index_by_exact_path_and_stem():
    # ``index.md`` and ``instruments/index.md`` share the stem ``index``; the
    # root-nearer page is preferred for a bare stem, while the nested page is
    # reachable through its relative path.
    root = _run_cli("docs", "index")
    assert root.returncode == 0
    assert root.stdout.startswith("# DVRazer documentation")

    nested = _run_cli("docs", "instruments/index")
    assert nested.returncode == 0
    assert nested.stdout.startswith("# Supported instruments")
    assert nested.stdout != root.stdout


def test_docs_ambiguous_stem_raises_with_candidates(tmp_path: Path):
    cli = _load_cli_module()
    docs_dir = tmp_path / "docs"
    (docs_dir / "a").mkdir(parents=True)
    (docs_dir / "b").mkdir(parents=True)
    (docs_dir / "a" / "guide.md").write_text("# Guide A\n", encoding="utf-8")
    (docs_dir / "b" / "guide.md").write_text("# Guide B\n", encoding="utf-8")

    with pytest.raises(cli._CliError) as excinfo:
        cli._resolve_doc(docs_dir, "guide")
    message = str(excinfo.value)
    assert "ambiguous" in message
    assert "a/guide.md" in message
    assert "b/guide.md" in message


def test_docs_missing_stem_error_raises(tmp_path: Path):
    cli = _load_cli_module()
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    (docs_dir / "only.md").write_text("# Only\n", encoding="utf-8")

    with pytest.raises(cli._CliError) as excinfo:
        cli._resolve_doc(docs_dir, "nope")
    assert "only.md" in str(excinfo.value)


def test_docs_search_text():
    result = _run_cli("docs", "--search", "SoftMax")
    assert result.returncode == 0
    lines = result.stdout.splitlines()
    assert lines
    assert any(line.startswith("instruments/softmax-pro.md:") for line in lines)
    for line in lines[:5]:
        _, _, rest = line.partition(":")
        assert rest


def test_docs_search_json_shape():
    payload = _run_cli_json("docs", "--search", "impedance")
    assert isinstance(payload, list) and payload
    for match in payload:
        assert set(match) == {"path", "line", "text"}
        assert isinstance(match["line"], int)
        assert "impedance" in match["text"].lower()


def test_docs_search_no_match_is_empty_and_returns_0():
    text = _run_cli("docs", "--search", "zzzz-no-such-phrase-zzzz")
    assert text.returncode == 0
    assert "no documentation matches" in text.stdout
    payload = _run_cli_json("docs", "--search", "zzzz-no-such-phrase-zzzz")
    assert payload == []


# ---------------------------------------------------------------------------
# examples
# ---------------------------------------------------------------------------


def test_examples_lists_sorted_scripts_with_titles():
    payload = _run_cli_json("examples")
    paths = [entry["path"] for entry in payload]
    assert paths == sorted(paths)
    assert all(path.endswith(".py") for path in paths)
    for recipe in (
        "plotting/average_and_std_band.py",
        "plotting/diff_spectrum_with_peaks.py",
        "plotting/multi_series_styles.py",
        "plotting/native_plot_with_overlays.py",
    ):
        assert recipe in paths
    assert "chemstation_hplc/example.py" in paths
    assert all(entry["title"] for entry in payload)
    assert all(isinstance(entry.get("tags"), list) for entry in payload)


def test_examples_directory_prefix_filter():
    payload = _run_cli_json("examples", "softmax_pro")
    paths = [entry["path"] for entry in payload]
    assert paths
    assert all(path.startswith("softmax_pro/") for path in paths)

    cuvette = _run_cli_json("examples", "softmax_pro/cuvette")
    assert [entry["path"] for entry in cuvette] == [
        "softmax_pro/cuvette/clipboard2csv.py",
        "softmax_pro/cuvette/sda_overview.py",
    ]


def test_examples_script_source_by_path_and_stem():
    result = _run_cli("examples", "softmax_pro/cuvette/sda_overview.py")
    assert result.returncode == 0
    assert "SoftMax Pro .sda overview" in result.stdout

    payload = _run_cli_json("examples", "softmax_pro/cuvette/sda_overview")
    assert payload["path"] == "softmax_pro/cuvette/sda_overview.py"
    assert payload["title"] == "SoftMax Pro .sda overview"
    assert payload["content"] == result.stdout

    # Unique stem.
    by_stem = _run_cli("examples", "sda_overview")
    assert by_stem.returncode == 0
    assert by_stem.stdout == result.stdout


def test_examples_ambiguous_and_missing_targets_exit_1():
    ambiguous = _run_cli("examples", "example")
    assert ambiguous.returncode == 1
    assert "chemstation_hplc/example.py" in ambiguous.stderr

    missing = _run_cli("examples", "no_such_example")
    assert missing.returncode == 1
    assert "no_such_example" in missing.stderr


def test_examples_copy_to_copies_script_and_data(tmp_path: Path):
    destination = tmp_path / "work"
    result = _run_cli(
        "examples", "chemstation_hplc/example", "--copy-to", str(destination)
    )
    assert result.returncode == 0, result.stderr
    assert (destination / "example.py").is_file()
    copied_data = destination / "data"
    assert copied_data.is_dir()
    assert sorted(path.name for path in copied_data.iterdir()) == [
        "214.CSV",
        "280.CSV",
        "300.CSV",
        "400.CSV",
        "420.CSV",
        "Fraction.csv",
    ]
    assert str(destination / "example.py") in result.stdout
    assert str(copied_data) in result.stdout


def test_examples_copy_to_refuses_overwrite_without_force(tmp_path: Path):
    destination = tmp_path / "work"
    first = _run_cli(
        "examples", "chemstation_hplc/example", "--copy-to", str(destination)
    )
    assert first.returncode == 0, first.stderr

    script = destination / "example.py"
    script.write_text("# sentinel\n", encoding="utf-8")

    blocked = _run_cli(
        "examples", "chemstation_hplc/example", "--copy-to", str(destination)
    )
    assert blocked.returncode == 1
    assert "--force" in blocked.stderr
    assert script.read_text(encoding="utf-8") == "# sentinel\n"

    forced = _run_cli(
        "examples",
        "chemstation_hplc/example",
        "--copy-to",
        str(destination),
        "--force",
    )
    assert forced.returncode == 0, forced.stderr
    assert script.read_text(encoding="utf-8").startswith('"""')


def test_examples_copy_to_json(tmp_path: Path):
    destination = tmp_path / "json-work"
    payload = _run_cli_json(
        "examples",
        "chemstation_hplc/example",
        "--copy-to",
        str(destination),
    )
    assert "copied" in payload
    assert str(destination / "example.py") in payload["copied"]
    assert str(destination / "data") in payload["copied"]


# ---------------------------------------------------------------------------
# inspect
# ---------------------------------------------------------------------------


def test_inspect_synthetic_sda_text_and_json(synthetic_sda: Path):
    text = _run_cli("inspect", str(synthetic_sda))
    assert text.returncode == 0, text.stderr
    assert "format: softmax_sda" in text.stdout
    assert "SyntheticProject" in text.stdout
    assert "Exp1" in text.stdout and "Exp2" in text.stdout

    payload = _run_cli_json("inspect", str(synthetic_sda))
    assert payload["format"] == "softmax_sda"
    assert payload["document_name"] == "SyntheticProject"
    assert payload["experiments"] == ["Exp1", "Exp2"]
    assert payload["notes_count"] == 1
    assert len(payload["cuvette_sets"]) == 2
    assert len(payload["groups"]) == 1

    group = payload["groups"][0]
    assert group["name"] == "Exp1/Peak"
    assert group["experiment"] == "Exp1"
    assert group["group_type"] == "Standards"
    assert group["columns"] > 0
    assert group["assignment_count"] > 0

    cuvette = payload["cuvette_sets"][0]
    assert cuvette["name"] == "Exp1/1"
    assert cuvette["experiment"] == "Exp1"
    assert cuvette["section_name"] == "1"
    assert cuvette["read_type"] == "Spectrum"
    assert cuvette["read_mode"] == "Absorbance"
    assert (cuvette["wavelength_min"], cuvette["wavelength_max"]) == (400.0, 408.0)
    assert cuvette["wavelength_step"] == 2.0
    assert cuvette["data_points"] == 5
    assert cuvette["cuvette_count"] == 3
    assert cuvette["wells"] == ["A1", "A2", "A3"]
    assert cuvette["has_ref"] is True
    assert cuvette["samples"] == {"pre": ["A1", "A2"], "post": ["A3"]}


def test_inspect_softmax_txt_text_and_json():
    text = _run_cli("inspect", str(BCA_TXT))
    assert text.returncode == 0, text.stderr
    assert "format: softmax_txt" in text.stdout
    assert "Plate1" in text.stdout
    assert "Standards" in text.stdout
    assert "SampleA" in text.stdout

    payload = _run_cli_json("inspect", str(BCA_TXT))
    assert payload["format"] == "softmax_txt"
    assert payload["plates"] == [
        {
            "name": "Plate1",
            "method": "Endpoint",
            "mode": None,
            "shape": [8, 12],
            "signals": 0,
            "shape_or_signals": [8, 12],
        }
    ]
    groups = {group["name"]: group for group in payload["groups"]}
    assert set(groups) == {"Standards", "SampleA"}
    assert groups["Standards"]["rows"] == 12
    assert "MeanValue" in groups["Standards"]["columns"]
    assert groups["SampleA"]["rows"] == 3
    assert "Result" in groups["SampleA"]["columns"]


@pytest.mark.skipif(not REAL_SDA.exists(), reason="real .sda fixture not present")
def test_inspect_real_sda():
    text = _run_cli("inspect", str(REAL_SDA))
    assert text.returncode == 0, text.stderr
    assert "format: softmax_sda" in text.stdout
    assert "document: 20261224" in text.stdout
    assert "cuvette sets (17):" in text.stdout

    payload = _run_cli_json("inspect", str(REAL_SDA))
    assert payload["format"] == "softmax_sda"
    assert payload["document_name"] == "20261224"
    assert len(payload["experiments"]) == 8
    assert len(payload["cuvette_sets"]) == 17
    assert len(payload["groups"]) == 7
    by_name = {entry["name"]: entry for entry in payload["cuvette_sets"]}
    capped = by_name["enzyme-pre/capped"]
    assert capped["experiment"] == "enzyme-pre"
    assert "pre" in capped["samples"]
    assert "post-0m" in capped["samples"]
    assert capped["cuvette_count"] == 21


def test_inspect_missing_file_exits_1(tmp_path: Path):
    result = _run_cli("inspect", str(tmp_path / "missing.sda"))
    assert result.returncode == 1
    assert "missing.sda" in result.stderr


def test_inspect_unrecognized_file_exits_1(tmp_path: Path):
    junk = tmp_path / "junk.unknown"
    junk.write_text("not an instrument file\n", encoding="utf-8")
    result = _run_cli("inspect", str(junk))
    assert result.returncode == 1
    assert "could not recognize" in result.stderr


def test_inspect_synthetic_chirascan_dsx(tmp_path: Path):
    from tests.test_chirascan_dsx import _build_dsx

    dsx_file = tmp_path / "helix.dsx"
    dsx_file.write_bytes(_build_dsx())

    text = _run_cli("inspect", str(dsx_file))
    assert text.returncode == 0, text.stderr
    assert "format: chirascan" in text.stdout
    assert "CircularDichroism" in text.stdout
    assert "instruments/chirascan.md" in text.stdout

    snippet = _run_cli("inspect", str(dsx_file), "--snippet")
    assert snippet.returncode == 0, snippet.stderr
    assert "ChirascanScan.from_dsx" in snippet.stdout

    payload = _run_cli_json("inspect", str(dsx_file))
    assert payload["format"] == "chirascan"
    assert payload["instrument"] == "0602"
    assert payload["detector"] == "LAAPD"
    assert payload["channels"] == [
        "CircularDichroism",
        "HV",
        "Absorbance",
        "SE",
        "Temperature",
    ]
    assert payload["wavelength_range_nm"] == [200.0, 260.0]
    assert payload["pathlength_mm"] == 1.0
    assert payload["has_se"] is True
    assert payload["recommended"]["docs"] == ["instruments/chirascan.md", "plotting.md"]


REAL_DSX = Path("/Users/maxim/Downloads/8DH2-0Zn00001.dsx")


@pytest.mark.skipif(not REAL_DSX.exists(), reason="real .dsx sample not present")
def test_inspect_real_chirascan_dsx():
    payload = _run_cli_json("inspect", str(REAL_DSX))
    assert payload["format"] == "chirascan"
    assert payload["instrument"] == "0602"
    assert payload["detector"] == "LAAPD"
    assert len(payload["channels"]) == 7
    assert payload["wavelength_range_nm"] == [200.0, 260.0]
    assert payload["pathlength_mm"] == 10.0
    assert payload["temperature_c"] == pytest.approx(24.61)
    assert payload["bandwidth_nm"] == pytest.approx(1.0)
