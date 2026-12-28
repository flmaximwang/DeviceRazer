# DVRazer documentation

DVRazer (import name `dvrazer`) is a Python library for processing, analyzing and
visualizing data from many kinds of scientific instruments. It provides a unified
data model and processing framework for experimental data.

## What it gives you

- **A unified data model** — a layered abstraction `Signal` → `Signal1D` /
  `Signal2D` → instrument-specific signal classes, so all instrument data is
  handled the same way.
- **A built-in description-annotation system** — every data dimension carries its
  physical meaning (name, unit, limit, tick labels), which keeps plotting and
  presentation simple.
- **Automated plotting** — several plotting modes (overlaid lines, multiple axes,
  faceted panels) with automatic axis scaling and labels.
- **Data operations** — signal arithmetic (add / subtract / multiply / divide),
  interpolation (`sig[axis]`, `sig.value[axis]`, `sig.std[axis]`), peak detection,
  region integration, smoothing and baseline correction.
- **Instrument data parsing** — built-in importers for data exported by several
  instrument vendors.

## Documentation map

New here? Start with [Getting started](getting-started.md).

### Guides

| Page | What it covers |
|------|----------------|
| [Getting started](getting-started.md) | Installation, a first example, and the bundled example scripts |
| [Plotting](plotting.md) | Plotting modes (0/1/2), `plot_args`, replicate `±SD` bands, peak markers, native overlays, and recipes |
| [Multi-well plates](plates.md) | Reading plate data and calibration |

### Core concepts

| Page | What it covers |
|------|----------------|
| [Architecture](concepts/architecture.md) | The package layers, class hierarchy and key conventions |
| [Description annotations](concepts/desc-anno.md) | `DescAnno` / `ContDescAnno`: names, units, limits and ticks |
| [Signal](concepts/signal.md) | The `Signal` base class: `data`, `name`, `description_annotations` |
| [Signal1D](concepts/signal-1d.md) | The one-dimensional signal family, interpolation and arithmetic |
| [Signal collections](concepts/signal-collection.md) | Managing and comparing multiple signals |

### Instruments

| Page | Instrument / software |
|------|-----------------------|
| [Supported instruments](instruments/index.md) | The full instrument table, import paths and data-type coverage |
| [Agilent ChemStation](instruments/chemstation.md) | ChemStation HPLC exports |
| [Agilent Cary WinUV](instruments/cary-winuv.md) | Cary 100/300 absorbance scans |
| [Applied Photophysics Chirascan](instruments/chirascan.md) | Chirascan circular dichroism `.dsx` native binary datastores |
| [Unicorn (ÄKTA)](instruments/unicorn.md) | Cytiva / GE Healthcare Unicorn 5 and 7 |
| [SoftMax Pro](instruments/softmax-pro.md) | Molecular Devices plate-reader data (`.txt`/`.xls` exports and native `.sda` binary) and post-processing |
| [NanoDrop 2000](instruments/nanodrop2000.md) | Thermo Fisher NanoDrop 2000 TSV exports |
| [CHI660E](instruments/chi660e.md) | CH Instruments electrochemical workstation |
| [CHI650F](instruments/chi650f.md) | CH Instruments CHI650F binary (`.bin`) and `.txt` exports |
| [Multiskan FC](instruments/multiscan-fc.md) | Thermo Fisher Multiskan FC plate-reader exports |

### Development

| Page | What it covers |
|------|----------------|
| [Contributing](development/contributing.md) | The uv workflow (`uv sync`, `uv run pytest`, `uv build`) and repository rules |
| [Adding an instrument](development/adding-an-instrument.md) | How to write a new instrument parser |

### Specifications

| Page | What it covers |
|------|----------------|
| [Agent bundle](specs/agent-bundle.md) | Long-form 0.6.0 spec for shipping docs and examples inside the `dvrazer` package (its `skills/` part was later removed — see the CLI spec) |
| [SoftMax Pro .sda support](specs/softmax-pro-sda.md) | Native SoftMax Pro `.sda` binary parsing, `SoftMaxPro_CuvetteSet`, and the unified `from_file`/`from_sda`/`from_txt` interface |
| [Chirascan .dsx support](specs/chirascan-dsx.md) | Native Applied Photophysics Chirascan `ProBinaryX` `.dsx` binary parsing, `CDSpectrum`, and `ChirascanScan` |
| [uv tool CLI and bundle cleanup](specs/cli-and-uv-tool.md) | The `dvrazer` CLI, `uv tool` distribution, direct interpreter usage and removal of `skills/` |

## CLI & bundled docs and examples

The English documentation and runnable examples ship inside the installed
`dvrazer` package, and the `dvrazer` command makes them usable from any
directory without opening the repository or guessing an interpreter path. Coding
agents (and humans) can query the bundled documentation, inspect runnable
examples, and summarize instrument data files directly:

```bash
dvrazer docs                                  # list every bundled docs page
dvrazer docs --search "impedance"             # search all docs for a phrase
dvrazer docs instruments/softmax-pro          # print one page (path or unique stem)
dvrazer examples                              # list runnable examples with tags
dvrazer examples --search "error band"        # search examples by keyword
dvrazer examples --instrument softmax_pro     # filter examples by instrument
dvrazer examples --tag plot                   # filter examples by capability tag
dvrazer examples plotting/average_and_std_band.py --print
dvrazer examples softmax_pro/cuvette/example.py --copy-to ./work
dvrazer inspect data/20261224.sda             # summarize an export + recommended workflow
dvrazer inspect data/20261224.sda --snippet   # emit a runnable native starter script
dvrazer inspect data/20261224.sda --json      # machine-readable summary + recommendations
dvrazer info                                  # version, python, docs and examples paths
```

`dvrazer path <docs|examples|python>` prints one resolved path per line, ready
for shell substitution. The `uv tool` interpreter is `dvrazer path python` (for
example `~/.local/share/uv/tools/dvrazer/bin/python`), so an analysis script can
run directly with the same runtime that installed the docs — no separate
virtual environment required:

```bash
"$(dvrazer path python)" analysis.py
```

Python callers can use the library API, which resolves the same bundled
material:

```python
import dvrazer

docs = dvrazer.bundle_path("docs")          # .../dvrazer/_bundle/docs
examples = dvrazer.bundle_path("examples")  # .../dvrazer/_bundle/examples
```

`dvrazer.bundle_path(kind)` accepts `"docs"` or `"examples"`. It looks in the
installed package first and falls back to the repository checkout for editable /
development installs; if neither exists it raises `FileNotFoundError`.

## License

DVRazer is released under the terms in the [LICENSE](../LICENSE) file.
