# Applied Photophysics Chirascan `.dsx` native binary support

Status: implemented (shipped in dvrazer 0.9.0).

## Motivation

Applied Photophysics Chirascan circular dichroism (CD) spectrometers store raw
acquisitions in proprietary `ProBinaryX` `.dsx` binary datastores containing
simultaneous CD ellipticity, per-point standard error (`SE`), detector high
voltage (`HV`), UV absorbance, detector DC voltage, sample count, temperature,
acquisition metadata, and audit logs.  Previously, users had to open Chirascan
Viewer on Windows to export CSV tables before analyzing spectra in Python.

This specification adds direct pure-Python `.dsx` reading under
`dvrazer.instruments.AppliedPhotophysics.chirascan` together with reusable
`CDSpectrum` and `CDSpectrumCollection` concrete types in
`dvrazer.concrete.spectroscopy`.

## `ProBinaryX` binary layout

Reverse-engineered and verified to 100% byte alignment on `8DH2-0Zn00001.dsx`
(2,695 bytes, 7 channels x 61 wavelengths):

The file is a byte-packed little-endian binary stream (no struct padding):

1. **Magic header C-string**: `"ProBinaryX\n<ctime timestamp>\0"`.
2. **Header flag bytes**: 2 raw bytes (observed `00 01`).
3. **GUID C-string**: `"{XXXXXXXX-XXXX-XXXX-XXXX-XXXXXXXXXXXX}\0"`.
4. **Creation timestamp C-string**: `"<ctime timestamp>\n\0"`.
5. **Pre-metadata header block**: 33 bytes in standard 1D scans containing
   header flags and the scan start/stop floats (e.g. `260.0f`, `200.0f`).
   The parser checks this standard offset first and falls back to locating
   `n_meta` immediately preceding the `#...` metadata string sequence when a
   variant file stores additional strings in the header.
6. **Metadata entries**: `uint32 n_meta` followed by `n_meta` NUL-terminated
   `"#Key: Value"` strings (`User`, `Date`, `Instrument`, `DetectorType`,
   `DichOS Calibration Correction Curve`, `HV (CDDC channel)`, `Time per point`,
   `Description`, `Concentration`, `Pathlength`, `Temperature`).
7. **Misc entries**: `uint32 n_misc` followed by `n_misc` NUL-terminated
   `"Key:Value"` strings (e.g. `Misc_AutoShutter:1`).
8. **Channel descriptors**: `uint32 n_channels` followed by `n_channels`
   NUL-terminated descriptor strings with optional CLI-style flags (e.g.
   `"CircularDichroism -autopm -mdeg -autoabs -autoscale"`, `"HV"`,
   `"Absorbance"`, `"Voltage"`, `"Count  -current 20000  -sampleperiod 250 -SE "`,
   `"SE"`, `"Temperature"`).
9. **Axis descriptors**: `uint32 n_axes` followed by `n_axes` records of
   `(axis_spec: cstr, n_pts: uint32, coords: float32[n_pts])`.  Wavelength
   descriptors carry slit bandwidth flags (`-en`, `-ex`).
10. **Data payload**: `uint32 n_bytes` validated against
    `n_channels * prod(axis_lengths) * 4`, followed by little-endian `float32`
    values reshaped to `(n_channels, *axis_lengths)`.
11. **Audit log entries**: `uint32 n_logs` followed by `n_logs` records of
    `(flag: uint8, title: cstr, message: cstr, tm: int32[9], user: cstr)`,
    where `tm` is a C `struct tm` (`tm_year + 1900`, `tm_mon + 1`, `tm_mday`,
    `tm_hour`, `tm_min`, `tm_sec`, `tm_isdst`, `tm_wday`, `tm_yday`).
12. **Trailer**: 4 trailing checksum/digest bytes preserved verbatim as raw
    bytes.

## Concrete layer: `CDSpectrum` and `CDSpectrumCollection`

Added to `dvrazer.concrete.spectroscopy` (and re-exported from `dvrazer.concrete`
and top-level `dvrazer`):

- `CDSpectrum(Spectrum)`:
  - `to_molar_ellipticity(concentration_m, pathlength_mm=10.0)` computes
    `[theta] = theta_mdeg / (c_M * l_mm)` in `deg·cm²·dmol⁻¹`.
  - `to_mre(concentration_m=..., n_residues=..., pathlength_mm=10.0)` or
    `to_mre(concentration_mg_ml=..., mrw=110.0, pathlength_mm=10.0)` computes
    mean residue ellipticity in `deg·cm²·dmol⁻¹`.
  - `to_delta_epsilon(concentration_m, pathlength_mm=10.0, n_residues=1)`
    computes `Delta epsilon = [theta] / (3298.2 * n_residues)` in `M⁻¹·cm⁻¹`.
  - All conversions use `ContinuousSignal1D` scalar multiplication so `value_std`
    is scaled identically and double conversion from non-`mdeg` units is
    rejected with `ValueError`.
- `CDSpectrumCollection(SpectrumCollection)`: collection of `CDSpectrum` curves.

## Instrument API: `AppliedPhotophysics.chirascan`

- `_dsx.py`: `parse_dsx(path)` and `parse_dsx_bytes(raw)` returning `ParsedDSX`
  for both 1D and N-D `.dsx` datastores.
- `scan.py`: `ChirascanScan(Signal1DCollection)` with `ChirascanScanPlotArgs`:
  - Sorts the independent axis into ascending order (e.g. `200 -> 260 nm`) so
    interpolation, peak finding, slicing, and signal arithmetic stay exact.
  - Maps `CircularDichroism` to `CDSpectrum` (attaching `SE` as `value_std` by
    default), `Absorbance` to `AbsorbSpec`, and remaining channels to `Spectrum`.
  - Defaults to `visible_signal_names = ["CircularDichroism", "HV"]` and
    `plot_args.mode = 2` with `col=1` (stacked vertical CD + HV panels).
  - Supports multi-dimensional `.dsx` slicing via `slice_index`.
  - Provides `load_cd_collection()` for multi-file comparison, buffer
    subtraction, and replicate averaging.
- CLI (`_dvrazer_cli.py`): `dvrazer inspect <file.dsx>` auto-detects `.dsx` /
  `ProBinaryX\n`, summarizes channels, axes, instrument metadata, CD range, and
  max HV, and emits a runnable native starter snippet with `--snippet`.
