# Applied Photophysics Chirascan

- **Data format**: `.dsx` (native `ProBinaryX` binary datastore)
- **Package**: `dvrazer.instruments.AppliedPhotophysics.chirascan`
- **Flat imports**: `chirascan`, `ChirascanScan`, `ChirascanScanPlotArgs` (plus concrete types `CDSpectrum`, `CDSpectrumCollection` from `dvrazer`)

## Quick start

```python
from dvrazer.instruments import ChirascanScan, chirascan

# Read a native Chirascan .dsx scan (wavelength axis is stored ascending)
scan = ChirascanScan.from_dsx("sample.dsx")
print(scan.channels)          # ['CircularDichroism', 'HV', 'Absorbance', ...]
print(scan.cd[222], scan.cd.std[222])   # ellipticity (mdeg) and SE at 222 nm
print(scan.hv[200], scan.absorbance[200])

# Default plot: mode=2 stacked vertical panels of CircularDichroism (+/-SE) + HV
fig, axes = scan.plot()
fig.savefig("chirascan_cd.png", dpi=150, bbox_inches="tight")
```

## Channels and uncertainty propagation

Every channel recorded in the `.dsx` file is loaded into `ChirascanScan` (a
`Signal1DCollection`) on a shared ascending wavelength axis:

| Channel | Concrete type | Default visible | Notes |
|---|---|---|---|
| `CircularDichroism` | `CDSpectrum` | Yes | Stores `SE` in `value_std` when `attach_se=True` (default) |
| `HV` | `Spectrum` | Yes | Detector high voltage (V); watch for saturation above ~600–700 V |
| `Absorbance` | `AbsorbSpec` | No | Simultaneous UV absorbance |
| `Voltage`, `Count`, `SE`, `Temperature` | `Spectrum` | No | Available via `scan["Absorbance"]`, `scan.temperature`, etc. |

Because `scan.cd` carries `SE` in `value_std`, buffer subtraction and unit
conversions automatically propagate uncertainty:

```python
sample = ChirascanScan.from_dsx("protein.dsx")
buffer = ChirascanScan.from_dsx("buffer.dsx")

# Buffer subtraction with automatic Gaussian SE propagation
net_cd = sample.cd - buffer.cd

# Convert mdeg to Mean Residue Ellipticity (deg·cm²·dmol⁻¹) or Delta Epsilon
mre = net_cd.to_mre(
    concentration_m=1e-5,
    n_residues=100,
    pathlength_mm=sample.pathlength_mm or 10.0,
)
# Or using mass concentration (mg/mL) and mean residue weight (Da):
mre_mass = net_cd.to_mre(
    concentration_mg_ml=0.11,
    mrw=110.0,
    pathlength_mm=sample.pathlength_mm or 10.0,
)
delta_eps = net_cd.to_delta_epsilon(
    concentration_m=1e-5,
    pathlength_mm=sample.pathlength_mm or 10.0,
    n_residues=100,
)
```

## Multiple scans and collections

Use `chirascan.load_cd_collection` to collect one channel across a directory or
list of `.dsx` files into a `CDSpectrumCollection` (for replicate averaging or
overlaid titration plots):

```python
from dvrazer.instruments import chirascan

col = chirascan.load_cd_collection("cd_runs/", pattern="*.dsx")
avg = col.average_similar_signals(lambda name: name.rsplit("_", 1)[0])
avg.set_default_annotations()
fig, ax = avg.plot(mode=0)
```

## Plotting layouts and channel selection

- `scan.plot()` defaults to `mode=2` with `col=1` (CD on top with `±SE` shading,
  HV below).
- Switch visible channels at any time:
  `scan.visible_signal_names = ["CircularDichroism", "Absorbance", "HV"]`.
- Use `scan.plot(mode=1)` for a dual y-axis overlay or `scan.cd.plot()` for a
  CD-only figure.

## Metadata, export, and multi-dimensional files

- Structured properties: `scan.pathlength_mm`, `scan.concentration_m`,
  `scan.temperature_c`, `scan.time_per_point_s`, `scan.bandwidth_nm`,
  `scan.guid`, `scan.timestamp`, `scan.metadata`, `scan.misc`, and `scan.logs`.
- Export all channels on the ascending axis with `df = scan.to_dataframe()`.
- Multi-axis `.dsx` files (e.g. repeats or thermal ramps) can be inspected with
  `chirascan.parse_dsx(path)` or sliced into 1D scans via
  `ChirascanScan.from_dsx(path, slice_index=(0,))`.

See `examples/chirascan/example.py` and the
[Chirascan `.dsx` specification](../specs/chirascan-dsx.md).
