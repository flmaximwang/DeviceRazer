"""Tests for the SoftMax Pro cuvette domain model.

Covers the shared :class:`SoftMaxPro_CuvetteData` signal (clipboard parity +
``from_spectrum``) and :class:`SoftMaxPro_CuvetteSet` (construction, Raw/Ref/
Raw-Ref arithmetic, OD/Transmission conversion, zero-reread view switching,
template samples, slicing and plotting).
"""

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import pytest

from dvrazer.abstract.signal_1d_collection import ContinuousSignal1DCollection
from dvrazer.instruments import SoftMaxPro_CuvetteData, SoftMaxPro_CuvetteSet

CLIPBOARD_TEXT = (
    "Wavelength\tTemperature (¡C)\tSample1\n"
    "200\t25.0\t0.10\n"
    "210\t25.0\t0.20\n"
    "220\t25.0\t0.30\n"
    "\n"
    "Ref\tTemperature (¡C)\tSample1\n"
    "200\t25.0\t0.02\n"
    "210\t25.0\t0.04\n"
    "220\t25.0\t0.06\n"
    "\n"
    "Raw-Ref\tTemperature (¡C)\tSample1\n"
    "200\t25.0\t0.08\n"
    "210\t25.0\t0.16\n"
    "220\t25.0\t0.24\n"
)

WAVELENGTHS = np.array([200.0, 210.0, 220.0, 230.0])
RAW_VALUES = np.array(
    [
        [0.10, 0.50, 1.00],
        [0.20, 0.55, 1.10],
        [0.30, 0.60, 1.20],
        [0.40, 0.65, 1.30],
    ]
)
REF_VALUES = np.array(
    [
        [0.02, 0.05, 0.10],
        [0.04, 0.05, 0.10],
        [0.06, 0.05, 0.10],
        [0.08, 0.05, 0.10],
    ]
)
WELL_NAMES = ["A1", "A2", "A3"]

TEMPLATE = [
    {"group": "Unknowns", "sample": "pre", "wells": ["A1", "A2"]},
    {"group": "Unknowns", "sample": "post", "wells": ["A3"]},
]


def _make_cuvette_set(**kwargs) -> SoftMaxPro_CuvetteSet:
    params = dict(
        wavelengths=WAVELENGTHS,
        raw_values=RAW_VALUES,
        ref_values=REF_VALUES,
        well_names=WELL_NAMES,
        template=TEMPLATE,
        name="enzyme-pre/capped",
    )
    params.update(kwargs)
    return SoftMaxPro_CuvetteSet.from_arrays(**params)


# --------------------------------------------------------------------------- #
# SoftMaxPro_CuvetteData
# --------------------------------------------------------------------------- #


def test_from_clipboard_backwards_compatible():
    curve = SoftMaxPro_CuvetteData.from_clipboard(text=CLIPBOARD_TEXT)
    assert isinstance(curve, SoftMaxPro_CuvetteData)
    assert curve.name == "Raw-Ref (Sample1)"
    assert list(curve.data.columns) == [
        "Wavelength (nm)",
        "Absorbance (OD) (cm⁻¹)",
    ]
    assert curve.axis_annotation.name == "Wavelength"
    assert curve.axis_annotation.unit == "nm"
    assert curve.value_annotation.name == "Absorbance (OD)"
    assert curve.value_annotation.unit == "cm⁻¹"
    np.testing.assert_allclose(curve.data.iloc[:, 1], [0.08, 0.16, 0.24])
    # _extra_metadata is kept for existing scripts ...
    assert curve._extra_metadata == {
        "section": "Raw-Ref",
        "sample_name": "Sample1",
        "temperature": 25.0,
        "mode": "OD",
    }
    # ... and .metadata is the same dict.
    assert curve.metadata is curve._extra_metadata


def test_from_clipboard_sections_and_transmission():
    raw = SoftMaxPro_CuvetteData.from_clipboard(text=CLIPBOARD_TEXT, section="Wavelength")
    assert raw.name == "Wavelength (Sample1)"
    np.testing.assert_allclose(raw.value, [0.10, 0.20, 0.30])

    ref = SoftMaxPro_CuvetteData.from_clipboard(text=CLIPBOARD_TEXT, section="Ref")
    assert ref.name == "Ref (Sample1)"
    np.testing.assert_allclose(ref.value, [0.02, 0.04, 0.06])

    transmission = SoftMaxPro_CuvetteData.from_clipboard(
        text=CLIPBOARD_TEXT, mode="Transmission"
    )
    assert transmission.value_annotation.name == "Transmission"
    assert transmission.value_annotation.unit == "%"
    assert transmission.metadata["mode"] == "Transmission"

    with pytest.raises(ValueError):
        SoftMaxPro_CuvetteData.from_clipboard(text=CLIPBOARD_TEXT, mode="Bogus")
    with pytest.raises(KeyError):
        SoftMaxPro_CuvetteData.from_clipboard(text=CLIPBOARD_TEXT, section="Missing")


