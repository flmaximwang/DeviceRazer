"""End-to-end integration tests for the unified SoftMax Pro project interface.

Covers the ``from_file`` / ``from_sda`` / ``from_txt`` dispatch on
:class:`SoftMaxPro_Project`, the module-level ``read_file`` / ``read_txt`` /
``read_sda`` helpers, canonical ``experiment/section`` naming for ``.sda``,
:meth:`SoftMaxPro_Project.experiment`, dictionary-style lookup, and
:class:`SoftMaxPro_Group` schema parity between ``.txt`` and ``.sda``.

Synthetic ``.sda`` files are built with the reusable builders from
``tests/test_softmax_sda_binary.py``; a real-file integration test runs
against ``/Users/maxim/Downloads/20261224.sda`` when that fixture is present.
"""

from __future__ import annotations

import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dvrazer.instruments.MolecularDevices.softmax_pro import (  # noqa: E402
    SoftMaxPro_CuvetteSet,
    SoftMaxPro_Group,
    SoftMaxPro_Project,
    SoftMaxPro_Plate_Endpoint,
    read_file,
    read_sda,
    read_txt,
)
from dvrazer.instruments.MolecularDevices.softmax_pro._sda import (  # noqa: E402
    parse_sda_file,
)
from tests.test_softmax_sda_binary import (  # noqa: E402
    CUVETTE_SET_SECTION,
    GROUP_SECTION,
    NOTE_SECTION,
    build_cuvette_set,
    build_document,
    build_experiment,
    build_group_definition,
    build_group_definition_buckets,
    build_group_section,
    build_note_section,
    build_sda_bytes,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
BCA_TXT = REPO_ROOT / "tests" / "data" / "softmax_endpoint_bca.txt"
REAL_SDA = Path("/Users/maxim/Downloads/20261224.sda")

#: Schema shared by ``.txt`` ``Group Column`` tables and ``.sda`` groups.
GROUP_COLUMN_SCHEMA = ["Column", "Formula Name", "Formula", "Precision", "Notation"]


# ---------------------------------------------------------------------------
# Synthetic .sda fixtures
# ---------------------------------------------------------------------------


def _spectrum_matrix(n_points: int = 5, n_cuvettes: int = 1) -> np.ndarray:
    return np.arange(n_points * n_cuvettes, dtype=float).reshape(
        n_points, n_cuvettes
    ) * 0.01 + 0.1


def _build_synthetic_sda(
    *,
    exp1_raw: np.ndarray,
    exp1_ref: np.ndarray,
    exp1_wells: list[tuple[int, int, str]],
    exp1_template: list[tuple[str, str, list[tuple[int, int]]]],
    exp1_group_def: bytes,
) -> bytes:
    """Two experiments: ``Exp1`` has a cuvette set, a group and a note.

    The unique section names (``"1"``, ``"Peak"``, ``"Intro"``) exercise the
    unconditional ``experiment/section`` naming rule.
    """
    exp1_sections = [
        (CUVETTE_SET_SECTION, build_cuvette_set(
            "1",
            raw=exp1_raw,
            ref=exp1_ref,
            wells=exp1_wells,
            start=400.0,
            stop=408.0,
            step=2.0,
            template=exp1_template,
        )),
        (GROUP_SECTION, build_group_section("Peak")),
        (NOTE_SECTION, build_note_section("Intro", "<controls>hello</controls>")),
    ]
    exp1 = build_experiment(
        "Exp1",
        experiment_id="Experiment_11111111-1111-1111-1111-111111111111",
        sections=exp1_sections,
        group_definitions=build_group_definition_buckets(
            [("Standards", [exp1_group_def]), ("Unknowns", []), ("Custom", [])]
        ),
    )

    exp2_raw = _spectrum_matrix(n_points=4, n_cuvettes=1)
    exp2 = build_experiment(
        "Exp2",
        experiment_id="Experiment_22222222-2222-2222-2222-222222222222",
        sections=[
            (CUVETTE_SET_SECTION, build_cuvette_set(
                "scan",
                raw=exp2_raw,
                ref=exp2_raw * 0.5,
                wells=[(0, 0, "A1")],
                start=300.0,
                stop=306.0,
                step=2.0,
            )),
        ],
    )
    return build_document(
        document_name="SyntheticProject",
        document_guid="11111111-2222-3333-4444-555555555555",
        original_path=r"C:\Synthetic\project.sda",
        experiments=[exp1, exp2],
    )


@pytest.fixture
def synthetic_sda(tmp_path: Path) -> Path:
    raw = _spectrum_matrix(n_points=5, n_cuvettes=3)
    ref = raw * 0.25
    wells = [(0, 0, "A1"), (0, 1, "A2"), (0, 2, "A3")]
    template = [
        ("Peak", "pre", [(0, 0), (0, 1)]),
        ("Peak", "post", [(0, 2)]),
    ]
    group_def = build_group_definition(
        "Peak",
        "Standards",
        sample_names=["pre", "post"],
        columns=[
            ("Sample", "!SampleNames", "Sample"),
            ("Well", "!WellIDs", "Well"),
            ("Values", "!WellValues", "Values"),
            ("MeanValue", "Average(!WellValues)", "MeanValue"),
        ],
    )
    data = _build_synthetic_sda(
        exp1_raw=raw,
        exp1_ref=ref,
        exp1_wells=wells,
        exp1_template=template,
        exp1_group_def=group_def,
    )
    path = tmp_path / "synthetic.sda"
    path.write_bytes(data)
    return path


# ---------------------------------------------------------------------------
# from_file / read_file dispatch
# ---------------------------------------------------------------------------


def test_from_file_dispatches_sda_txt_and_xls(synthetic_sda: Path, tmp_path: Path):
    project = SoftMaxPro_Project.from_file(synthetic_sda)
    assert isinstance(project, SoftMaxPro_Project)
    assert project.experiments == ["Exp1", "Exp2"]
    assert project.project_metadata["source_format"] == "sda"

    txt_project = SoftMaxPro_Project.from_file(BCA_TXT)
    assert isinstance(txt_project, SoftMaxPro_Project)
    assert txt_project.project_metadata["source_format"] == "txt"
    assert txt_project.block_names == ["Plate1", "Standards", "SampleA"]

    xls_path = tmp_path / "export.xls"
    xls_path.write_bytes(BCA_TXT.read_bytes())
    xls_project = SoftMaxPro_Project.from_file(xls_path)
    assert isinstance(xls_project, SoftMaxPro_Project)
    assert xls_project.project_metadata["source_format"] == "xls"
    assert xls_project.block_names == ["Plate1", "Standards", "SampleA"]


def test_from_file_dispatch_is_case_insensitive(
    synthetic_sda: Path, tmp_path: Path
):
    upper = tmp_path / "synthetic.SDA"
    upper.write_bytes(synthetic_sda.read_bytes())
    project = SoftMaxPro_Project.from_file(upper)
    assert project.experiments == ["Exp1", "Exp2"]

    upper_txt = tmp_path / "export.TXT"
    upper_txt.write_bytes(BCA_TXT.read_bytes())
    assert SoftMaxPro_Project.from_file(upper_txt).block_names == [
        "Plate1",
        "Standards",
        "SampleA",
    ]


def test_from_file_unsupported_extension_raises_value_error(tmp_path: Path):
    bogus = tmp_path / "data.csv"
    bogus.write_text("x,y\n1,2\n")
    with pytest.raises(ValueError) as excinfo:
        SoftMaxPro_Project.from_file(bogus)
    message = str(excinfo.value)
    for suffix in (".sda", ".txt", ".xls"):
        assert suffix in message
    with pytest.raises(ValueError):
        SoftMaxPro_Project.from_file(tmp_path / "no_extension")


def test_module_level_read_file_helper(synthetic_sda: Path):
    project = read_file(synthetic_sda)
    assert project.experiments == ["Exp1", "Exp2"]
    txt_project = read_file(BCA_TXT)
    assert txt_project.block_names == ["Plate1", "Standards", "SampleA"]
    assert txt_project.experiments == []
    assert txt_project.cuvette_sets == []

    # ``read_file`` forwards keyword arguments to ``from_sda``.
    raw_view = read_file(synthetic_sda, section="Raw", mode="Transmission")
    cuvette_set = raw_view["Exp1/1"]
    assert cuvette_set.section == "Raw"
    assert cuvette_set.mode == "Transmission"

    with pytest.raises(ValueError):
        read_file(f"{synthetic_sda}.csv")


# ---------------------------------------------------------------------------
# .txt / read_txt parity
# ---------------------------------------------------------------------------


def test_from_txt_and_read_txt_parity_on_bca_export():
    from_cls = SoftMaxPro_Project.from_txt(BCA_TXT)
    from_helper = read_txt(BCA_TXT)
    for project in (from_cls, from_helper):
        assert len(project.blocks) == 3
        assert isinstance(project["Plate1"], SoftMaxPro_Plate_Endpoint)
        # Bare names preserved, no experiment prefix.
        assert project.block_names == ["Plate1", "Standards", "SampleA"]
        assert project.plate_name == ["Plate1"]
        assert project.group_names == ["Standards", "SampleA"]
        assert project.cuvette_set_names == []
        assert project.cuvette_sets == []
        assert project.experiments == []
        assert project.notes == []
        assert isinstance(project.metadata, list)
        assert project.project_metadata["source_format"] == "txt"
        # ``key in project`` works across all block kinds.
        assert "Plate1" in project
        assert "Standards" in project
        assert "SampleA" in project
        assert "Missing" not in project
        # Existing lookup helpers still work with bare names.
        assert isinstance(project.group("Standards"), SoftMaxPro_Group)
        with pytest.raises(KeyError):
            project["Missing"]


# ---------------------------------------------------------------------------
# Synthetic .sda project wiring
# ---------------------------------------------------------------------------


def test_from_sda_produces_cuvette_sets_groups_and_notes(synthetic_sda: Path):
    project = SoftMaxPro_Project.from_sda(synthetic_sda)

    assert project.experiments == ["Exp1", "Exp2"]
    assert project.notes == [
        {"experiment": "Exp1", "name": "Intro", "text": "<controls>hello</controls>"}
    ]
    assert project.project_metadata["source_format"] == "sda"
    assert project.project_metadata["source_path"] == str(synthetic_sda)
    assert project.project_metadata["document_name"] == "SyntheticProject"
    assert project.project_metadata["document_type"] == "ProtocolAndData"
    assert project.project_metadata["document_guid"] == (
        "11111111-2222-3333-4444-555555555555"
    )
    assert project.project_metadata["experiments"] == ["Exp1", "Exp2"]
    assert project.project_metadata["original_path"] == r"C:\Synthetic\project.sda"

    # Unconditional experiment/section naming even though section names are
    # unique in their experiments.
    assert project.block_names == ["Exp1/1", "Exp1/Peak", "Exp2/scan"]
    assert project.cuvette_set_names == ["Exp1/1", "Exp2/scan"]
    assert project.group_names == ["Exp1/Peak"]
    assert [type(block).__name__ for block in project.blocks] == [
        "SoftMaxPro_CuvetteSet",
        "SoftMaxPro_Group",
        "SoftMaxPro_CuvetteSet",
    ]

    # Every .sda block records experiment and section_name metadata.
    for block in project.blocks:
        assert block.metadata["experiment"] in ("Exp1", "Exp2")
        assert block.metadata["section_name"] == block.name.split("/", 1)[1]


def test_from_sda_lookup_and_contains(synthetic_sda: Path):
    project = SoftMaxPro_Project.from_sda(synthetic_sda)

    cuvette_set = project["Exp1/1"]
    assert isinstance(cuvette_set, SoftMaxPro_CuvetteSet)
    assert cuvette_set.name == "Exp1/1"
    assert cuvette_set.signal_names == ["A1", "A2", "A3"]

    group = project["Exp1/Peak"]
    assert isinstance(group, SoftMaxPro_Group)
    assert group.name == "Exp1/Peak"

    assert project.cuvette_set("Exp2/scan") is project["Exp2/scan"]
    assert project.group("Exp1/Peak") is group

    assert "Exp1/1" in project
    assert "Exp1/Peak" in project
    assert "Exp2/scan" in project
    assert "1" not in project
    assert "Peak" not in project

    with pytest.raises(KeyError) as excinfo:
        project["Nope"]
    message = str(excinfo.value)
    assert "Exp1/1" in message and "Exp1/Peak" in message and "Exp2/scan" in message

    with pytest.raises(KeyError) as excinfo:
        project.cuvette_set("Exp2/Missing")
    message = str(excinfo.value)
    assert "Exp1/1" in message and "Exp2/scan" in message

    with pytest.raises(KeyError) as excinfo:
        project.group("Exp2/Missing")
    assert "Exp1/Peak" in str(excinfo.value)


def test_from_sda_experiment_filter_produces_project(synthetic_sda: Path):
    project = SoftMaxPro_Project.from_sda(synthetic_sda)

    exp1 = project.experiment("Exp1")
    assert isinstance(exp1, SoftMaxPro_Project)
    assert exp1 is not project
    assert exp1.experiments == ["Exp1"]
    assert exp1.project_metadata["experiments"] == ["Exp1"]
    assert exp1.block_names == ["Exp1/1", "Exp1/Peak"]
    assert exp1.cuvette_set_names == ["Exp1/1"]
    assert exp1.group_names == ["Exp1/Peak"]
    assert [note["name"] for note in exp1.notes] == ["Intro"]

    exp2 = project.experiment("Exp2")
    assert exp2.block_names == ["Exp2/scan"]
    assert exp2.notes == []
    assert exp2.groups == []
    assert exp2.experiments == ["Exp2"]

    with pytest.raises(KeyError) as excinfo:
        project.experiment("Missing")
    message = str(excinfo.value)
    assert "Exp1" in message and "Exp2" in message


def test_from_sda_cuvette_set_metadata_and_template(synthetic_sda: Path):
    project = SoftMaxPro_Project.from_sda(synthetic_sda)
    cuvette_set = project["Exp1/1"]
    metadata = cuvette_set.metadata

    assert metadata["name"] == "Exp1/1"
    assert metadata["experiment"] == "Exp1"
    assert metadata["section_name"] == "1"
    assert metadata["method"] == "Spectrum"
    assert metadata["read_mode"] == "Absorbance"
    assert metadata["mode"] == "OD"
    assert metadata["wavelength_min"] == pytest.approx(400.0)
    assert metadata["wavelength_max"] == pytest.approx(408.0)
    assert metadata["wavelength_interval"] == pytest.approx(2.0)
    assert metadata["data_point_num"] == 5
    assert metadata["cuvette_count"] == 3
    assert metadata["device_info"].startswith("SpectraMax M2e")
    assert metadata["temperature_info"].strip().startswith("Mean Temperature : 26.4")
    assert metadata["read_details"].startswith("Start Read")
    assert len(metadata["cuvettes"]) == 3
    assert metadata["cuvettes"][0]["well"] == "A1"
    assert metadata["cuvettes"][0]["read_time"] == "2026/12/24 17:39"
    assert metadata["cuvettes"][0]["ref_time"] == "2026/12/24 17:38"
    assert metadata["cuvettes"][0]["device_info"].startswith("SpectraMax M2e")
    assert metadata["cuvettes"][0]["temperature_info"].strip().startswith(
        "Mean Temperature"
    )
    assert metadata["cuvettes"][0]["read_details"].startswith("Start Read")
    assert metadata["template"] == [
        {"group": "Peak", "sample": "pre", "wells": ["A1", "A2"]},
        {"group": "Peak", "sample": "post", "wells": ["A3"]},
    ]
    assert metadata["source_format"] == "sda"

    assert cuvette_set.samples == {"pre": ["A1", "A2"], "post": ["A3"]}
    assert cuvette_set.cuvette_metadata[0]["well"] == "A1"
    assert cuvette_set["A1"].metadata["read_time"] == "2026/12/24 17:39"

    # Raw-Ref arithmetic matches the synthetic matrices.
    raw = _spectrum_matrix(n_points=5, n_cuvettes=3)
    ref = raw * 0.25
    np.testing.assert_allclose(np.asarray(cuvette_set["A1"].value), raw[:, 0] - ref[:, 0])
    np.testing.assert_allclose(np.asarray(cuvette_set.raw["A2"].value), raw[:, 1])
    np.testing.assert_allclose(np.asarray(cuvette_set.ref["A3"].value), ref[:, 2])


def test_from_sda_group_schema_parity(synthetic_sda: Path):
    sda_project = SoftMaxPro_Project.from_sda(synthetic_sda)
    txt_project = SoftMaxPro_Project.from_txt(BCA_TXT)

    sda_group = sda_project["Exp1/Peak"]
    txt_group = txt_project.group("Standards")
    assert isinstance(sda_group, SoftMaxPro_Group)
    assert isinstance(txt_group, SoftMaxPro_Group)

    # Column schema matches the .txt Group Column schema.
    assert list(sda_group.columns.columns) == GROUP_COLUMN_SCHEMA
    assert list(txt_group.columns.columns) == GROUP_COLUMN_SCHEMA
    assert list(sda_group.columns["Column"]) == [1, 2, 3, 4]
    assert list(sda_group.columns["Formula Name"]) == [
        "Sample",
        "Well",
        "Values",
        "MeanValue",
    ]
    assert list(sda_group.columns["Formula"]) == [
        "!SampleNames",
        "!WellIDs",
        "!WellValues",
        "Average(!WellValues)",
    ]
    assert sda_group.columns["Precision"].isna().all()
    assert sda_group.columns["Notation"].isna().all()

    # Data holds the template assignments; no formula evaluation.
    assert list(sda_group.data.columns) == ["Sample", "Well"]
    assert len(sda_group.data) == 3
    assert list(sda_group.data["Sample"]) == ["pre", "pre", "post"]
    assert list(sda_group.data["Well"]) == ["A1", "A2", "A3"]
    assert len(sda_group.summaries) == 0

    # Group metadata records the source and experiment context.
    assert sda_group.metadata["experiment"] == "Exp1"
    assert sda_group.metadata["section_name"] == "Peak"
    assert sda_group.metadata["group_type"] == "Standards"
    assert sda_group.metadata["samples"] == ["pre", "post"]
    assert sda_group.metadata["source_format"] == "sda"
    assert txt_group.metadata == {} or "source_format" not in txt_group.metadata


def test_from_sda_group_without_assignments_still_parses(tmp_path: Path):
    """A group section with no matching template assignments is a valid empty table."""
    raw = _spectrum_matrix(n_points=3, n_cuvettes=1)
    section = build_cuvette_set("1", raw=raw, wells=[(0, 0, "A1")])
    group_def = build_group_definition(
        "Peak", "Standards", sample_names=["pre"],
        columns=[("Sample", "!SampleNames", "Sample")],
    )
    exp = build_experiment(
        "Exp1",
        sections=[
            (CUVETTE_SET_SECTION, section),
            (GROUP_SECTION, build_group_section("Peak")),
        ],
        group_definitions=build_group_definition_buckets(
            [("Standards", [group_def]), ("Unknowns", []), ("Custom", [])]
        ),
    )
    path = tmp_path / "empty_group.sda"
    path.write_bytes(build_document(experiments=[exp]))

    project = SoftMaxPro_Project.from_file(path)
    group = project["Exp1/Peak"]
    assert isinstance(group, SoftMaxPro_Group)
    assert list(group.data.columns) == ["Sample", "Well"]
    assert len(group.data) == 0
    assert list(group.columns.columns) == GROUP_COLUMN_SCHEMA
    assert len(group.columns) == 1
    assert group.metadata["source_format"] == "sda"


# ---------------------------------------------------------------------------
# Section / mode arguments and zero-reread views
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("section", "mode", "expected_section", "expected_mode"),
    [
        ("Raw-Ref", "OD", "Raw-Ref", "OD"),
        ("Raw", "OD", "Raw", "OD"),
        ("Ref", "OD", "Ref", "OD"),
        ("Raw-Ref", "Transmission", "Raw-Ref", "Transmission"),
        ("Raw", "Transmission", "Raw", "Transmission"),
        ("Ref", "Transmission", "Ref", "Transmission"),
    ],
)
def test_from_sda_and_from_file_pass_section_and_mode(
    synthetic_sda: Path,
    section: str,
    mode: str,
    expected_section: str,
    expected_mode: str,
):
    for project in (
        SoftMaxPro_Project.from_sda(synthetic_sda, section=section, mode=mode),
        SoftMaxPro_Project.from_file(synthetic_sda, section=section, mode=mode),
        read_sda(synthetic_sda, section=section, mode=mode),
        read_file(synthetic_sda, section=section, mode=mode),
    ):
        cuvette_set = project["Exp1/1"]
        assert cuvette_set.section == expected_section
        assert cuvette_set.mode == expected_mode
        assert cuvette_set["A1"].metadata["section"] == expected_section
        assert cuvette_set["A1"].metadata["mode"] == expected_mode
        # Derived view names follow the requested mode.
        expected_value_name = "Transmission" if mode == "Transmission" else "Absorbance (OD)"
        assert cuvette_set["A1"].value_annotation.name == expected_value_name


