# Molecular Devices SoftMax Pro

- **Data formats**: SDA (native binary), TXT (UTF-16 LE), XLS
- **Module**: `dvrazer.instruments.MolecularDevices.softmax_pro`
- **Flat imports**: `SoftMaxPro_Project`, `SoftMaxPro_Protocol`,
  `SoftMaxPro_CuvetteData`, `SoftMaxPro_CuvetteSet`
- **Supported reads**: kinetic, endpoint and spectrum modes; absorbance and
  fluorescence detection; cuvette sets (`.sda` `CuvetteSet` sections)

## Reading a project

`SoftMaxPro_Project.from_file` dispatches by file suffix (`.sda`, `.txt`,
`.xls`); use `from_sda` / `from_txt` / `from_xls` (or `read_sda` / `read_txt` /
`read_xls`), or the module-level helpers `read_file` / `read_sda` / `read_txt`,
to pick the format explicitly:

```python
from dvrazer.instruments import SoftMaxPro_Project

project = SoftMaxPro_Project.read_txt("plate_reader_data.txt")
plate = project["Plate Name"]              # get the named plate
kinetic_data = plate["A1"]                 # kinetic curve
kinetic_data.plot_at(ax)

# Any SoftMax Pro file (dispatches on the suffix)
project = SoftMaxPro_Project.from_file("20261224.sda", section="Raw-Ref", mode="OD")
project = SoftMaxPro_Project.from_sda("20261224.sda", section="Raw-Ref", mode="OD")
project = SoftMaxPro_Project.from_txt("plate_reader_data.txt")
```

If the export also contains reduction groups (the `Group:` blocks), such as a BCA
quantification standard-curve group `Standards` and the sample groups, fetch them
with `project.group(name)`:

```python
standards = project.group("Standards")     # BCA standard-curve group
standards.data                             # Conc / Value / MeanValue ... table
plate = project["Plate1"]                  # Endpoint read as a MultiWellPlate
plate["A", 1]                              # access a well value
```

## Native `.sda` files

`SoftMaxPro_Project.from_sda(path, section="Raw-Ref", mode="OD")` (or
`from_file`) reads SoftMax Pro's native binary `ProtocolAndData` files directly
— no manual export per section is needed. Every parsed block (cuvette set,
group, and future plate sections) uses the unconditional canonical name
`"{experiment}/{section}"`, e.g. `"enzyme-pre/capped"`, `"enzyme-20m/1"`,
`"enzyme-pre/Peak"`, and records `experiment` and `section_name` in its
`metadata`:

```python
from dvrazer.instruments import SoftMaxPro_Project

project = SoftMaxPro_Project.from_file("20261224.sda")  # or from_sda(...)
project.experiments            # ['BasicEndpoint', 'enzyme-20m', ..., 'enzyme-pre', ...]
project.cuvette_sets           # [SoftMaxPro_CuvetteSet, ...]
project.groups                 # [SoftMaxPro_Group, ...]
project.notes                  # [{"experiment", "name", "text"}, ...]
project.block_names            # ['enzyme-20m/Peak', 'enzyme-20m/1', ...]

cuvette_set = project["enzyme-pre/capped"]     # SoftMaxPro_CuvetteSet
sub = project.experiment("enzyme-pre")         # filtered project (KeyError if absent)
sub["enzyme-pre/Peak"]                         # SoftMaxPro_Group (columns/sample tables)
```

### `SoftMaxPro_CuvetteSet`

One `CuvetteSet` section (one or many cuvettes) is a `ContinuousSignal1DCollection`
whose signals are `SoftMaxPro_CuvetteData` objects named by cuvette ID (`"A1"`
… `"A12"`, `"B1"` … `"B9"`), so indexing and plotting match
`SoftMaxPro_Plate_Spectrum`. The underlying Raw and optional Ref matrices are
stored, so switching between tracks and modes re-reads nothing:

```python
cuvette_set["A1"].plot()                       # one cuvette
cuvette_set.raw                                # Raw track
cuvette_set.ref                                # Ref track (ValueError if absent)
cuvette_set.raw_ref                            # Raw - Ref (falls back to Raw + warning if no Ref)
cuvette_set.view(section="Ref", mode="OD")     # Raw-Ref | Raw | Ref  x  OD | Transmission
cuvette_set.view(mode="Transmission")          # 100 * 10 ** (-OD)

cuvette_set.samples                            # {'pre': ['A1', 'A2', 'A3'], 'post-0m': [...], ...}
cuvette_set.sample("pre")                      # filtered SoftMaxPro_CuvetteSet (template grouping)
cuvette_set.template                           # [{"group", "sample", "wells"}, ...]
cuvette_set.metadata["read_mode"]              # "Absorbance" (instrument read mode from ReaderSettings)
cuvette_set.metadata["mode"]                   # "OD" (view mode)
```

- `section` is `"Raw-Ref"`, `"Raw"` or `"Ref"`; `mode` is `"OD"` or
  `"Transmission"`. From `from_sda(section=..., mode=...)` you can set the
  initial view for every cuvette set; `view()` returns a new cuvette set.
