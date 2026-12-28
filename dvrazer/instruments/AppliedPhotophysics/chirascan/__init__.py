"""
``instruments.AppliedPhotophysics.chirascan`` --- Applied Photophysics Chirascan CD parser
==========================================================================================

Directly parses native Applied Photophysics Chirascan ``ProBinaryX`` ``.dsx``
binary datastore files:

- :class:`ChirascanScan` : multi-channel :class:`Signal1DCollection` containing
  ``CircularDichroism`` (:class:`CDSpectrum` with ``SE`` attached as
  ``value_std``), ``HV``, ``Absorbance`` (:class:`AbsorbSpec`), ``Voltage``,
  ``Count``, ``SE``, and ``Temperature``.
- :class:`ChirascanScanPlotArgs` : default vertical ``mode=2`` (CD + HV)
  plotting parameters.
- :func:`read_dsx` / :func:`read_file` : load a single ``.dsx`` file.
- :func:`load_cd_collection` : load a folder or list of ``.dsx`` files into a
  :class:`CDSpectrumCollection` for averaging, buffer subtraction, or overlays.
- :func:`parse_dsx` / :func:`parse_dsx_bytes` : low-level binary container
  parser returning :class:`ParsedDSX` (supports arbitrary N-D axes).
"""

from ._dsx import (
    DSX_MAGIC_PREFIX,
    DSXAxis,
    DSXChannel,
    DSXLogEntry,
    ParsedDSX,
    parse_dsx,
    parse_dsx_bytes,
)
from .scan import (
    ChirascanScan,
    ChirascanScanPlotArgs,
    load_cd_collection,
    read_dsx,
    read_file,
)

__all__ = [
    "DSX_MAGIC_PREFIX",
    "DSXAxis",
    "DSXChannel",
    "DSXLogEntry",
    "ParsedDSX",
    "parse_dsx",
    "parse_dsx_bytes",
    "ChirascanScan",
    "ChirascanScanPlotArgs",
    "load_cd_collection",
    "read_dsx",
    "read_file",
]
