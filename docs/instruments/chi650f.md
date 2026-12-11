# CH Instruments CHI650F

- **Data formats**: `.bin` (native binary) and `.txt` (exported text), including mixed batches
- **Package**: `dvrazer.instruments.CH_Instruments.chi650f`
- **Flat imports**: `chi650f`, `CHI650FEIS`, `CHI650FCV`, `CHI650FImpedanceSpectrum`, `CHI650FVoltammegram`, `CHI650FCVPlotArgs`, `chi650fEIS`, `chi650fCV`

## Quick start

```python
from dvrazer.instruments import CHI650FEIS, CHI650FCV, chi650f

# Auto-detect technique (EIS or CV) from a single .bin or .txt file
sig = chi650f.read_file("cell_eis.bin")
print(sig.timestamp, sig.instrument_model, sig.parameters)

# Load a batch of EIS runs (supports .bin, .txt, or mixed lists/dicts)
eis = CHI650FEIS.from_exported_files(["run1.bin", "run2.txt"], name="Batch EIS")
print(eis.summary())
fig, ax = eis.plot_nyquist()
fig, axes = eis.plot_bode()

# Load CV files (potentials in .bin are reconstructed from scan parameters)
cv = CHI650FCV.from_folder("data/", pattern="*.bin")
cv.set_active_segments([1, 2])
fig, ax = cv.plot(mode=0)
```

## Public classes and helpers

| Symbol | Role | Base class |
|---|---|---|
| `CHI650FImpedanceSpectrum` | Single EIS (`IMP`) spectrum with derived `impedance`, `magnitude`, `phase_deg`, `metadata` | `ImpedanceSpectrum` |
| `CHI650FEIS` (`chi650fEIS`) | Collection of EIS spectra with `from_exported_files`, `from_bin`, `from_txt`, `from_folder`, `summary()` | `ImpedanceSpectrumCollection` |
| `CHI650FVoltammegram` | Single CV voltammogram with `potentials`, `currents`, `segments`, `segment_data()`, `metadata`, plus inherited `find_anodic_peak()`, `find_cathodic_peak()`, `analyze_redox_couple()`, `subtract_control()` | `Voltammegram` |
| `CHI650FCV` (`chi650fCV`) | Collection of CV voltammograms with `from_exported_files`, `from_bin`, `from_txt`, `from_folder`, `set_active_segments()`, `summary()` | `VoltammegramCollection` |
| `CHI650FCVPlotArgs` | Default plotting options for `CHI650F` CV (`mode=0`, `ax_size=(8, 6)`, `invert_y=True`, `show_endpoints="both"`, `show_direction=False`) | `VoltammegramPlotArgs` |
| `read_file`, `read_bin`, `read_txt` | Single-file readers that dispatch on technique (`IMP` → EIS, `CV` → CV) | — |

## Binary format notes

CHI650F `.bin` files store single-precision IEEE-754 floats in full precision (without the 4-significant-figure rounding applied during `.txt` export):

- **EIS (`IMP`)**: stores `[Freq, Freq, Z', Z"]` records; `CHI650FImpedanceSpectrum` also computes complex `impedance`, `magnitude` (`|Z|`), and `phase_deg` on demand.
- **CV (`CV`)**: stores only `Current (A)` in the payload; `Potential (V)` is reconstructed deterministically from `Init E`, `High E`, `Low E`, `Init P/N`, and `Sample Interval`, and segmented into 1-based `Segment` values.
- **Metadata preservation**: `metadata` retains `timestamp` (ISO 8601), `instrument_model`, `software_version`, `source_ref` (GBK-decoded when present), `source_format`, and normalized measurement `parameters`.

See `examples/chi650f/example.py` for a runnable synthetic example.
