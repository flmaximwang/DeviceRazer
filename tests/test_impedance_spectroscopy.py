import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pyimpspec
import pytest
import schemdraw

import dvrazer
from dvrazer.concrete import (
    EquivalentCircuit,
    ImpedancePlotArgs,
    ImpedanceSpectrum,
    ImpedanceSpectrumCollection,
    draw_circuit,
    inset_circuit,
    normalize_circuit_code,
    parse_circuit,
    plot_circuit,
)


def _randles_spectrum(name: str = "Randles") -> ImpedanceSpectrum:
    circuit = EquivalentCircuit(
        "R{R=15:s}(C{C=2e-5:dl}[R{R=180:ct}W{Y=1.5e-3:w}])"
    )
    freqs = np.geomspace(1e5, 0.1, 35)
    return circuit.simulate(freqs, name=name)


def test_top_level_and_package_exports():
    assert dvrazer.ImpedanceSpectrum is ImpedanceSpectrum
    assert dvrazer.ImpedanceSpectrumCollection is ImpedanceSpectrumCollection
    assert dvrazer.EquivalentCircuit is EquivalentCircuit
    assert dvrazer.draw_circuit is draw_circuit
    assert dvrazer.plot_circuit is plot_circuit
    assert dvrazer.inset_circuit is inset_circuit
    assert dvrazer.ImpedancePlotArgs is ImpedancePlotArgs


@pytest.mark.parametrize(
    ("raw", "expected_elements"),
    [
        ("R(Q[RW])", ["R", "Q", "R", "W"]),
        ("[R(RC)]", ["R", "R", "C"]),
        ("R0-p(R1,C1)", ["R", "R", "C"]),
        ("R_s-p(R_ct-W1,CPE_dl)", ["R", "R", "W", "Q"]),
        ("R0-p(R1-Wo1,C1)-p(R2,Ws1)", ["R", "R", "Wo", "C", "R", "Ws"]),
    ],
)
def test_circuit_parsing_cdc_and_impedance_style(
    raw: str, expected_elements: list[str]
):
    cdc = normalize_circuit_code(raw)
    assert isinstance(cdc, str) and cdc
    circ = EquivalentCircuit(raw)
    assert [e.get_symbol() for e in circ.elements] == expected_elements
    assert isinstance(parse_circuit(circ), pyimpspec.Circuit)


def test_impedance_style_preserves_labels():
    circ = EquivalentCircuit("R_s-p(R_ct-W1,CPE_dl)")
    labels = [(e.get_symbol(), e.get_label()) for e in circ.elements]
    assert labels == [("R", "s"), ("R", "ct"), ("W", ""), ("Q", "dl")]


def test_invalid_circuit_inputs_raise():
    with pytest.raises(ValueError):
        normalize_circuit_code("")
    with pytest.raises(ValueError):
        parse_circuit("R0-p(R1)")
    with pytest.raises(TypeError):
        parse_circuit(123)  # type: ignore[arg-type]


def test_simulate_and_pyimpspec_dataset_roundtrip():
    spec = _randles_spectrum("Sim A")
    ds = spec.to_pyimpspec()
    assert isinstance(ds, pyimpspec.DataSet)
    assert ds.get_label() == "Sim A"
    restored = ImpedanceSpectrum.from_pyimpspec(ds, name="Restored")
    assert restored.name == "Restored"
    np.testing.assert_allclose(restored.frequencies, spec.frequencies)
    np.testing.assert_allclose(restored.impedance, spec.impedance)
    df = spec.to_dataframe(include_derived=True)
    assert {"Z (ohm)", "Phase (deg)"}.issubset(df.columns)


