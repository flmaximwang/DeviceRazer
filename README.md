# DVRazer

DVRazer (import name `dvrazer`) is a Python library for processing, analyzing and
visualizing data from many kinds of scientific instruments. It gives experimental
data a unified data model and processing framework: vendor exports become signals
with their physical meaning attached, and the same analysis and plotting code works
across instruments.

## Features

- **A unified data model** — a layered abstraction `Signal` → `Signal1D` /
  `Signal2D` → instrument-specific signals, so all instrument data is handled the
  same way.
- **A built-in description-annotation system** — every data dimension carries its
  name, unit, range and tick labels, which keeps plotting and presentation simple.
- **Automated plotting** — several plotting modes (overlaid lines, multiple axes,
  faceted panels) with automatic axis scaling and labels.
- **Data operations** — signal arithmetic (add / subtract / multiply / divide),
  interpolation (`sig[axis]`, `sig.value[axis]`, `sig.std[axis]`), peak detection,
  region integration, smoothing and baseline correction.
- **Instrument data parsing** — built-in importers for several instrument vendors.

## Installation

Install the `dvrazer` CLI and library with [uv](https://docs.astral.sh/uv/)
(recommended: it installs the package, its self-contained Python runtime and
the `dvrazer` command on your `PATH` in one step):

```bash
uv tool install git+https://github.com/flmaximwang/DVRazer.git

# Editable install from a local checkout (development).
uv tool install -e .
```

`pip` works too if you prefer to manage the environment yourself:

```bash
pip install git+https://github.com/flmaximwang/DVRazer.git
```

Requirements: Python ≥ 3.12, `numpy`, `pandas`, `matplotlib`, `scipy`,
`scikit-learn`, `pyimpspec`, `schemdraw` and `xlrd`. `xlrd` is the Excel
engine that reads the Unicorn 5 `.xls` exports (the parser calls
`pandas.read_excel` on them).

## Quickstart

```python
from dvrazer import ContinuousSignal1D, Signal1DCollection

# Read a spectrum; axis name and unit are detected automatically.
sig = ContinuousSignal1D.from_csv("uv_vis_spectrum.csv")

# Interpolate a value at a given axis position.
value_at_540nm = sig[540]

# Find the peak between 500 and 600 nm.
peak_axis, peak_value = sig.get_peak_between(500, 600)

# Load a folder of spectra, align them and plot them in one figure.
collection = Signal1DCollection.from_folder("data/folder/")
collection.set_default_annotations()
fig, ax = collection.plot()
```

Runnable examples live in `examples/` for every supported instrument except the
Agilent Cary WinUV; see [Getting started](docs/getting-started.md) for the full
table and how to run them.

## Loading data

`Signal` and its subclasses can read CSV files directly:

```python
from dvrazer import Signal

sig = Signal.from_csv("data.csv")
sig.to_csv("export.csv")
```

Use `from_data(...)` to build a signal from an existing `pandas.DataFrame`. The
[Signal1D](docs/concepts/signal-1d.md) page covers interpolation, arithmetic,
peak detection and filtering.

## Query bundled docs, examples and data from the CLI

The English documentation and runnable examples ship inside the installed
`dvrazer` package, and the `dvrazer` command exposes them directly. Coding
agents (and humans) can **query the bundled documentation, inspect runnable
examples, and summarize instrument data files without opening the repository or
guessing an interpreter path**:

```bash
dvrazer docs                                  # list every bundled docs page
dvrazer docs --search "impedance"             # search all docs for a phrase
dvrazer docs instruments/softmax-pro          # print one page (path or unique stem)
dvrazer examples                              # list the runnable example scripts
dvrazer examples softmax_pro/cuvette/example  # print a script's source
dvrazer examples softmax_pro/cuvette/example.py --copy-to ./work
dvrazer inspect data/20261224.sda             # summarize an instrument export
dvrazer inspect data/20261224.sda --json      # machine-readable summary
dvrazer info                                  # version, python, docs and examples paths
```

`dvrazer path <docs|examples|python>` prints a single resolved path — the
`uv tool` interpreter is `dvrazer path python` (for example
`~/.local/share/uv/tools/dvrazer/bin/python`), so you can run an analysis script
directly without maintaining a separate virtual environment:

```bash
"$(dvrazer path python)" analysis.py
# equivalent to: ~/.local/share/uv/tools/dvrazer/bin/python analysis.py
```

Python callers can keep using the library API, which points at the same bundled
material:

```python
import dvrazer

dvrazer.bundle_path("docs")      # pathlib.Path to the bundled docs
dvrazer.bundle_path("examples")  # pathlib.Path to the bundled examples
```

`bundle_path(kind)` accepts `"docs"` or `"examples"`; it looks in the installed
package first and falls back to the repository checkout for editable /
development installs, and raises `FileNotFoundError` when neither exists. See
[CLI & bundled docs and examples](docs/index.md#cli--bundled-docs-and-examples)
for the full command reference.

## Supported instruments

Agilent ChemStation HPLC and Cary WinUV, CH Instruments CHI660E and CHI650F,
Cytiva / GE Healthcare Unicorn 5 and 7, Molecular Devices SoftMax Pro, and
Thermo Fisher NanoDrop 2000 and Multiskan FC. See
[Supported instruments](docs/instruments/index.md) for data formats, module paths
and the flat-import list.

## Documentation

- [Documentation index](docs/index.md) — the full map of the docs tree.
- [Getting started](docs/getting-started.md) — installation, first example, examples.
- [Architecture](docs/concepts/architecture.md) — package layers, class hierarchy, conventions.
- [Signal1D](docs/concepts/signal-1d.md) — interpolation, arithmetic, peaks, filtering.
- [Plotting](docs/plotting.md) — plotting modes and figure layout.
- [Multi-well plates](docs/plates.md) — plate handling and calibration.
- [Contributing](docs/development/contributing.md) — the uv workflow and commit rules.
- [Adding an instrument](docs/development/adding-an-instrument.md) — writing a parser.

## License

DVRazer is released under the terms in the [LICENSE](LICENSE) file.