def test_from_spectrum_shared_factory():
    signal = SoftMaxPro_CuvetteData.from_spectrum(
        WAVELENGTHS,
        [0.1, 0.2, 0.3, 0.4],
        name="A1",
        section="Raw",
        mode="OD",
        metadata={"sample_name": "A1"},
    )
    assert isinstance(signal, SoftMaxPro_CuvetteData)
    assert signal.name == "A1"
    assert list(signal.data.columns) == [
        "Wavelength (nm)",
        "Absorbance (OD) (cm⁻¹)",
    ]
    np.testing.assert_allclose(signal.data.iloc[:, 0], WAVELENGTHS)
    np.testing.assert_allclose(signal.value, [0.1, 0.2, 0.3, 0.4])
    assert signal.metadata["sample_name"] == "A1"
    assert signal.metadata["section"] == "Raw"
    assert signal.metadata["mode"] == "OD"
    assert signal.metadata is signal._extra_metadata

    t_signal = SoftMaxPro_CuvetteData.from_spectrum(
        WAVELENGTHS, [0.1, 0.2, 0.3, 0.4], name="A1", mode="Transmission"
    )
    assert t_signal.value_annotation.name == "Transmission"
    assert t_signal.value_annotation.unit == "%"

    with pytest.raises(ValueError):
        SoftMaxPro_CuvetteData.from_spectrum(
            WAVELENGTHS, [0.1, 0.2], name="A1"
        )  # length mismatch
    with pytest.raises(ValueError):
        SoftMaxPro_CuvetteData.from_spectrum(
            WAVELENGTHS, [0.1, 0.2, 0.3, 0.4], name="A1", mode="Bogus"
        )


# --------------------------------------------------------------------------- #
# SoftMaxPro_CuvetteSet construction
# --------------------------------------------------------------------------- #


def test_from_arrays_single_cuvette_1d():
    cset = SoftMaxPro_CuvetteSet.from_arrays(
        WAVELENGTHS,
        RAW_VALUES[:, 0],
        well_names=["A1"],
        name="single",
    )
    assert isinstance(cset, SoftMaxPro_CuvetteSet)
    assert isinstance(cset, ContinuousSignal1DCollection)
    assert cset.signal_names == ["A1"]
    assert cset.well_names == ("A1",)
    assert cset["A1"].name == "A1"
    assert isinstance(cset["A1"], SoftMaxPro_CuvetteData)
    assert cset.name == "single"
    np.testing.assert_allclose(cset["A1"].value, RAW_VALUES[:, 0])
    assert cset._raw_values.shape == (4, 1)


def test_from_arrays_multi_cuvette_metadata_and_annotations():
    cuvette_meta = [
        {"timestamp": "t1", "temperature": 25.0},
        {"timestamp": "t2", "temperature": 25.5},
        {"timestamp": "t3", "temperature": 26.0},
    ]
    cset = _make_cuvette_set(
        metadata={"experiment": "enzyme-pre", "section_name": "capped", "method": "Spectrum"},
        cuvette_metadata=cuvette_meta,
    )
    assert cset.signal_names == WELL_NAMES
    assert cset.visible_signal_names == WELL_NAMES
    assert cset.section == "Raw-Ref"
    assert cset.mode == "OD"
    assert cset.has_ref is True

    assert cset.axis_annotation.name == "Wavelength"
    assert cset.axis_annotation.unit == "nm"
    assert cset.value_annotation.name == "Absorbance (OD)"
    assert cset.value_annotation.unit == "cm⁻¹"
    for signal in cset.signals:
        assert signal.axis_annotation.name == "Wavelength"
        assert signal.axis_annotation.unit == "nm"
        assert signal.value_annotation.name == "Absorbance (OD)"
        assert signal.value_annotation.unit == "cm⁻¹"

    # Metadata always records name/section/mode/template plus caller keys.
    assert cset.metadata["name"] == "enzyme-pre/capped"
    assert cset.metadata["section"] == "Raw-Ref"
    assert cset.metadata["mode"] == "OD"
    assert cset.metadata["template"] == TEMPLATE
    assert cset.metadata["experiment"] == "enzyme-pre"
    assert cset.metadata["section_name"] == "capped"
    assert cset.metadata["method"] == "Spectrum"

    # Per-cuvette metadata is attached to each signal's metadata.
    for signal, expected in zip(cset.signals, cuvette_meta):
        assert signal.metadata["timestamp"] == expected["timestamp"]
        assert signal.metadata["temperature"] == expected["temperature"]
    assert cset.cuvette_metadata == cuvette_meta

    # Stored arrays are copies (not aliases of the caller's arrays).
    assert cset.wavelengths.flags.writeable is False
    assert cset._raw_values.flags.writeable is False
    assert cset._ref_values.flags.writeable is False
    assert not np.shares_memory(cset._raw_values, RAW_VALUES)


