# `uv tool` distribution, Agent-oriented CLI, and bundle cleanup

Status: implemented (shipped in dvrazer 0.8.0).

## Motivation

`dvrazer` already ships its English documentation and runnable examples inside
the wheel (`dvrazer/_bundle/{docs,examples}`) via `dvrazer.bundle_path()`.
However, relying solely on a Python function requires every human or coding
agent to first locate the specific Python interpreter where `dvrazer` is
installed before it can even read the docs. Meanwhile, `skills/` duplicates
reference material already maintained in `docs/` and `examples/`, and
`pyproject.toml` still declares two unused dependencies (`jupyterlab` and
`python-calamine`) that inflate every installation.

Making `dvrazer` installable as a `uv tool` with a fast, Agent-oriented CLI
solves all three problems at once:

- Agents can run `dvrazer docs`, `dvrazer examples`, `dvrazer inspect`, and
  `dvrazer info` from any directory on `$PATH` with zero environment guessing.
- Users can drop standalone conda/venv environments and run analysis scripts
  directly with the `uv tool` interpreter (`$(dvrazer path python)` /
  `~/.local/share/uv/tools/dvrazer/bin/python`), guaranteeing exact version
  alignment between the docs an agent reads and the runtime it executes.
- Removing `skills/`, `jupyterlab`, and `python-calamine` establishes `docs/`
  and `examples/` as the single source of truth and significantly shrinks the
  dependency footprint.

## Goals and non-goals

### Goals

- Remove unused core dependencies `jupyterlab` and `python-calamine` from
  `pyproject.toml` and refresh `uv.lock`.
- Remove the `skills/` directory, `tests/test_skill_symlink.py`, and `"skills"`
  from wheel force-includes and `dvrazer.bundle_path()`.
- Ship a fast, stdlib-only top-level CLI entrypoint `_dvrazer_cli.py` exposed as
  `[project.scripts] dvrazer = "_dvrazer_cli:main"`:
  - `dvrazer docs [topic] [--search <query>] [--json]`
  - `dvrazer examples [target] [--copy-to <dir>] [--force] [--json]`
  - `dvrazer path <docs|examples|python>`
  - `dvrazer info [--json]`
  - `dvrazer inspect <file> [--format <auto|...>] [--json]`
- Keep `docs`, `examples`, `path`, and `info` startup under ~50 ms by locating
  the bundle via `importlib.util.find_spec("dvrazer")` without importing
  `dvrazer` (and therefore without loading `numpy`, `pandas`, `matplotlib`,
  `scipy`, or `pyimpspec`).
- Update `README.md` and `docs/` to document `uv tool install`, direct usage of
  the tool's Python interpreter, and Agent CLI workflows.

### Non-goals

- Adding a `dvrazer python` wrapper subcommand (callers run the tool's
  `bin/python` directly, discoverable via `dvrazer path python` or
  `dvrazer info`).
- Adding new third-party CLI frameworks (`click`, `typer`, `rich`); the CLI
  uses Python's standard library `argparse` only.
- Removing `dvrazer.bundle_path("docs" | "examples")` from the Python API.

## Dependency and bundle cleanup

1. **`pyproject.toml`**:
   - Remove `"jupyterlab"` and `"python-calamine"` from `[project.dependencies]`.
   - Add:
     ```toml
     [project.scripts]
     dvrazer = "_dvrazer_cli:main"
     ```
   - Include `_dvrazer_cli.py` in `[tool.hatch.build.targets.wheel]` (via
     `force-include` or `packages` so both sdist-to-wheel builds and editable
     `uv tool install -e .` installs ship `_dvrazer_cli.py`).
   - Update `[tool.hatch.build.targets.wheel.force-include]` to bundle only:
     - `"docs" = "dvrazer/_bundle/docs"`
     - `"examples" = "dvrazer/_bundle/examples"`
2. **`uv.lock`**:
   - Regenerated with `uv lock` so locked packages and version match
     `pyproject.toml`.
3. **Removed files**:
   - `skills/` (`README.md`, `dvrazer/`, `dvrazer-add-instrument/`)
   - `tests/test_skill_symlink.py`
4. **`dvrazer/bundle.py`**:
   - `BundleKind = Literal["docs", "examples"]`.
   - `bundle_path("skills")` now raises `ValueError` listing `"docs"` and
     `"examples"`.

## CLI design (`_dvrazer_cli.py`)

### Fast bundle discovery without importing `dvrazer`

`_dvrazer_cli.py` lives at the top level alongside `dvrazer/` so running
`dvrazer ...` does **not** execute `dvrazer/__init__.py`.

Bundle resolution mirrors `dvrazer/bundle.py` without importing `dvrazer`:

1. Call `importlib.util.find_spec("dvrazer")` to find the `dvrazer/` package
   directory (`spec.submodule_search_locations[0]`) without executing package
   code.
2. Check `<pkg_dir>/_bundle/<kind>` first (installed wheel / `uv tool`).
3. Walk up from `<pkg_dir>` looking for `pyproject.toml` + `<kind>/`
   (editable / development checkout).
4. Otherwise exit with a clear error message.

Version is read via `importlib.metadata.version("dvrazer")` (falling back to
parsing `pyproject.toml` if metadata is absent).

