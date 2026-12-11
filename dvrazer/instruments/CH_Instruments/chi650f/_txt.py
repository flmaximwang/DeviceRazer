"""
CH Instruments CHI650F ``.txt`` 导出文件解析器 (EIS / CV)
=============================================================

与 ``_bin.py`` 输出一致的 :class:`ParsedCHI650FData` 结构, 在解析测量数据表的同时
提取时间戳、仪器型号、Header/Note 与完整实验参数。
"""

from __future__ import annotations

from datetime import datetime
import io
from pathlib import Path
import re
from typing import Any

import numpy as np
import pandas as pd

from ._bin import ParsedCHI650FData, assign_cv_segments


def _read_text_with_fallback(path: Path, encoding: str | None = None) -> str:
    if encoding is not None:
        return path.read_text(encoding=encoding)
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "gbk", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _parse_chi_timestamp(line: str) -> str | None:
    cleaned = re.sub(r"\s+", " ", line.strip())
    if not cleaned:
        return None
    normalized = re.sub(r"^([A-Za-z]+)\.\s+", r"\1 ", cleaned)
    for fmt in ("%b %d, %Y %H:%M:%S", "%B %d, %Y %H:%M:%S"):
        try:
            return datetime.strptime(normalized, fmt).strftime("%Y-%m-%dT%H:%M:%S")
        except ValueError:
            continue
    return cleaned


def _parse_float(value: str | None) -> float | None:
    if value is None or not value.strip():
        return None
    try:
        return float(value.strip())
    except ValueError:
        return None


def _parse_int(value: str | None) -> int | None:
    num = _parse_float(value)
    return int(round(num)) if num is not None else None