def test_cuvette_set_zero_reread_views(synthetic_sda: Path):
    project = SoftMaxPro_Project.from_sda(synthetic_sda)
    cuvette_set = project["Exp1/1"]
    raw_store = cuvette_set._raw_values
    ref_store = cuvette_set._ref_values

    raw = cuvette_set.raw
    ref = cuvette_set.ref
    raw_ref = cuvette_set.raw_ref
    assert raw.section == "Raw"
    assert ref.section == "Ref"
    assert raw_ref.section == "Raw-Ref"
    # All views share the stored matrices (no file re-reading or copying).
    for view in (raw, ref, raw_ref):
        assert view._raw_values is raw_store
        assert view._ref_values is ref_store
        assert view.wavelengths is cuvette_set.wavelengths
        assert view.name == "Exp1/1"

    raw_mat = _spectrum_matrix(n_points=5, n_cuvettes=3)
    ref_mat = raw_mat * 0.25
    np.testing.assert_allclose(np.asarray(raw["A1"].value), raw_mat[:, 0])
    np.testing.assert_allclose(np.asarray(ref["A1"].value), ref_mat[:, 0])
    np.testing.assert_allclose(
        np.asarray(raw_ref["A1"].value), raw_mat[:, 0] - ref_mat[:, 0]
    )

    switched = raw.view(section="Raw-Ref", mode="Transmission")
    assert switched.section == "Raw-Ref"
    assert switched.mode == "Transmission"
    np.testing.assert_allclose(
        np.asarray(switched["A1"].value),
        100.0 * np.power(10.0, -(raw_mat[:, 0] - ref_mat[:, 0])),
    )