def test_from_arrays_shape_validation():
    with pytest.raises(ValueError):
        SoftMaxPro_CuvetteSet.from_arrays(
            WAVELENGTHS, RAW_VALUES, well_names=["A1", "A2"]
        )  # column count mismatch
    with pytest.raises(ValueError):
        SoftMaxPro_CuvetteSet.from_arrays(
            WAVELENGTHS, RAW_VALUES[:3, :], well_names=WELL_NAMES
        )  # row count mismatch
    with pytest.raises(ValueError):
        SoftMaxPro_CuvetteSet.from_arrays(
            WAVELENGTHS.reshape(2, 2), RAW_VALUES, well_names=WELL_NAMES
        )  # wavelengths not 1D
    with pytest.raises(ValueError):
        SoftMaxPro_CuvetteSet.from_arrays(
            WAVELENGTHS,
            RAW_VALUES,
            well_names=WELL_NAMES,
            ref_values=REF_VALUES[:, :2],
        )  # ref shape mismatch
    with pytest.raises(ValueError):
        SoftMaxPro_CuvetteSet.from_arrays(
            WAVELENGTHS, RAW_VALUES, well_names=["A1", "A1", "A2"]
        )  # duplicate well names
    with pytest.raises(ValueError):
        SoftMaxPro_CuvetteSet.from_arrays(
            WAVELENGTHS, RAW_VALUES, well_names=WELL_NAMES, section="Bogus"
        )
    with pytest.raises(ValueError):
        SoftMaxPro_CuvetteSet.from_arrays(
            WAVELENGTHS, RAW_VALUES, well_names=WELL_NAMES, mode="Bogus"
        )


# --------------------------------------------------------------------------- #
# Raw / Ref / Raw-Ref arithmetic and zero-reread switching
# --------------------------------------------------------------------------- #


def test_raw_ref_arithmetic():
    cset = _make_cuvette_set()
    np.testing.assert_allclose(cset["A1"].value, RAW_VALUES[:, 0] - REF_VALUES[:, 0])
    np.testing.assert_allclose(cset["A2"].value, RAW_VALUES[:, 1] - REF_VALUES[:, 1])
    np.testing.assert_allclose(cset["A3"].value, RAW_VALUES[:, 2] - REF_VALUES[:, 2])


def test_view_switching_zero_reread():
    cset = _make_cuvette_set()
    raw_store = cset._raw_values
    ref_store = cset._ref_values

    raw = cset.raw
    ref = cset.ref
    raw_ref = cset.raw_ref
    assert raw.section == "Raw"
    assert ref.section == "Ref"
    assert raw_ref.section == "Raw-Ref"
    assert cset.section == "Raw-Ref"  # original view is unchanged
    assert raw.mode == ref.mode == raw_ref.mode == "OD"

    # Switching shares the same underlying matrices (no re-reading/copying).
    assert raw._raw_values is raw_store
    assert raw._ref_values is ref_store
    assert ref._raw_values is raw_store
    assert raw_ref._raw_values is raw_store
    assert raw_ref._ref_values is ref_store
    assert raw.wavelengths is cset.wavelengths
    assert raw["A1"].value_annotation.name == "Absorbance (OD)"
    np.testing.assert_allclose(raw["A1"].value, RAW_VALUES[:, 0])
    np.testing.assert_allclose(ref["A1"].value, REF_VALUES[:, 0])
    np.testing.assert_allclose(raw_ref["A1"].value, RAW_VALUES[:, 0] - REF_VALUES[:, 0])
    assert raw_ref["A1"].metadata["section"] == "Raw-Ref"

    # Explicit .view(...) with default arguments keeps the current settings.
    assert cset.view().section == cset.section
    assert cset.view().mode == cset.mode
    assert cset.view(section="Raw").section == "Raw"
    assert cset.view(mode="Transmission").mode == "Transmission"

    # Switching back and forth between derived views still reads the stored
    # matrices, not the derived values.
    again = raw.view(section="Raw-Ref")
    np.testing.assert_allclose(again["A1"].value, RAW_VALUES[:, 0] - REF_VALUES[:, 0])
    assert again._raw_values is raw_store

    with pytest.raises(ValueError):
        cset.view(section="Bogus")
    with pytest.raises(ValueError):
        cset.view(mode="Bogus")


