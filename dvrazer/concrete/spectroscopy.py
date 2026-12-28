"""
``dvrazer.concrete.spectroscopy`` --- 光谱数据
=================================================================

光谱相关的具体信号类型:

- :class:`Spectrum` : 通用光谱 (ContinuousSignal1D 的别名)
- :class:`SpectrumCollection` : 光谱集合
- :class:`AbsorbSpec` : 吸收光谱
- :class:`AbsorbSpecCollection` : 吸收光谱集合
- :class:`CDSpectrum` : 圆二色谱 (Circular Dichroism), 支持摩尔椭圆率 / MRE / Δε 换算并自动传播 ``value_std``
- :class:`CDSpectrumCollection` : 圆二色谱集合

除 :class:`CDSpectrum` 提供的圆二色谱单位换算外, 这些类主要提供语义化的类型名称,
使得代码更具可读性。
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass

from ..abstract import (
    ContinuousSignal1D,
    ContinuousSignal1DCollection,
    ContDescAnno,
)

#: Conversion factor between molar ellipticity (deg·cm²·dmol⁻¹) and Δε (M⁻¹·cm⁻¹):
#: ``[θ] = (ln(10) / 4) * (180 / π) * 100 * Δε ≈ 3298.2 * Δε``.
_ELLIPTICITY_PER_DELTA_EPSILON: float = 3298.2


@dataclass
class Spectrum(ContinuousSignal1D):

    pass


@dataclass
class SpectrumCollection(ContinuousSignal1DCollection):

    pass


@dataclass
class AbsorbSpec(ContinuousSignal1D):

    pass


@dataclass
class AbsorbSpecCollection(ContinuousSignal1DCollection):

    pass


@dataclass
class CDSpectrum(Spectrum):
    """Circular Dichroism (CD) spectrum as a :class:`Spectrum`.

    Raw instrument scans typically store ellipticity ``θ`` in ``mdeg`` and may
    carry per-point measurement uncertainty (e.g. standard error ``SE``) in
    :attr:`value_std`.  The conversion helpers below scale both values and
    ``value_std`` via :class:`ContinuousSignal1D` arithmetic so error bands and
    Gaussian error propagation stay intact.
    """

    def _require_mdeg(self) -> None:
        unit = (self.value_annotation.unit or "").strip().lower()
        if unit != "mdeg":
            raise ValueError(
                f"CD unit conversion requires raw ellipticity in 'mdeg', "
                f"got unit {self.value_annotation.unit!r}."
            )

    def _scaled_copy(
        self,
        scale: float,
        *,
        value_name: str,
        value_unit: str,
    ) -> "CDSpectrum":
        converted = self * scale
        converted.description_annotations[1] = ContDescAnno(
            name=value_name,
            unit=value_unit,
            limit=(
                (float(converted.data.iloc[:, 1].min()), float(converted.data.iloc[:, 1].max()))
                if len(converted.data) > 0
                else (0.0, 1.0)
            ),
            margin=(0, 1),
        )
        converted.value_annotation.set_nice_ticks()
        converted.update_data_headers()
        if hasattr(self, "metadata"):
            converted.metadata = deepcopy(getattr(self, "metadata"))
        return converted

    def to_molar_ellipticity(
        self,
        concentration_m: float,
        pathlength_mm: float = 10.0,
    ) -> "CDSpectrum":
        """Convert raw ellipticity (``mdeg``) to molar ellipticity ``[θ]`` (``deg·cm²·dmol⁻¹``).

        Formula: ``[θ] = θ_mdeg / (10 * c_M * l_cm) = θ_mdeg / (c_M * l_mm)``.
        """
        self._require_mdeg()
        if concentration_m <= 0:
            raise ValueError(f"concentration_m must be positive, got {concentration_m!r}")
        if pathlength_mm <= 0:
            raise ValueError(f"pathlength_mm must be positive, got {pathlength_mm!r}")
        return self._scaled_copy(
            1.0 / (concentration_m * pathlength_mm),
            value_name="Molar Ellipticity",
            value_unit="deg·cm²·dmol⁻¹",
        )

    def to_mre(
        self,
        *,
        concentration_m: float | None = None,
        n_residues: int | None = None,
        concentration_mg_ml: float | None = None,
        mrw: float = 110.0,
        pathlength_mm: float = 10.0,
    ) -> "CDSpectrum":
        """Convert raw ellipticity (``mdeg``) to Mean Residue Ellipticity ``[θ]_MRW`` (``deg·cm²·dmol⁻¹``).

        Provide either ``(concentration_m, n_residues)`` or
        ``(concentration_mg_ml, mrw=110.0)`` together with ``pathlength_mm``.
        """
        self._require_mdeg()
        if pathlength_mm <= 0:
            raise ValueError(f"pathlength_mm must be positive, got {pathlength_mm!r}")

        has_molar = concentration_m is not None
        has_mass = concentration_mg_ml is not None
        if has_molar == has_mass:
            raise ValueError(
                "Specify either (concentration_m and n_residues) or "
                "(concentration_mg_ml and mrw), not both or neither."
            )

        if has_molar:
            assert concentration_m is not None
            if concentration_m <= 0:
                raise ValueError(
                    f"concentration_m must be positive, got {concentration_m!r}"
                )
            if n_residues is None or n_residues <= 0:
                raise ValueError(
                    f"n_residues must be a positive integer when using concentration_m, got {n_residues!r}"
                )
            scale = 1.0 / (concentration_m * pathlength_mm * n_residues)
        else:
            assert concentration_mg_ml is not None
            if concentration_mg_ml <= 0:
                raise ValueError(
                    f"concentration_mg_ml must be positive, got {concentration_mg_ml!r}"
                )
            if mrw <= 0:
                raise ValueError(f"mrw must be positive, got {mrw!r}")
            scale = mrw / (concentration_mg_ml * pathlength_mm)

        return self._scaled_copy(
            scale,
            value_name="Mean Residue Ellipticity",
            value_unit="deg·cm²·dmol⁻¹",
        )

    def to_delta_epsilon(
        self,
        concentration_m: float,
        pathlength_mm: float = 10.0,
        n_residues: int = 1,
    ) -> "CDSpectrum":
        """Convert raw ellipticity (``mdeg``) to molar circular dichroism ``Δε`` (``M⁻¹·cm⁻¹``).

        When ``n_residues > 1``, returns per-residue ``Δε``.
        Formula: ``Δε = [θ] / 3298.2 = θ_mdeg / (3298.2 * c_M * l_mm * n_residues)``.
        """
        self._require_mdeg()
        if concentration_m <= 0:
            raise ValueError(f"concentration_m must be positive, got {concentration_m!r}")
        if pathlength_mm <= 0:
            raise ValueError(f"pathlength_mm must be positive, got {pathlength_mm!r}")
        if n_residues <= 0:
            raise ValueError(f"n_residues must be positive, got {n_residues!r}")
        return self._scaled_copy(
            1.0 / (_ELLIPTICITY_PER_DELTA_EPSILON * concentration_m * pathlength_mm * n_residues),
            value_name="Delta Epsilon",
            value_unit="M⁻¹·cm⁻¹",
        )


@dataclass
class CDSpectrumCollection(SpectrumCollection):
    """Collection of :class:`CDSpectrum` curves (e.g. replicate scans or titration series)."""

    signal_type: type = CDSpectrum