def test_from_sda_without_ref_track_falls_back_to_raw(tmp_path: Path):
    raw = _spectrum_matrix(n_points=4, n_cuvettes=1)
    exp = build_experiment(
        "Exp1",
        sections=[
            (CUVETTE_SET_SECTION, build_cuvette_set("1", raw=raw, ref=None,
                                                    wells=[(0, 0, "A1")])),
        ],
    )
    path = tmp_path / "no_ref.sda"
    path.write_bytes(build_document(experiments=[exp]))
    project = SoftMaxPro_Project.from_file(path)
    cuvette_set = project["Exp1/1"]
    assert cuvette_set.has_ref is False
    assert cuvette_set.section == "Raw"
    np.testing.assert_allclose(np.asarray(cuvette_set["A1"].value), raw[:, 0])


# ---------------------------------------------------------------------------
# Real-file integration
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not REAL_SDA.exists(), reason="real .sda fixture not present")
def test_real_sda_project_structure():
    project = SoftMaxPro_Project.from_file(REAL_SDA)

    assert len(project.experiments) == 8
    assert project.experiments == [
        "BasicEndpoint",
        "enzyme-20m",
        "enzyme-120m",
        "enzyme-180m",
        "no-enzyme-0m",
        "no-enzyme-30m",
        "enzyme-pre",
        "no-enzyme-pre",
    ]
    assert len(project.cuvette_sets) == 17
    assert len(project.groups) == 7
    assert len(project.notes) == 1
    assert len(project.blocks) == 24

    # Block order follows the source section order within each experiment.
    assert project.block_names[:4] == [
        "enzyme-20m/Peak",
        "enzyme-20m/1",
        "enzyme-20m/2",
        "enzyme-20m/3",
    ]

    # Canonical naming is unconditional for every block.
    for name in project.block_names:
        assert "/" in name
        assert name in project
    assert "1" not in project
    assert "Peak" not in project

    # Project-level metadata.
    assert project.project_metadata["source_format"] == "sda"
    assert project.project_metadata["document_name"] == "20261224"
    assert project.project_metadata["document_type"] == "ProtocolAndData"
    assert project.project_metadata["document_guid"] == (
        "f32e5d44-fa88-4333-9b80-63ac2bdb7779"
    )
    assert "20261224.sda" in project.project_metadata["original_path"]
    assert project.project_metadata["experiments"] == project.experiments
    assert project.notes[0]["experiment"] == "BasicEndpoint"
    assert project.notes[0]["name"] == "Intro"
    assert "<controls" in project.notes[0]["text"]