def test_missing_ref_behavior():
    raw_only = SoftMaxPro_CuvetteSet.from_arrays(
        WAVELENGTHS, RAW_VALUES, well_names=WELL_NAMES, section="Raw"
    )
    assert raw_only.has_ref is False
    assert raw_only.section == "Raw"
    assert raw_only._ref_values is None

    with pytest.raises(ValueError):
        raw_only.ref
    with pytest.raises(ValueError):
        raw_only.view(section="Ref")

    # Raw-Ref falls back to Raw with a UserWarning.
    with pytest.warns(UserWarning):
        fallback = raw_only.raw_ref
    assert fallback.section == "Raw-Ref"
    np.testing.assert_allclose(fallback["A1"].value, RAW_VALUES[:, 0])

    # Also when Raw-Ref is requested at construction time.
    with pytest.warns(UserWarning):
        constructed = SoftMaxPro_CuvetteSet.from_arrays(
            WAVELENGTHS, RAW_VALUES, well_names=WELL_NAMES, section="Raw-Ref"
        )
    np.testing.assert_allclose(constructed["A2"].value, RAW_VALUES[:, 1])

    # Explicit "Ref" section without ref values raises.
    with pytest.raises(ValueError):
        SoftMaxPro_CuvetteSet.from_arrays(
            WAVELENGTHS, RAW_VALUES, well_names=WELL_NAMES, section="Ref"
        )


# --------------------------------------------------------------------------- #
# OD / Transmission
# --------------------------------------------------------------------------- #


def test_od_vs_transmission():
    od = _make_cuvette_set(mode="OD")
    transmission = _make_cuvette_set(mode="Transmission")

    assert od.mode == "OD"
    assert transmission.mode == "Transmission"
    assert transmission.value_annotation.name == "Transmission"
    assert transmission.value_annotation.unit == "%"
    assert transmission["A1"].value_annotation.name == "Transmission"
    assert transmission["A1"].value_annotation.unit == "%"

    od_values = od["A1"].value
    np.testing.assert_allclose(
        transmission["A1"].value, 100.0 * np.power(10.0, -od_values)
    )
    np.testing.assert_allclose(
        od["A2"].value, RAW_VALUES[:, 1] - REF_VALUES[:, 1]
    )

    # Mode switching from an OD view converts with 100 * 10**(-OD).
    switched = od.view(mode="Transmission")
    assert switched.mode == "Transmission"
    assert switched.section == "Raw-Ref"
    np.testing.assert_allclose(
        switched["A3"].value,
        100.0 * np.power(10.0, -(RAW_VALUES[:, 2] - REF_VALUES[:, 2])),
    )

    # Raw -> Transmission also converts the raw track.
    raw_t = od.raw.view(mode="Transmission")
    np.testing.assert_allclose(
        raw_t["A1"].value, 100.0 * np.power(10.0, -RAW_VALUES[:, 0])
    )
    # Switching back to OD yields the original absorbance.
    np.testing.assert_allclose(raw_t.view(mode="OD")["A1"].value, RAW_VALUES[:, 0])


# --------------------------------------------------------------------------- #
# Template samples
# --------------------------------------------------------------------------- #


def test_template_and_samples():
    cset = _make_cuvette_set()
    assert cset.template == TEMPLATE
    assert cset.metadata["template"] == TEMPLATE
    assert cset.samples == {"pre": ["A1", "A2"], "post": ["A3"]}

    # Template wells not present in this cuvette set are filtered out.
    cset_small = SoftMaxPro_CuvetteSet.from_arrays(
        WAVELENGTHS,
        RAW_VALUES[:, :2],
        well_names=["A1", "A2"],
        template=TEMPLATE,
    )
    assert cset_small.template == [
        {"group": "Unknowns", "sample": "pre", "wells": ["A1", "A2"]}
    ]
    assert cset_small.samples == {"pre": ["A1", "A2"]}