def parse_chi_txt(path: str | Path, encoding: str | None = None) -> ParsedCHI650FData:
    """解析单个 CHI650F ``.txt`` 导出文件 (支持 EIS 与 CV)。"""
    file_path = Path(path)
    if not file_path.is_file():
        raise ValueError(f"CHI .txt file does not exist: {file_path}")

    text = _read_text_with_fallback(file_path, encoding=encoding)
    lines = text.splitlines()
    if len(lines) < 3:
        raise ValueError(f"File {file_path} is too short to be a valid CHI .txt export.")

    timestamp = _parse_chi_timestamp(lines[0])
    long_tech = lines[1].strip() if len(lines) > 1 else ""

    data_header_idx: int | None = None
    detected_tech: str | None = None
    for idx, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("Freq/Hz"):
            data_header_idx = idx
            detected_tech = "EIS"
            break
        if stripped.startswith("Potential/V"):
            data_header_idx = idx
            detected_tech = "CV"
            break

    if data_header_idx is None or detected_tech is None:
        raise ValueError(
            f"Could not find CHI data header ('Freq/Hz' or 'Potential/V') in {file_path}."
        )

    raw_params: dict[str, str] = {}
    instrument_model: str | None = None
    header_text = ""
    note_text = ""
    file_line: str | None = None
    imp_sf = False

    for line in lines[2:data_header_idx]:
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("Instrument Model:"):
            instrument_model = stripped.split(":", 1)[1].strip() or None
        elif stripped.startswith("Header:"):
            header_text = stripped.split(":", 1)[1].strip()
        elif stripped.startswith("Note:"):
            note_text = stripped.split(":", 1)[1].strip()
        elif stripped.startswith("File:"):
            file_line = stripped.split(":", 1)[1].strip() or None
        elif stripped == "Imp SF":
            imp_sf = True
        elif "=" in stripped:
            k, v = stripped.split("=", 1)
            raw_params[k.strip()] = v.strip()

    data_block = "\n".join(ln for ln in lines[data_header_idx:] if ln.strip())
    df_raw = pd.read_csv(io.StringIO(data_block))
    df_raw.columns = [str(col).strip() for col in df_raw.columns]
    df_raw = df_raw.dropna(how="all").reset_index(drop=True)

    if detected_tech == "EIS":
        required_cols = ["Freq/Hz", "Z'/ohm", 'Z"/ohm']
        missing = [c for c in required_cols if c not in df_raw.columns]
        if missing:
            raise ValueError(
                f"Missing expected EIS columns {missing} in {file_path}; found {list(df_raw.columns)}."
            )
        df = df_raw[required_cols].rename(
            columns={
                "Freq/Hz": "Frequency (Hz)",
                "Z'/ohm": "Z' (ohm)",
                'Z"/ohm': 'Z" (ohm)',
            }
        ).astype(float)

        cycles: dict[str, int] = {}
        for k, v in raw_params.items():
            if k.startswith("Cycles (") and k.endswith(")"):
                band = k[len("Cycles (") : -1]
                parsed = _parse_int(v)
                if parsed is not None:
                    cycles[band] = parsed

        freqs = df["Frequency (Hz)"].to_numpy(dtype=float)
        params: dict[str, Any] = {
            "init_e_v": _parse_float(raw_params.get("Init E (V)")),
            "high_frequency_hz": _parse_float(raw_params.get("High Frequency (Hz)")),
            "low_frequency_hz": _parse_float(raw_params.get("Low Frequency (Hz)")),
            "low_freq_actual_hz": float(freqs.min()) if len(freqs) > 0 else None,
            "amplitude_v": _parse_float(raw_params.get("Amplitude (V)")),
            "quiet_time_sec": _parse_float(raw_params.get("Quiet Time (sec)")),
            "cycles": cycles,
            "imp_sf": imp_sf,
            "data_points": len(df),
            "measured_freq_range_hz": (
                [float(freqs.max()), float(freqs.min())] if len(freqs) > 0 else []
            ),
            "raw_parameters": raw_params,
        }
        metadata: dict[str, Any] = {
            "technique": "EIS",
            "short_tech": "IMP",
            "long_tech": long_tech or "A.C. Impedance",
            "timestamp": timestamp,
            "instrument_model": instrument_model,
            "header": header_text,
            "note": note_text,
            "source_ref": file_line,
            "source_format": "txt",
            "source_path": str(file_path),
            "parameters": params,
        }
        return ParsedCHI650FData(
            technique="EIS",
            short_tech="IMP",
            long_tech=metadata["long_tech"],
            data=df,
            metadata=metadata,
        )

    # detected_tech == "CV"
    required_cols = ["Potential/V", "Current/A"]
    missing = [c for c in required_cols if c not in df_raw.columns]
    if missing:
        raise ValueError(
            f"Missing expected CV columns {missing} in {file_path}; found {list(df_raw.columns)}."
        )
    potentials = df_raw["Potential/V"].to_numpy(dtype=float)
    currents = df_raw["Current/A"].to_numpy(dtype=float)
    segments = assign_cv_segments(potentials)
    df = pd.DataFrame(
        {
            "Potential (V)": potentials,
            "Current (A)": currents,
            "Segment": segments,
            "Time": np.arange(len(potentials), dtype=int),
        }
    )

    params = {
        "init_e_v": _parse_float(raw_params.get("Init E (V)")),
        "high_e_v": _parse_float(raw_params.get("High E (V)")),
        "low_e_v": _parse_float(raw_params.get("Low E (V)")),
        "init_pn": raw_params.get("Init P/N"),
        "scan_rate_v_s": _parse_float(raw_params.get("Scan Rate (V/s)")),
        "segments_configured": _parse_int(raw_params.get("Segment")),
        "segments_recorded": int(segments.max()) if len(segments) > 0 else 0,
        "sample_interval_v": _parse_float(raw_params.get("Sample Interval (V)")),
        "quiet_time_sec": _parse_float(raw_params.get("Quiet Time (sec)")),
        "sensitivity_a_v": _parse_float(raw_params.get("Sensitivity (A/V)")),
        "data_points": len(df),
        "raw_parameters": raw_params,
    }
    metadata = {
        "technique": "CV",
        "short_tech": "CV",
        "long_tech": long_tech or "Cyclic Voltammetry",
        "timestamp": timestamp,
        "instrument_model": instrument_model,
        "header": header_text,
        "note": note_text,
        "source_ref": file_line,
        "source_format": "txt",
        "source_path": str(file_path),
        "parameters": params,
    }
    return ParsedCHI650FData(
        technique="CV",
        short_tech="CV",
        long_tech=metadata["long_tech"],
        data=df,
        metadata=metadata,
    )