@pytest.mark.skipif(not REAL_SDA.exists(), reason="real .sda fixture not present")
def test_real_sda_enzyme_20m_first_cuvette_set():
    project = SoftMaxPro_Project.from_file(REAL_SDA)

    cuvette_set = project["enzyme-20m/1"]
    assert isinstance(cuvette_set, SoftMaxPro_CuvetteSet)
    assert cuvette_set.name == "enzyme-20m/1"
    assert cuvette_set.signal_names == ["A1"]
    assert cuvette_set.section == "Raw-Ref"
    assert cuvette_set.mode == "OD"
    assert cuvette_set.metadata["experiment"] == "enzyme-20m"
    assert cuvette_set.metadata["section_name"] == "1"
    assert cuvette_set.metadata["method"] == "Spectrum"
    assert cuvette_set.metadata["read_mode"] == "Absorbance"
    assert cuvette_set.metadata["mode"] == "OD"
    assert cuvette_set.metadata["source_format"] == "sda"

    signal = cuvette_set["A1"]
    assert len(signal.data) == 151
    np.testing.assert_allclose(
        np.asarray(signal.data.iloc[:, 0]), np.linspace(350.0, 650.0, 151)
    )
    assert signal.data.iloc[0, 0] == pytest.approx(350.0)
    assert signal.data.iloc[-1, 0] == pytest.approx(650.0)

    raw_ref_values = np.asarray(signal.value)
    raw_values = np.asarray(cuvette_set.raw["A1"].value)
    ref_values = np.asarray(cuvette_set.ref["A1"].value)
    assert raw_ref_values[0] == pytest.approx(0.5689 - 0.0438)
    assert raw_values[0] == pytest.approx(0.5689)
    assert ref_values[0] == pytest.approx(0.0438)
    np.testing.assert_allclose(raw_ref_values, raw_values - ref_values)