def test_sample_slicing_and_chained_views():
    cset = _make_cuvette_set()
    pre = cset.sample("pre")
    assert isinstance(pre, SoftMaxPro_CuvetteSet)
    assert pre.name == "pre"
    assert pre.signal_names == ["A1", "A2"]
    assert pre.section == "Raw-Ref"
    assert pre.mode == "OD"
    assert pre.has_ref is True
    np.testing.assert_allclose(pre["A1"].value, RAW_VALUES[:, 0] - REF_VALUES[:, 0])
    np.testing.assert_allclose(pre["A2"].value, RAW_VALUES[:, 1] - REF_VALUES[:, 1])
    assert pre.metadata["name"] == "pre"
    assert pre._raw_values.shape == (4, 2)
    assert pre._ref_values.shape == (4, 2)
    assert pre._raw_values is not cset._raw_values
    np.testing.assert_allclose(pre._raw_values, RAW_VALUES[:, :2])
    np.testing.assert_allclose(pre._ref_values, REF_VALUES[:, :2])


def test_sample_chained_raw_and_transmission():
    cset = _make_cuvette_set()
    pre = cset.sample("pre")

    pre_raw = pre.raw
    assert pre.name == "pre" and pre.section == "Raw-Ref"  # unchanged
    assert pre_raw.section == "Raw"
    assert pre_raw.signal_names == ["A1", "A2"]
    np.testing.assert_allclose(pre_raw["A1"].value, RAW_VALUES[:, 0])
    np.testing.assert_allclose(pre_raw["A2"].value, RAW_VALUES[:, 1])

    pre_t = pre.view(mode="Transmission")
    assert pre_t.mode == "Transmission"
    assert pre_t.section == "Raw-Ref"
    assert pre_t.value_annotation.name == "Transmission"
    assert pre_t.value_annotation.unit == "%"
    np.testing.assert_allclose(
        pre_t["A1"].value,
        100.0 * np.power(10.0, -(RAW_VALUES[:, 0] - REF_VALUES[:, 0])),
    )

    pre_ref = pre.ref
    assert pre_ref.signal_names == ["A1", "A2"]
    np.testing.assert_allclose(pre_ref["A2"].value, REF_VALUES[:, 1])

    post = cset.sample("post")
    assert post.signal_names == ["A3"]
    np.testing.assert_allclose(post["A3"].value, RAW_VALUES[:, 2] - REF_VALUES[:, 2])


def test_sample_group_scoping_and_missing():
    template = [
        {"group": "G1", "sample": "dup", "wells": ["A1"]},
        {"group": "G2", "sample": "dup", "wells": ["A2", "A3"]},
    ]
    cset = _make_cuvette_set(template=template)
    # Same sample name across groups: wells are merged in insertion order.
    assert cset.samples == {"dup": ["A1", "A2", "A3"]}
    assert cset.sample("dup").signal_names == ["A1", "A2", "A3"]
    assert cset.sample("dup", group="G2").signal_names == ["A2", "A3"]
    assert cset.sample("dup", group="G1").signal_names == ["A1"]

    with pytest.raises(KeyError) as excinfo:
        cset.sample("missing")
    message = str(excinfo.value)
    assert "dup" in message  # lists available sample names

    with pytest.raises(KeyError):
        cset.sample("dup", group="Nope")


# --------------------------------------------------------------------------- #
# Annotations and plotting
# --------------------------------------------------------------------------- #


def test_set_default_annotations_and_plot():
    cset = _make_cuvette_set()
    cset.set_default_annotations()
    assert tuple(cset.axis_annotation.limit) == (200.0, 230.0)
    assert cset.axis_annotation.ticklabel_space_major is not None
    assert cset.value_annotation.ticklabel_space_major is not None

    fig, ax = cset.plot()
    try:
        assert ax.get_xlabel().startswith("Wavelength")
        assert len(ax.get_lines()) == len(WELL_NAMES)
    finally:
        plt.close(fig)

    # Plotting with a mode view and a sample sub-collection also works.
    transmission = cset.view(mode="Transmission")
    transmission.set_default_annotations()
    fig, ax = transmission.plot()
    plt.close(fig)

    pre = cset.sample("pre")
    pre.set_default_annotations()
    assert tuple(pre.axis_annotation.limit) == (200.0, 230.0)
    fig, ax = pre.plot()
    try:
        assert len(ax.get_lines()) == 2
    finally:
        plt.close(fig)

    # Averaging a sliced sample keeps plot configuration.
    averaged = pre.average_similar_signals()
    assert averaged.signal_names == ["A1", "A2"]
    fig, ax = averaged.plot()
    plt.close(fig)
