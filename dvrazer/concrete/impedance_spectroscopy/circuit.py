"""
``dvrazer.concrete.impedance_spectroscopy.circuit`` --- 等效电路解析与仿真
=========================================================================

基于 ``pyimpspec`` 提供等效电路的解析、转换与阻抗谱仿真支持:

- 兼容 Boukamp CDC 语法 (如 ``"R(Q[RW])"``、``"R{R=10}(C{C=1e-6}[R{R=100}W{Y=1e-3}])"``)
- 同时兼容 ``impedance.py`` 风格的串联/并联语法 (如 ``"R0-p(R1,CPE1)"``、``"R_s-p(R_ct-W1,C_dl)"``)
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Sequence

import matplotlib.pyplot as plt
import numpy as np
import pyimpspec
from pyimpspec import Circuit

if TYPE_CHECKING:
    from schemdraw import Drawing

    from .spectrum import ImpedanceSpectrum


_IMPEDANCE_ELEMENT_PREFIXES: tuple[tuple[str, str], ...] = (
    ("Tlmbo", "Tlmbo"),
    ("Tlmbq", "Tlmbq"),
    ("Tlmbs", "Tlmbs"),
    ("Tlmno", "Tlmno"),
    ("Tlmnq", "Tlmnq"),
    ("Tlmns", "Tlmns"),
    ("Zarc", "Zarc"),
    ("Tlm", "Tlm"),
    ("CPE", "Q"),
    ("Wo", "Wo"),
    ("Ws", "Ws"),
    ("Ga", "Ga"),
    ("Ha", "Ha"),
    ("La", "La"),
    ("Ls", "Ls"),
    ("R", "R"),
    ("C", "C"),
    ("L", "L"),
    ("Q", "Q"),
    ("W", "W"),
    ("G", "G"),
    ("H", "H"),
)


def _has_impedance_syntax(code: str) -> bool:
    """Detect whether *code* uses ``impedance.py`` style ``-`` or ``p(...)`` syntax."""
    depth_curly = 0
    for idx, ch in enumerate(code):
        if ch == "{":
            depth_curly += 1
        elif ch == "}":
            depth_curly = max(0, depth_curly - 1)
        elif depth_curly == 0:
            if ch == "-":
                return True
            if (
                ch in ("p", "P")
                and idx + 1 < len(code)
                and code[idx + 1] == "("
                and (idx == 0 or not code[idx - 1].isalnum())
            ):
                return True
    return False


def _split_top_level(expr: str, sep: str) -> list[str]:
    parts: list[str] = []
    depth_paren = 0
    depth_curly = 0
    start = 0
    for idx, ch in enumerate(expr):
        if ch == "{":
            depth_curly += 1
        elif ch == "}":
            depth_curly = max(0, depth_curly - 1)
        elif depth_curly == 0:
            if ch == "(":
                depth_paren += 1
            elif ch == ")":
                depth_paren = max(0, depth_paren - 1)
            elif ch == sep and depth_paren == 0:
                parts.append(expr[start:idx].strip())
                start = idx + 1
    parts.append(expr[start:].strip())
    return [p for p in parts if p]


def _translate_impedance_token(token: str) -> str:
    token = token.strip()
    if not token:
        raise ValueError("Empty circuit element token.")

    param_block = ""
    if "{" in token:
        brace_idx = token.index("{")
        param_block = token[brace_idx:]
        token = token[:brace_idx].strip()

    for prefix, cdc_symbol in _IMPEDANCE_ELEMENT_PREFIXES:
        if token.startswith(prefix):
            rest = token[len(prefix) :].lstrip("_")
            label = ""
            if rest:
                if not rest.isalnum():
                    raise ValueError(
                        f"Invalid element label {rest!r} in circuit token {token!r}; "
                        "only alphanumeric suffixes/labels are supported."
                    )
                if rest[0].isalpha():
                    label = rest
            if param_block:
                if label and ":" not in param_block:
                    return f"{cdc_symbol}{param_block[:-1]}:{label}}}"
                return f"{cdc_symbol}{param_block}"
            if label:
                return f"{cdc_symbol}{{:{label}}}"
            return cdc_symbol

    raise ValueError(
        f"Unrecognized circuit element {token!r} in impedance-style expression."
    )


def _translate_impedance_expr(expr: str, *, in_parallel_branch: bool = False) -> str:
    expr = expr.strip()
    if not expr:
        raise ValueError("Empty circuit sub-expression.")

    series_parts = _split_top_level(expr, "-")
    if len(series_parts) > 1:
        inner = "".join(
            _translate_impedance_expr(part, in_parallel_branch=False)
            for part in series_parts
        )
        return f"[{inner}]" if in_parallel_branch else inner

    if (expr.startswith("p(") or expr.startswith("P(")) and expr.endswith(")"):
        inner_expr = expr[2:-1].strip()
        branches = _split_top_level(inner_expr, ",")
        if len(branches) < 2:
            raise ValueError(
                f"Parallel group {expr!r} must contain at least two branches."
            )
        translated_branches = "".join(
            _translate_impedance_expr(b, in_parallel_branch=True) for b in branches
        )
        return f"({translated_branches})"

    if expr.startswith("(") and expr.endswith(")"):
        return _translate_impedance_expr(
            expr[1:-1], in_parallel_branch=in_parallel_branch
        )

    return _translate_impedance_token(expr)


def normalize_circuit_code(code: str) -> str:
    """Normalize a CDC or ``impedance.py`` circuit string into Boukamp CDC."""
    if not isinstance(code, str) or not code.strip():
        raise ValueError("Circuit code must be a non-empty string.")
    stripped = code.strip()
    if _has_impedance_syntax(stripped):
        return _translate_impedance_expr(stripped)
    return stripped


def parse_circuit(
    circuit: str | Circuit | EquivalentCircuit,
) -> Circuit:
    """Parse a circuit specification into a :class:`pyimpspec.Circuit`.

    Accepts:
    - Boukamp CDC string (e.g. ``"R(Q[RW])"``)
    - ``impedance.py`` style string (e.g. ``"R0-p(R1,CPE1)"``)
    - :class:`pyimpspec.Circuit`
    - :class:`EquivalentCircuit`
    """
    if isinstance(circuit, EquivalentCircuit):
        return circuit.circuit
    if isinstance(circuit, Circuit):
        return circuit
    if isinstance(circuit, str):
        cdc = normalize_circuit_code(circuit)
        return pyimpspec.parse_cdc(cdc)
    raise TypeError(
        "circuit must be a CDC string, pyimpspec.Circuit, or EquivalentCircuit, "
        f"got {type(circuit).__name__}"
    )


class EquivalentCircuit:
    """等效电路封装, 底层委托给 :class:`pyimpspec.Circuit`。

    既支持 Boukamp CDC 语法 (``"R(Q[RW])"``), 也支持 ``impedance.py``
    风格语法 (``"R0-p(R1-W1,CPE1)"``)。
    """

    def __init__(self, circuit: str | Circuit | EquivalentCircuit):
        self.circuit: Circuit = parse_circuit(circuit)

    @classmethod
    def from_cdc(cls, cdc: str) -> EquivalentCircuit:
        return cls(cdc)

    @property
    def cdc(self) -> str:
        return self.circuit.to_string()

    @property
    def elements(self):
        return self.circuit.get_elements()

    def to_string(self, decimals: int = -1) -> str:
        return self.circuit.to_string(decimals=decimals)

    def to_pyimpspec(self) -> Circuit:
        return self.circuit

    def to_circuitikz(self, **kwargs) -> str:
        return self.circuit.to_circuitikz(**kwargs)

    def simulate(
        self,
        frequencies: Sequence[float] | np.ndarray,
        name: str | None = None,
    ) -> ImpedanceSpectrum:
        """在指定频率序列上仿真该等效电路的阻抗谱, 返回 :class:`ImpedanceSpectrum`。"""
        from .spectrum import ImpedanceSpectrum

        freqs = np.asarray(frequencies, dtype=float)
        dataset = pyimpspec.simulate_spectrum(
            self.circuit,
            freqs,
            label=name or self.cdc,
        )
        return ImpedanceSpectrum.from_pyimpspec(dataset, name=name or self.cdc)

    def to_drawing(self, **kwargs) -> Drawing:
        from .draw import draw_circuit

        return draw_circuit(self.circuit, **kwargs)

    def draw(self, ax: plt.Axes | None = None, **kwargs) -> Drawing:
        from .draw import draw_circuit

        return draw_circuit(self.circuit, ax=ax, **kwargs)

    def plot(self, **kwargs) -> tuple[plt.Figure, plt.Axes]:
        from .draw import plot_circuit

        return plot_circuit(self.circuit, **kwargs)

    def __repr__(self) -> str:
        return f"EquivalentCircuit({self.cdc!r})"