@pytest.mark.skipif(not REAL_SDA.exists(), reason="real .sda fixture not present")
def test_real_sda_enzyme_pre_capped_samples_and_plot():
    project = SoftMaxPro_Project.from_file(REAL_SDA)

    capped = project["enzyme-pre/capped"]
    assert isinstance(capped, SoftMaxPro_CuvetteSet)
    assert len(capped.signal_names) == 21
    expected_wells = [
        "A1", "A2", "A3", "A4", "A5", "A6", "A7", "A8", "A9", "A10", "A11", "A12",
        "B1", "B2", "B3", "B4", "B5", "B6", "B7", "B8", "B9",
    ]
    assert capped.signal_names == expected_wells

    assert list(capped.samples) == [
        "pre",
        "post-0m",
        "post-30m",
        "post-60m",
        "post-12h",
    ]
    assert capped.samples["pre"] == ["A1", "A2", "A3"]

    pre = capped.sample("pre")
    assert isinstance(pre, SoftMaxPro_CuvetteSet)
    assert pre.signal_names == ["A1", "A2", "A3"]
    pre.set_default_annotations()
    fig, ax = pre.plot()
    try:
        assert len(ax.get_lines()) == 3
    finally:
        plt.close(fig)


@pytest.mark.skipif(not REAL_SDA.exists(), reason="real .sda fixture not present")
def test_real_sda_experiment_filtering():
    project = SoftMaxPro_Project.from_file(REAL_SDA)

    exp = project.experiment("enzyme-20m")
    assert isinstance(exp, SoftMaxPro_Project)
    assert exp.experiments == ["enzyme-20m"]
    assert exp.project_metadata["experiments"] == ["enzyme-20m"]
    assert exp.cuvette_set_names == [
        "enzyme-20m/1",
        "enzyme-20m/2",
        "enzyme-20m/3",
    ]
    assert exp.group_names == ["enzyme-20m/Peak"]
    assert len(exp.cuvette_sets) == 3
    assert len(exp.groups) == 1
    assert len(exp.blocks) == 4
    assert exp.notes == []

    with pytest.raises(KeyError) as excinfo:
        project.experiment("no-such-experiment")
    assert "enzyme-20m" in str(excinfo.value)


