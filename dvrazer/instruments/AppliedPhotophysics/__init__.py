"""
``instruments.AppliedPhotophysics`` --- Applied Photophysics instrument parsers
===============================================================================

- :mod:`chirascan` : Chirascan circular dichroism spectrometers (``.dsx``)
"""

from . import chirascan
from .chirascan import (
    ChirascanScan,
    ChirascanScanPlotArgs,
    load_cd_collection,
    parse_dsx,
    read_dsx,
)

__all__ = [
    "chirascan",
    "ChirascanScan",
    "ChirascanScanPlotArgs",
    "load_cd_collection",
    "parse_dsx",
    "read_dsx",
]