def test_draw_and_plot_circuit_variants():
    # Covers IEEE/IEC resistors, CPE, Inductor, Warburg, Wo, Ws, Gerischer, ZARC
    for expr in [
        "R(Q[RW])",
        "R_s-p(R_ct-Wo1,CPE_dl)-L1",
        "R(C[RWs])",
        "R(Q[RG])",
        "RZarc",
    ]:
        drawing = draw_circuit(
            expr,
            left_terminal_label="WE",
            right_terminal_label="CE",
            element_style="ieee",
        )
        assert isinstance(drawing, schemdraw.Drawing)
        plt.close(drawing.fig.fig)

    fig_iec, ax_iec = plt.subplots()
    draw_circuit("R(CR)", ax=ax_iec, element_style="iec", show_values=True)
    assert not ax_iec.axison
    plt.close(fig_iec)

    fig_p, ax_p = plot_circuit("R(Q[RW])", title="Randles")
    assert ax_p.get_title() == "Randles"
    plt.close(fig_p)

    with pytest.raises(ValueError, match="element_style"):
        draw_circuit("R", element_style="invalid")  # type: ignore[arg-type]


def test_basic_nyquist_bode_and_circuit_inset():
    s1 = _randles_spectrum("Cell 1")
    s2 = EquivalentCircuit("R{R=25}(C{C=1e-5}R{R=120})").simulate(
        s1.frequencies, name="Cell 2"
    )
    col = ImpedanceSpectrumCollection([s1, s2], name="EIS Batch")
    col.colormap = "viridis"
    fig_n, ax_n = col.plot_nyquist(
        real_limit=(0, 800),
        imag_limit=(-20, 650),
        scale=100,
        circuit="R{:s}(C{:dl}[R{:ct}W{:w}])",
        circuit_loc="upper left",
    )
    assert len(fig_n.axes) == 2  # main axes + inset circuit axes
    plt.close(fig_n)

    for direction in ("horizontal", "vertical"):
        fig_b, axes_b = col.plot_bode(direction=direction)
        assert len(axes_b) == 2
        plt.close(fig_b)

    fig_manual, ax_manual = plt.subplots()
    s1.plot_nyquist(ax_manual)
    sub_ax = inset_circuit(ax_manual, "R0-p(R1,CPE1)")
    assert sub_ax in fig_manual.axes
    plt.close(fig_manual)


def test_pyimpspec_fit_kk_drt_zhit_and_advanced_plots():
    spec = _randles_spectrum("Fit Cell")

    fit = spec.fit_circuit("R{:s}(C{:dl}[R{:ct}W{:w}])")
    params_df = fit.to_parameters_dataframe()
    vals = dict(zip(zip(params_df["Element"], params_df["Parameter"]), params_df["Value"]))
    assert vals[("R_s", "R")] == pytest.approx(15.0, rel=1e-2)
    assert vals[("R_ct", "R")] == pytest.approx(180.0, rel=1e-2)
    assert vals[("C_dl", "C")] == pytest.approx(2e-5, rel=1e-2)
    assert vals[("W_w", "Y")] == pytest.approx(1.5e-3, rel=1e-2)

    # Drawing from FitResult defaults to show_values=True
    fig_fit_circ, _ = plot_circuit(fit)
    plt.close(fig_fit_circ)

    fig_fit, axes_fit = spec.plot_fit(fit, circuit_inset=True)
    assert len(axes_fit) >= 1
    plt.close(fig_fit)

    kk = spec.kramers_kronig()
    assert kk.pseudo_chisqr < 1e-3

    zhit = spec.zhit()
    assert len(zhit.get_frequencies()) == len(spec.frequencies)

    fig_kk, _ = spec.plot_kramers_kronig()
    plt.close(fig_kk)

    # DRT applies to systems with finite relaxation time constants (e.g. R(RC)(RC)).
    drt_spec = EquivalentCircuit(
        "R{R=15}(C{C=1e-5}R{R=100})(C{C=1e-3}R{R=80})"
    ).simulate(spec.frequencies, name="Two-RC")
    drt = drt_spec.calculate_drt()
    assert len(drt.get_time_constants()) > 0
    fig_drt, _ = drt_spec.plot_drt(drt)
    plt.close(fig_drt)

    col = ImpedanceSpectrumCollection([drt_spec], name="Collection Analysis")
    fits = col.fit_circuit("R(CR)(CR)")
    assert "Two-RC" in fits
    assert len(col.kramers_kronig()) == 1
    assert len(col.calculate_drt()) == 1
    assert len(col.zhit()) == 1