### Subcommands

#### `dvrazer info [--json]`

Prints:
- `version`: installed `dvrazer` version
- `python`: `sys.executable` (e.g. `~/.local/share/uv/tools/dvrazer/bin/python`)
- `docs`: resolved path to bundled docs directory
- `examples`: resolved path to bundled examples directory

With `--json`, emits a JSON object with those four keys.

#### `dvrazer path <docs|examples|python>`

Prints the single resolved filesystem path followed by a newline, suitable for
shell substitution (e.g. `"$(dvrazer path python)" analysis.py`).

#### `dvrazer docs [topic] [--search <query>] [--json]`

- **No arguments**: lists all `.md` files under the docs directory in sorted
  order with their relative path (e.g. `instruments/softmax-pro.md`) and first
  `#` heading title.
- **`topic`**: resolves a doc page by:
  1. exact relative path (`instruments/softmax-pro.md`),
  2. relative path without `.md` (`instruments/softmax-pro`),
  3. unique stem match (`softmax-pro`, `plotting`, `index`).
  Prints the full Markdown content (or `{"path": ..., "title": ..., "content": ...}`
  with `--json`). If ambiguous or missing, prints matching candidates to
  stderr and exits with code `1`.
- **`--search <query>`**: case-insensitive substring search across all docs
  (returns `file`, `line`, `text` for each match; supports `--json`).

#### `dvrazer examples [target] [--copy-to <dir>] [--force] [--json]`

- **No arguments**: lists all `.py` scripts under `examples/` sorted by
  relative path with their module docstring title line.
- **`target` matching a directory** (e.g. `softmax_pro` or
  `softmax_pro/cuvette`): lists scripts inside that subdirectory.
- **`target` matching a script** (exact relative path, without `.py`, or unique
  stem):
  - Default: prints the script source (or JSON `{path, title, content}`).
  - `--copy-to <dir>`: copies the script into `<dir>` (and copies an adjacent
    `data/` directory when present, e.g. `examples/chemstation_hplc/data/`),
    refusing to overwrite existing files unless `--force` is passed.

#### `dvrazer inspect <file> [--format <auto|softmax|chi650f|nanodrop|unicorn7|cary|multiscan>] [--json]`

Lazy-imports only the relevant parser from `dvrazer.instruments` inside the
`inspect` handler and prints a concise summary (or structured JSON with
`--json`):

- **SoftMax Pro `.sda`**: document name, experiments, cuvette sets (canonical
  name, wavelength range, point count, cuvette count, well preview, template
  sample names & well counts), groups (canonical name, group type, column
  count, assignment count), note count.
- **SoftMax Pro `.txt` / `.xls`**: plates (name, method, mode, shape or signal
  count), groups (name, row count, columns).
- **CHI650F `.bin` / `.txt`**: technique (`CV` / `EIS`), instrument model,
  timestamp, data point count, segments or frequency range.
- **NanoDrop 2000 `.tsv`**: sample count, sample names, wavelength range.
- **Unicorn 7 `.txt`**: chromatogram count and signal names per chromatogram.
- **Cary WinUV `.csv`**: spectrum count, names, wavelength range.
- **Multiskan FC `.txt`**: plate shape and well count.

Auto-detection (`--format auto`) inspects file extension and lightweight header
bytes/lines (e.g. `0x0b "Binary File"` for `.sda`, `##BLOCKS=` UTF-16 LE for
SoftMax `.txt`/`.xls`, `Chrom.` UTF-16 LE for Unicorn 7, `.bin` for CHI650F,
`Potential/V` or `Freq/Hz` for CHI650F `.txt`, etc.) before invoking the
matched parser. Unrecognized or unreadable files print a clear error to stderr
and exit with code `1`.

## Verification plan

- `tests/test_cli.py`:
  - Verifies `_dvrazer_cli` runs `docs`, `examples`, `path`, `info` **without**
    importing `dvrazer` or `numpy` into `sys.modules`.
  - Tests `docs` listing, exact/stem lookup, ambiguity/miss exit codes,
    `--search`, and `--json`.
  - Tests `examples` listing, directory filtering, source printing,
    `--copy-to` (including `data/` copy and no-overwrite guard / `--force`).
  - Tests `path` for `docs`, `examples`, `python` and `info --json`.
  - Tests `inspect` on synthetic SoftMax `.sda`, real `tests/data/softmax_endpoint_bca.txt`,
    real `/Users/maxim/Downloads/20261224.sda` (when present), and invalid file
    handling.
- Updated repository guards:
  - `tests/test_bundle_path.py`, `tests/test_bundle_size.py`,
    `tests/test_wheel_bundle.py` (including slow wheel build/install test
    verifying `_dvrazer_cli.py`, `dvrazer` console script, and no `skills/`).
  - `tests/test_docs_size.py`, `tests/test_docs_links.py`,
    `tests/test_release_metadata.py`, `tests/test_examples_language.py`.
- Live `uv tool install --force -e /Users/maxim/Repositories/DeviceRazer`
  smoke verification of `dvrazer info`, `dvrazer docs`, `dvrazer examples`,
  `dvrazer inspect`, and `"$(dvrazer path python)" -m pytest`.