- `sample(name)` keeps the Raw/Ref matrices of the selected cuvettes, so
  `.raw`, `.ref`, `.view()`, `.average_similar_signals()` and `.plot()` all
  continue to work on the subset (`sample(name)` raises `KeyError` listing the
  available sample names if the template assigns no wells to `name`).
- `metadata` also carries `name`, `experiment`, `section_name`, `method`
  (`"Spectrum"`), `wavelength_min`/`wavelength_max`/`wavelength_interval`,
  `data_point_num`, `cuvette_count`, `device_info`, `temperature_info`,
  `read_details`, per-cuvette `cuvettes` metadata and `template`.
- Groups from `.sda` reuse `SoftMaxPro_Group` (`name`, `columns`, `data`,
  `summaries`, `metadata`); formula evaluation is not performed, so `data`
  lists the template's `(Sample, Well)` assignments.

See the runnable example `examples/softmax_pro/cuvette/sda_overview.py` for a
full CLI walkthrough (summary + plot of a cuvette set or a template sample
subset).

## Post-processing with `SoftMaxPro_Protocol`

Use `SoftMaxPro_Protocol` to define standard curves per well and back-calculate
unknown well concentrations (standard groups with a `fit` key of `"linear"` use
linear regression):

```python
from dvrazer.instruments import SoftMaxPro_Protocol

standards = {
    "name": "standards",
    "type": "standards",
    "fit": "linear",                                  # fit method: linear (linear regression)
    "series": [
        {"value": 0, "unit": "mg/ml", "wells": ["A1", "A2", "A3"]},
        {"value": 0.125, "unit": "mg/ml", "wells": ["B1", "B2", "B3"]},
        # ... the remaining standard concentrations
    ],
}
sample = {"name": "20mMTris", "type": "unknown", "wells": ["A4", "B4", "C4", "D4"]}
# Sample with a dilution series: each series entry is one dilution gradient and
# dilution_factor is that gradient's dilution factor.
elution = {
    "name": "Elution",
    "type": "unknown_dilution",
    "series": [
        {"dilution_factor": 1.0, "wells": ["B4", "B5", "B6"]},
        {"dilution_factor": 2.0, "wells": ["C4", "C5", "C6"]},
        {"dilution_factor": 4.0, "wells": ["D4", "D5", "D6"]},
    ],
}

protocol = SoftMaxPro_Protocol([standards, sample, elution])
protocol.apply(plate)                                 # returns self
protocol.results                                      # DataFrame: Well, Group, Value, InRange, Concentration, ...
protocol.summary                                      # one row per group (per gradient for dilution groups): Mean/SD/CV%, Dilution, AdjResult
protocol.plot_standard_curve()                        # standard-curve figure (Figure, with per-group mean ± error bars)
protocol.plot_standard_curve(groups=["Elution"])      # plot only the given unknown group(s)
protocol["Elution"]                                   # all well concentration results for a group name
protocol.fit_result                                   # linear regression result (slope, intercept, rvalue...)
```

The columns of `results` are `Well` (well), `Group` (group name), `Value`
(absorbance), `InRange` (whether the absorbance falls inside the standard range
`MinStd..MaxStd`, corresponding to SoftMax's `R` flag), `Concentration` (the
back-calculated concentration, **not corrected for dilution**) and `Unit` (the
concentration unit). The first row of each gradient also carries `MeanResult` /
`Std.Dev.` / `CV%` statistics, and `unknown_dilution` groups additionally have
`Dilution` (dilution factor) and `AdjResult` (= MeanResult × Dilution, corrected
back to the original sample concentration). `summary` is a summary table with one
row per `unknown` group and one row per dilution gradient of an
`unknown_dilution` group (n, mean and standard deviation of absorbance /
concentration, CV%, `nInRange`, `Dilution`, `AdjResult`).
`plot_standard_curve(groups=...)` defaults to `"all"` and plots every unknown
group; pass a group name (a string or a list) to plot only those groups. Each
gradient of a dilution group is plotted as one point and the legend shows the
dilution factor (e.g. `Elution 2×`).

`unknown_dilution` groups can also be analysed with a **dilution linear
regression**: regress the uncorrected back-calculated concentration (y) against
`1/dilution_factor` (x). Ideally `c_backcalc = c_original / dilution`, so **the
slope is the original sample concentration** and the intercept should be close to
0:

```python
protocol.dilution_fit                     # {group name: linregress result}, slope = original concentration
protocol.summary["FittedConcentration"]   # concentration from the fit (same for every row of a dilution group)
protocol.plot_unknown_dilution_curve()                     # dilution linearity figure (Figure)
protocol.plot_unknown_dilution_curve(groups=["Elution"])   # plot only the given dilution group(s)
```

On the dilution linearity plot each gradient is one point (x = `1/dilution`, with
the x-axis ticks labelled by the corresponding dilution factor) plus the group's
dashed regression line. The caption states the equation, R² and
`slope = ... (original concentration)`. Groups with fewer than 2 gradients in
`dilution_fit` are `None` (they cannot be regressed, and plotting raises
`ValueError`).
