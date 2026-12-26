"""Tests for the CLI ``inspect`` recommendation router, ``--snippet``,
``--help`` epilog, and ``info`` workflow hints.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
CLI = REPO_ROOT / "_dvrazer_cli.py"

SOFTMAX_SPECTRUM_TXT = REPO_ROOT / "examples" / "softmax_pro" / "plate-spectrum" / "example.txt"
SOFTMAX_KINETIC_TXT = REPO_ROOT / "examples" / "softmax_pro" / "plate-kinetics" / "example.txt"
NANODROP_A280_TSV = REPO_ROOT / "examples" / "nanodrop2000" / "protein-a280" / "example.tsv"
UNICORN_TXT = REPO_ROOT / "tests" / "data" / "unicorn_empty_fraction.txt"
MULTISCAN_TXT = REPO_ROOT / "examples" / "multiscan_fc" / "example_plate.txt"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _run_cli(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(CLI), *args],
        cwd=str(cwd or REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def _run_cli_json(*args: str) -> dict[str, object]:
    result = _run_cli(*args, "--json")
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert isinstance(data, dict)
    return data


def _load_cli_module():
    spec = importlib.util.spec_from_file_location(
        "_dvrazer_cli_router_test", CLI
    )
    module = importlib.util.module_from_spec(spec)
    assert spec is not None and spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _assert_valid_snippet(snippet: str, *, expected_path: str | None = None) -> None:
    assert snippet.strip()
    ast.parse(snippet)
    assert "(fig, axes)" in snippet
    assert "ax.plot()" in snippet
    if expected_path is not None:
        assert repr(expected_path) in snippet


def _assert_recommended_schema(
    recommended: object,
    *,
    expected_docs: list[str],
    expected_examples: list[str],
    expected_path: str | None = None,
) -> None:
    assert isinstance(recommended, dict)
    assert set(recommended) == {
        "docs",
        "examples",
        "copy_command",
        "snippet",
        "guidance",
    }
    assert recommended["docs"] == expected_docs
    assert recommended["examples"] == expected_examples
    assert recommended["copy_command"] == (
        f"dvrazer examples {expected_examples[0]} --copy-to ./work"
    )
    assert "plot()" in str(recommended["guidance"])
    assert "ax.plot()" in str(recommended["guidance"])
    _assert_valid_snippet(str(recommended["snippet"]), expected_path=expected_path)


def _assert_text_recommendations(
    stdout: str,
    *,
    expected_docs: list[str],
    expected_examples: list[str],
) -> None:
    assert "Recommended next steps:" in stdout
    for doc in expected_docs:
        assert f"dvrazer docs {doc}" in stdout
    for ex in expected_examples:
        assert ex in stdout
    assert f"dvrazer examples {expected_examples[0]} --copy-to ./work" in stdout
    assert "--snippet" in stdout
    assert "(fig, axes)" in stdout
    assert "ax.plot()" in stdout


@pytest.fixture
def synthetic_sda(tmp_path: Path) -> Path:
    sys.path.insert(0, str(REPO_ROOT))
    from tests.test_cli import _build_synthetic_sda_bytes

    path = tmp_path / "synthetic.sda"
    path.write_bytes(_build_synthetic_sda_bytes())
    return path


@pytest.fixture
def synthetic_chi650f_files(tmp_path: Path) -> tuple[Path, Path]:
    spec = importlib.util.spec_from_file_location(
        "_chi650f_example_helper", REPO_ROOT / "examples" / "chi650f" / "example.py"
    )
    mod = importlib.util.module_from_spec(spec)
    assert spec is not None and spec.loader is not None
    spec.loader.exec_module(mod)
    return mod._write_synthetic_files(tmp_path)


@pytest.fixture
def synthetic_cary_csv(tmp_path: Path) -> Path:
    sys.path.insert(0, str(REPO_ROOT))
    from tests.test_cary_winuv import WAVELENGTHS, write_export

    path = tmp_path / "cary_scan.csv"
    values_a = [0.1 + 0.01 * i for i in range(len(WAVELENGTHS))]
    values_b = [0.2 + 0.01 * i for i in range(len(WAVELENGTHS))]
    write_export(path, [("sampleA_1", values_a), ("sampleA_2", values_b)])
    return path


# ---------------------------------------------------------------------------
# --help epilog, info workflow hints, and import hygiene
# ---------------------------------------------------------------------------


def test_help_epilog_contains_agent_workflow():
    result = _run_cli("--help")
    assert result.returncode == 0, result.stderr
    out = result.stdout
    assert "Agent workflow:" in out
    assert "dvrazer inspect <file>" in out
    assert "--snippet" in out
    assert "dvrazer examples --search <keyword>" in out
    assert "--tag std-band" in out
    assert "dvrazer docs plotting.md" in out
    assert "Value_std" in out
    assert "(fig, axes)" in out
    assert '"$(dvrazer path python)"' in out


def test_info_text_contains_workflow_hints_and_json_is_unchanged():
    text = _run_cli("info")
    assert text.returncode == 0, text.stderr
    lines = text.stdout.splitlines()
    assert [line.split()[0] for line in lines[:4]] == [
        "version",
        "python",
        "docs",
        "examples",
    ]
    assert "Agent workflow:" in text.stdout
    assert "dvrazer inspect <file>" in text.stdout
    assert "dvrazer examples --search <keyword>" in text.stdout
    assert "dvrazer docs plotting.md" in text.stdout
    assert '"$(dvrazer path python)"' in text.stdout

    payload = _run_cli_json("info")
    assert set(payload) == {"version", "python", "docs", "examples"}
    assert payload["python"] == sys.executable
    assert Path(str(payload["docs"])) == REPO_ROOT / "docs"
    assert Path(str(payload["examples"])) == REPO_ROOT / "examples"


def test_fast_commands_including_help_and_info_text_have_no_heavy_imports():
    code = (
        "import sys\n"
        f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
        "import _dvrazer_cli\n"
        "for argv in (['info'], ['info', '--json'], ['docs'], ['examples'], ['path', 'python']):\n"
        "    assert _dvrazer_cli.main(argv) == 0\n"
        "try:\n"
        "    _dvrazer_cli.main(['--help'])\n"
        "except SystemExit as exc:\n"
        "    assert exc.code == 0\n"
        "for mod in ('dvrazer', 'numpy', 'pandas', 'matplotlib'):\n"
        "    assert mod not in sys.modules, f'{mod} was imported'\n"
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
# inspect router across all 7 formats
# ---------------------------------------------------------------------------


def test_inspect_router_softmax_sda(synthetic_sda: Path):
    expected_docs = ["instruments/softmax-pro.md", "plotting.md"]
    expected_examples = [
        "softmax_pro/cuvette/sda_overview.py",
        "plotting/average_and_std_band.py",
    ]

    text = _run_cli("inspect", str(synthetic_sda))
    assert text.returncode == 0, text.stderr
    assert "format: softmax_sda" in text.stdout
    _assert_text_recommendations(
        text.stdout, expected_docs=expected_docs, expected_examples=expected_examples
    )

    payload = _run_cli_json("inspect", str(synthetic_sda))
    assert payload["format"] == "softmax_sda"
    assert payload["document_name"] == "SyntheticProject"
    _assert_recommended_schema(
        payload["recommended"],
        expected_docs=expected_docs,
        expected_examples=expected_examples,
        expected_path=str(synthetic_sda),
    )

    snippet = _run_cli("inspect", str(synthetic_sda), "--snippet")
    assert snippet.returncode == 0, snippet.stderr
    assert snippet.stdout == payload["recommended"]["snippet"]
    _assert_valid_snippet(snippet.stdout, expected_path=str(synthetic_sda))
    assert "SoftMaxPro_Project" in snippet.stdout
    assert "'Exp1/1'" in snippet.stdout
    assert "'pre'" in snippet.stdout
    assert ".plot(" in snippet.stdout
    assert ".average(" in snippet.stdout


def test_inspect_router_softmax_plate_spectrum():
    expected_docs = ["instruments/softmax-pro.md", "plates.md", "plotting.md"]
    expected_examples = [
        "softmax_pro/plate-spectrum/example.py",
        "plotting/average_and_std_band.py",
    ]

    text = _run_cli("inspect", str(SOFTMAX_SPECTRUM_TXT))
    assert text.returncode == 0, text.stderr
    _assert_text_recommendations(
        text.stdout, expected_docs=expected_docs, expected_examples=expected_examples
    )

    payload = _run_cli_json("inspect", str(SOFTMAX_SPECTRUM_TXT))
    assert payload["format"] == "softmax_txt"
    assert payload["plates"][0]["method"] == "Spectrum"
    _assert_recommended_schema(
        payload["recommended"],
        expected_docs=expected_docs,
        expected_examples=expected_examples,
        expected_path=str(SOFTMAX_SPECTRUM_TXT),
    )

    snippet = _run_cli("inspect", str(SOFTMAX_SPECTRUM_TXT), "--snippet")
    assert snippet.returncode == 0, snippet.stderr
    assert snippet.stdout == payload["recommended"]["snippet"]
    _assert_valid_snippet(snippet.stdout, expected_path=str(SOFTMAX_SPECTRUM_TXT))
    assert "SoftMaxPro_Project.read_txt" in snippet.stdout
    assert "'909_absorb'" in snippet.stdout
    assert ".plot(" in snippet.stdout


def test_inspect_router_softmax_plate_kinetic():
    expected_docs = ["instruments/softmax-pro.md", "plates.md", "plotting.md"]
    expected_examples = ["softmax_pro/plate-kinetics/example.py"]

    text = _run_cli("inspect", str(SOFTMAX_KINETIC_TXT))
    assert text.returncode == 0, text.stderr
    _assert_text_recommendations(
        text.stdout, expected_docs=expected_docs, expected_examples=expected_examples
    )

    payload = _run_cli_json("inspect", str(SOFTMAX_KINETIC_TXT))
    assert payload["format"] == "softmax_txt"
    assert payload["plates"][0]["method"] == "Kinetic"
    _assert_recommended_schema(
        payload["recommended"],
        expected_docs=expected_docs,
        expected_examples=expected_examples,
        expected_path=str(SOFTMAX_KINETIC_TXT),
    )

    snippet = _run_cli("inspect", str(SOFTMAX_KINETIC_TXT), "--snippet")
    assert snippet.returncode == 0, snippet.stderr
    assert snippet.stdout == payload["recommended"]["snippet"]
    _assert_valid_snippet(snippet.stdout, expected_path=str(SOFTMAX_KINETIC_TXT))
    assert "'Plate1'" in snippet.stdout
    assert "remove_signal" in snippet.stdout
    assert ".plot(" in snippet.stdout


def test_inspect_router_softmax_plate_endpoint_payload():
    cli = _load_cli_module()
    summary = {
        "format": "softmax_txt",
        "path": "/data/bca_endpoint.txt",
        "plates": [
            {
                "name": "Plate1",
                "method": "Endpoint",
                "mode": None,
                "shape": [8, 12],
                "signals": 0,
                "shape_or_signals": [8, 12],
            }
        ],
        "groups": [
            {"name": "Standards", "rows": 12, "columns": ["Conc", "Value"]},
        ],
    }
    recommended = cli._build_recommendations(summary)
    _assert_recommended_schema(
        recommended,
        expected_docs=["instruments/softmax-pro.md", "plates.md", "plotting.md"],
        expected_examples=["softmax_pro/plate-spectrum/example.py"],
        expected_path="/data/bca_endpoint.txt",
    )
    assert "'Plate1'" in str(recommended["snippet"])
    assert "'Standards'" in str(recommended["snippet"])

    summary_with_rec = {**summary, "recommended": recommended}
    rendered = cli._render_inspect_text(summary_with_rec)
    _assert_text_recommendations(
        rendered,
        expected_docs=["instruments/softmax-pro.md", "plates.md", "plotting.md"],
        expected_examples=["softmax_pro/plate-spectrum/example.py"],
    )


def test_inspect_router_chi650f_eis_and_cv(synthetic_chi650f_files: tuple[Path, Path]):
    eis_file, cv_file = synthetic_chi650f_files
    expected_docs = ["instruments/chi650f.md", "plotting.md"]
    expected_examples = ["chi650f/example.py"]

    # EIS
    eis_text = _run_cli("inspect", str(eis_file))
    assert eis_text.returncode == 0, eis_text.stderr
    _assert_text_recommendations(
        eis_text.stdout, expected_docs=expected_docs, expected_examples=expected_examples
    )
    eis_json = _run_cli_json("inspect", str(eis_file))
    assert eis_json["format"] == "chi650f"
    assert eis_json["technique"] == "EIS"
    _assert_recommended_schema(
        eis_json["recommended"],
        expected_docs=expected_docs,
        expected_examples=expected_examples,
        expected_path=str(eis_file),
    )
    eis_snippet = _run_cli("inspect", str(eis_file), "--snippet")
    assert eis_snippet.returncode == 0, eis_snippet.stderr
    assert eis_snippet.stdout == eis_json["recommended"]["snippet"]
    _assert_valid_snippet(eis_snippet.stdout, expected_path=str(eis_file))
    assert "CHI650FEIS" in eis_snippet.stdout
    assert "plot_nyquist()" in eis_snippet.stdout

    # CV
    cv_text = _run_cli("inspect", str(cv_file))
    assert cv_text.returncode == 0, cv_text.stderr
    _assert_text_recommendations(
        cv_text.stdout, expected_docs=expected_docs, expected_examples=expected_examples
    )
    cv_json = _run_cli_json("inspect", str(cv_file))
    assert cv_json["format"] == "chi650f"
    assert cv_json["technique"] == "CV"
    _assert_recommended_schema(
        cv_json["recommended"],
        expected_docs=expected_docs,
        expected_examples=expected_examples,
        expected_path=str(cv_file),
    )
    cv_snippet = _run_cli("inspect", str(cv_file), "--snippet")
    assert cv_snippet.returncode == 0, cv_snippet.stderr
    assert cv_snippet.stdout == cv_json["recommended"]["snippet"]
    _assert_valid_snippet(cv_snippet.stdout, expected_path=str(cv_file))
    assert "CHI650FCV" in cv_snippet.stdout
    assert "set_active_segments" in cv_snippet.stdout
    assert "cv.plot(" in cv_snippet.stdout


def test_inspect_router_nanodrop():
    expected_docs = ["instruments/nanodrop2000.md", "plotting.md"]
    expected_examples = [
        "nanodrop2000/UV-Vis/example.py",
        "nanodrop2000/protein-a280/example.py",
        "plotting/average_and_std_band.py",
    ]

    text = _run_cli("inspect", str(NANODROP_A280_TSV))
    assert text.returncode == 0, text.stderr
    _assert_text_recommendations(
        text.stdout, expected_docs=expected_docs, expected_examples=expected_examples
    )

    payload = _run_cli_json("inspect", str(NANODROP_A280_TSV))
    assert payload["format"] == "nanodrop"
    _assert_recommended_schema(
        payload["recommended"],
        expected_docs=expected_docs,
        expected_examples=expected_examples,
        expected_path=str(NANODROP_A280_TSV),
    )

    snippet = _run_cli("inspect", str(NANODROP_A280_TSV), "--snippet")
    assert snippet.returncode == 0, snippet.stderr
    assert snippet.stdout == payload["recommended"]["snippet"]
    _assert_valid_snippet(snippet.stdout, expected_path=str(NANODROP_A280_TSV))
    assert "Nanodrop2000Workbook.from_tsv" in snippet.stdout
    assert "Protein A280" in snippet.stdout
    assert repr(payload["samples"][0]) in snippet.stdout


def test_inspect_router_unicorn7():
    expected_docs = ["instruments/unicorn.md", "plotting.md"]
    expected_examples = [
        "unicorn7/read_txt/example.py",
        "unicorn7/sec/sec.py",
    ]

    text = _run_cli("inspect", str(UNICORN_TXT))
    assert text.returncode == 0, text.stderr
    _assert_text_recommendations(
        text.stdout, expected_docs=expected_docs, expected_examples=expected_examples
    )

    payload = _run_cli_json("inspect", str(UNICORN_TXT))
    assert payload["format"] == "unicorn7"
    _assert_recommended_schema(
        payload["recommended"],
        expected_docs=expected_docs,
        expected_examples=expected_examples,
        expected_path=str(UNICORN_TXT),
    )

    snippet = _run_cli("inspect", str(UNICORN_TXT), "--snippet")
    assert snippet.returncode == 0, snippet.stderr
    assert snippet.stdout == payload["recommended"]["snippet"]
    _assert_valid_snippet(snippet.stdout, expected_path=str(UNICORN_TXT))
    assert "Unicorn7Chrom.from_txt" in snippet.stdout
    assert "chrom.plot(mode=1)" in snippet.stdout


def test_inspect_router_cary(synthetic_cary_csv: Path):
    expected_docs = ["instruments/cary-winuv.md", "plotting.md"]
    expected_examples = [
        "plotting/average_and_std_band.py",
        "plotting/diff_spectrum_with_peaks.py",
    ]

    text = _run_cli("inspect", str(synthetic_cary_csv))
    assert text.returncode == 0, text.stderr
    _assert_text_recommendations(
        text.stdout, expected_docs=expected_docs, expected_examples=expected_examples
    )

    payload = _run_cli_json("inspect", str(synthetic_cary_csv))
    assert payload["format"] == "cary"
    _assert_recommended_schema(
        payload["recommended"],
        expected_docs=expected_docs,
        expected_examples=expected_examples,
        expected_path=str(synthetic_cary_csv),
    )

    snippet = _run_cli("inspect", str(synthetic_cary_csv), "--snippet")
    assert snippet.returncode == 0, snippet.stderr
    assert snippet.stdout == payload["recommended"]["snippet"]
    _assert_valid_snippet(snippet.stdout, expected_path=str(synthetic_cary_csv))
    assert "CaryAbsSpecCollection.from_csv" in snippet.stdout
    assert "'sampleA_1'" in snippet.stdout


def test_inspect_router_multiscan_fc():
    expected_docs = ["instruments/multiscan-fc.md", "plates.md"]
    expected_examples = ["multiscan_fc/example.py"]

    text = _run_cli("inspect", str(MULTISCAN_TXT))
    assert text.returncode == 0, text.stderr
    _assert_text_recommendations(
        text.stdout, expected_docs=expected_docs, expected_examples=expected_examples
    )

    payload = _run_cli_json("inspect", str(MULTISCAN_TXT))
    assert payload["format"] == "multiscan_fc"
    _assert_recommended_schema(
        payload["recommended"],
        expected_docs=expected_docs,
        expected_examples=expected_examples,
        expected_path=str(MULTISCAN_TXT),
    )

    snippet = _run_cli("inspect", str(MULTISCAN_TXT), "--snippet")
    assert snippet.returncode == 0, snippet.stderr
    assert snippet.stdout == payload["recommended"]["snippet"]
    _assert_valid_snippet(snippet.stdout, expected_path=str(MULTISCAN_TXT))
    assert "MultiWellPlateFC.from_exported_file" in snippet.stdout


def test_generated_snippets_actually_execute(
    tmp_path: Path,
    synthetic_sda: Path,
    synthetic_chi650f_files: tuple[Path, Path],
    synthetic_cary_csv: Path,
):
    """Spot-check that generated ``--snippet`` scripts execute end-to-end."""
    eis_file, cv_file = synthetic_chi650f_files
    targets = [
        synthetic_sda,
        SOFTMAX_SPECTRUM_TXT,
        SOFTMAX_KINETIC_TXT,
        eis_file,
        cv_file,
        NANODROP_A280_TSV,
        UNICORN_TXT,
        synthetic_cary_csv,
        MULTISCAN_TXT,
    ]
    for target in targets:
        res = _run_cli("inspect", str(target), "--snippet")
        assert res.returncode == 0, (target, res.stderr)
        script = "import matplotlib\nmatplotlib.use('Agg')\n" + res.stdout
        run = subprocess.run(
            [sys.executable, "-c", script],
            cwd=str(tmp_path),
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        assert run.returncode == 0, f"Snippet for {target} failed:\n{res.stdout}\n{run.stderr}"


def test_all_routed_doc_topics_exist():
    """Every doc path emitted by the 7-format router must exist in docs/."""
    cli = _load_cli_module()
    docs_dir = REPO_ROOT / "docs"
    sample_summaries = [
        {"format": "softmax_sda", "path": "a.sda"},
        {"format": "softmax_txt", "path": "a.txt", "plates": [{"method": "Spectrum"}]},
        {"format": "softmax_txt", "path": "a.txt", "plates": [{"method": "Kinetic"}]},
        {"format": "softmax_txt", "path": "a.txt", "plates": [{"method": "Endpoint"}]},
        {"format": "chi650f", "path": "a.bin", "technique": "CV"},
        {"format": "chi650f", "path": "a.bin", "technique": "EIS"},
        {"format": "nanodrop", "path": "a.tsv"},
        {"format": "unicorn7", "path": "a.txt"},
        {"format": "cary", "path": "a.csv"},
        {"format": "multiscan_fc", "path": "a.txt"},
    ]
    for summary in sample_summaries:
        rec = cli._build_recommendations(summary)
        for doc_topic in rec["docs"]:
            assert (docs_dir / doc_topic).is_file(), f"Missing doc topic: {doc_topic}"


def test_snippet_and_text_handle_spaces_in_path(tmp_path: Path):
    spaced_dir = tmp_path / "my data's dir"
    spaced_dir.mkdir()
    spaced_file = spaced_dir / "plate 1.txt"
    spaced_file.write_text(
        MULTISCAN_TXT.read_text(encoding="utf-8"), encoding="utf-8"
    )

    text = _run_cli("inspect", str(spaced_file))
    assert text.returncode == 0, text.stderr
    assert "Recommended next steps:" in text.stdout

    snippet = _run_cli("inspect", str(spaced_file), "--snippet")
    assert snippet.returncode == 0, snippet.stderr
    _assert_valid_snippet(snippet.stdout, expected_path=str(spaced_file))
