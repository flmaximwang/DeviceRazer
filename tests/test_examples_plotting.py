"""Tests for ``examples/plotting/`` recipes and ``dvrazer examples`` CLI filters."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
CLI = REPO_ROOT / "_dvrazer_cli.py"
PLOTTING_DIR = REPO_ROOT / "examples" / "plotting"

PLOTTING_RECIPES: tuple[str, ...] = (
    "average_and_std_band.py",
    "diff_spectrum_with_peaks.py",
    "native_plot_with_overlays.py",
    "multi_series_styles.py",
)

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _run_cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(CLI), *args],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def _run_cli_json(*args: str) -> object:
    result = _run_cli(*args, "--json")
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


# ---------------------------------------------------------------------------
# Runnable plotting recipes
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("script_name", PLOTTING_RECIPES)
def test_plotting_recipe_runs_and_writes_png(script_name: str, tmp_path: Path):
    """Every plotting recipe runs standalone and writes a non-empty PNG."""
    script_path = PLOTTING_DIR / script_name
    assert script_path.is_file(), f"missing recipe: {script_path}"

    out_png = tmp_path / f"{script_path.stem}.png"
    env = os.environ.copy()
    env["MPLCONFIGDIR"] = "/tmp/mplcache"

    result = subprocess.run(
        [sys.executable, str(script_path), "-o", str(out_png)],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 0, (
        f"{script_name} failed (rc={result.returncode}):\n"
        f"STDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
    )
    assert out_png.is_file(), f"expected PNG output at {out_png}"
    raw = out_png.read_bytes()
    assert len(raw) > 1024, f"PNG output too small ({len(raw)} bytes)"
    assert raw.startswith(PNG_MAGIC), "output is not a valid PNG file"


# ---------------------------------------------------------------------------
# CLI listing, search, instrument, tag, and --print
# ---------------------------------------------------------------------------


def test_examples_listing_displays_tags():
    result = _run_cli("examples")
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()

    avg_line = next(
        (line for line in lines if line.startswith("plotting/average_and_std_band.py")),
        None,
    )
    assert avg_line is not None
    assert "[plotting, average, std-band, nan-filter]" in avg_line

    hplc_line = next(
        (line for line in lines if line.startswith("chemstation_hplc/example.py")),
        None,
    )
    assert hplc_line is not None
    assert "[" in hplc_line and "plot" in hplc_line


def test_examples_instrument_plotting_filter():
    payload = _run_cli_json("examples", "--instrument", "plotting")
    paths = [entry["path"] for entry in payload]
    assert paths == sorted(f"plotting/{name}" for name in PLOTTING_RECIPES)
    assert all(entry["instrument"] == "plotting" for entry in payload)

    # Case-insensitive and hyphen/underscore-insensitive matching.
    softmax = _run_cli_json("examples", "--instrument", "SoftMax-Pro")
    assert softmax
    assert all(entry["path"].startswith("softmax_pro/") for entry in softmax)


def test_examples_tag_filters():
    std_band = _run_cli_json("examples", "--tag", "std-band")
    std_paths = {entry["path"] for entry in std_band}
    assert {
        "plotting/average_and_std_band.py",
        "plotting/diff_spectrum_with_peaks.py",
        "plotting/multi_series_styles.py",
    }.issubset(std_paths)

    inset = _run_cli_json("examples", "--tag", "inset")
    assert [entry["path"] for entry in inset] == ["plotting/native_plot_with_overlays.py"]

    peak = _run_cli_json("examples", "--tag", "peak")
    peak_paths = {entry["path"] for entry in peak}
    assert "plotting/diff_spectrum_with_peaks.py" in peak_paths

    # Combined repeatable and comma-separated tags with --instrument.
    combined = _run_cli_json(
        "examples", "--instrument", "plotting", "--tag", "std-band", "--tag", "peak"
    )
    assert [entry["path"] for entry in combined] == [
        "plotting/diff_spectrum_with_peaks.py"
    ]
    comma_combined = _run_cli_json("examples", "--tag", "STD-BAND,LEGEND")
    assert [entry["path"] for entry in comma_combined] == [
        "plotting/multi_series_styles.py"
    ]


def test_examples_search_filter():
    # Matches source symbols as well as titles/paths (case-insensitive).
    rescale_hits = _run_cli_json("examples", "--search", "Signal.rescale")
    rescale_paths = {entry["path"] for entry in rescale_hits}
    assert "plotting/native_plot_with_overlays.py" in rescale_paths

    peak_hits = _run_cli_json("examples", "--search", "plot_peak_at")
    peak_paths = {entry["path"] for entry in peak_hits}
    assert "plotting/diff_spectrum_with_peaks.py" in peak_paths

    # Combine directory prefix target with --tag / --search.
    dir_filtered = _run_cli_json("examples", "plotting", "--search", "Line2D")
    assert [entry["path"] for entry in dir_filtered] == [
        "plotting/multi_series_styles.py"
    ]

    # Empty search result exits 0.
    no_match_text = _run_cli("examples", "--search", "zzzz-no-such-example-zzzz")
    assert no_match_text.returncode == 0
    assert "no examples match" in no_match_text.stdout
    assert _run_cli_json("examples", "--search", "zzzz-no-such-example-zzzz") == []


def test_examples_print_flag_and_errors(tmp_path: Path):
    expected_source = (PLOTTING_DIR / "average_and_std_band.py").read_text(
        encoding="utf-8"
    )

    before_target = _run_cli("examples", "--print", "plotting/average_and_std_band.py")
    assert before_target.returncode == 0, before_target.stderr
    assert before_target.stdout == expected_source

    after_target = _run_cli("examples", "plotting/average_and_std_band.py", "--print")
    assert after_target.returncode == 0, after_target.stderr
    assert after_target.stdout == expected_source

    # Directory target with --print must fail clearly.
    dir_err = _run_cli("examples", "--print", "plotting")
    assert dir_err.returncode == 1
    assert "directory" in dir_err.stderr.lower()

    # Missing target with --print must fail clearly.
    missing_err = _run_cli("examples", "--print")
    assert missing_err.returncode == 1
    assert "--print" in missing_err.stderr

    # Mutually exclusive with --copy-to.
    conflict_err = _run_cli(
        "examples",
        "--print",
        "plotting/average_and_std_band.py",
        "--copy-to",
        str(tmp_path / "copy"),
    )
    assert conflict_err.returncode == 1
    assert "--copy-to" in conflict_err.stderr


# ---------------------------------------------------------------------------
# Import hygiene
# ---------------------------------------------------------------------------


_NO_HEAVY_IMPORTS = """
import sys
sys.path.insert(0, {repo!r})
import _dvrazer_cli
for argv in (
    ["examples", "--tag", "std-band"],
    ["examples", "--search", "peak"],
    ["examples", "--instrument", "plotting", "--json"],
    ["examples", "--print", "plotting/average_and_std_band.py"],
):
    rc = _dvrazer_cli.main(argv)
    assert rc == 0, (argv, rc)
    for mod in ("dvrazer", "numpy", "pandas", "matplotlib"):
        assert mod not in sys.modules, (argv, f"{{mod}} was imported")
"""


def test_no_heavy_imports_in_examples_filters_and_print():
    """``dvrazer examples`` search/tag/instrument/print stay pure stdlib."""
    code = _NO_HEAVY_IMPORTS.format(repo=str(REPO_ROOT))
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 0, result.stderr