@pytest.mark.skipif(not REAL_SDA.exists(), reason="real .sda fixture not present")
def test_real_sda_group_columns_and_assignments():
    project = SoftMaxPro_Project.from_file(REAL_SDA)

    group = project["enzyme-pre/Peak"]
    assert isinstance(group, SoftMaxPro_Group)
    assert group.name == "enzyme-pre/Peak"
    assert list(group.columns.columns) == GROUP_COLUMN_SCHEMA
    assert len(group.columns) == 7
    assert list(group.data.columns) == ["Sample", "Well"]
    assert len(group.data) == 15
    # 5 samples x 3 wells.
    assert group.data["Sample"].value_counts().to_dict() == {
        "pre": 3,
        "post-0m": 3,
        "post-30m": 3,
        "post-60m": 3,
        "post-12h": 3,
    }
    assert group.metadata["experiment"] == "enzyme-pre"
    assert group.metadata["section_name"] == "Peak"
    assert group.metadata["group_type"] == "Standards"
    assert group.metadata["samples"] == [
        "pre",
        "post-0m",
        "post-30m",
        "post-60m",
        "post-12h",
    ]
    assert group.metadata["source_format"] == "sda"

    # Sanity check against the raw parser.
    parsed = parse_sda_file(REAL_SDA)
    parsed_group = next(
        g for e in parsed.experiments for g in e.groups if g.canonical_name == "enzyme-pre/Peak"
    )
    assert len(group.columns) == len(parsed_group.columns)
    assert len(group.data) == len(parsed_group.assignments)
