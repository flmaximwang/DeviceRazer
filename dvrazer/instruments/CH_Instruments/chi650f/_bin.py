"""
CH Instruments CHI650F ``.bin`` 二进制文件底层解码器 (EIS / CV)
=================================================================

依据对 CHI650F (固件/软件标记 ``y1119``) ``.bin`` 文件的逆向结构实现:

- Little-Endian 二进制布局;
- 变长头: ``magic (0x001df280)`` + ``short_tech`` + ``long_tech`` + 可选 ``src_ref`` (GBK);
- 引入对齐基准 ``base = p - 98`` 访问元数据整数块 (``586..662 + base``) 与
  float32 实验参数槽位 (``1082..1202 + base``);
- 数据载荷起始于 ``1682 + base``:
  - ``IMP`` (EIS): ``(n_points, 4)`` float32 ``[Freq, Freq, Z', Z"]``;
  - ``CV``: ``(n_points,)`` float32 ``Current (A)``, 电位由 ``Init E / High E / Low E / Init P/N / Sample Interval`` 按等步长三角波递推重构。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import struct
from typing import Any
import warnings

import numpy as np
import pandas as pd


CHI_BIN_MAGIC = 0x001DF280
MIN_HEADER_BYTES = 1682

# (tech_id, record_bytes)
_TECH_SPECS: dict[str, tuple[int, int]] = {
    "IMP": (14, 16),
    "CV": (0, 4),
}


@dataclass(frozen=True, slots=True)
class ParsedCHI650FData:
    """内部解析结果容器: 统一 `.bin` 与 `.txt` 解码输出。"""

    technique: str
    short_tech: str
    long_tech: str
    data: pd.DataFrame
    metadata: dict[str, Any]


def clean_float(value: float, sig: int = 6) -> float:
    """按指定有效数字消除 IEEE-754 float32 尾数噪音。"""
    return float(f"{value:.{sig}g}")


def assign_cv_segments(potentials: np.ndarray) -> np.ndarray:
    """按扫描折返点为 CV 电位序列分配 1-based 扫描段号 (Segment)。"""
    n = len(potentials)
    segments = np.ones(n, dtype=int)
    if n <= 2:
        return segments
    diffs = np.diff(potentials)
    turns = (diffs[:-1] * diffs[1:]) < 0
    seg = 1
    for i in range(1, n - 1):
        if turns[i - 1]:
            seg += 1
        segments[i] = seg
    segments[n - 1] = segments[n - 2]
    return segments


def reconstruct_cv_potentials(
    n_points: int,
    init_e: float,
    high_e: float,
    low_e: float,
    init_pn: str,
    sample_interval: float,
) -> np.ndarray:
    """依据 CHI 参数按等步长三角波递推重构 CV 电位序列 (V)。"""
    if n_points < 0:
        raise ValueError(f"n_points must be non-negative, got {n_points}")
    step = round(float(sample_interval), 6)
    if step <= 0:
        raise ValueError(
            f"Sample Interval (V) must be positive for CV reconstruction, got {sample_interval}"
        )
    if init_pn not in ("P", "N"):
        raise ValueError(f"init_pn must be 'P' or 'N', got {init_pn!r}")

    e = round(float(init_e), 6)
    high_bound = clean_float(float(high_e), 6)
    low_bound = clean_float(float(low_e), 6)
    direction = 1 if init_pn == "P" else -1

    potentials = np.empty(n_points, dtype=float)
    for idx in range(n_points):
        potentials[idx] = e
        nxt = round(e + direction * step, 6)
        if direction > 0 and nxt > high_bound + 1e-9:
            direction = -1
            nxt = round(e - step, 6)
        elif direction < 0 and nxt < low_bound - 1e-9:
            direction = 1
            nxt = round(e + step, 6)
        e = nxt
    return potentials


def _is_valid_datetime(yr: int, mo: int, dy: int, hr: int, mn: int, sc: int) -> bool:
    if not (1990 <= yr <= 2100):
        return False
    try:
        datetime(yr, mo, dy, hr, mn, sc)
        return True
    except ValueError:
        return False


def _layout_matches(
    buf: bytes, base: int, expected_tech_id: int, record_bytes: int
) -> bool:
    data_start = 1682 + base
    if base < 0 or data_start > len(buf):
        return False
    tech_id, = struct.unpack_from("<i", buf, 586 + base)
    if tech_id != expected_tech_id:
        return False
    n1, = struct.unpack_from("<i", buf, 606 + base)
    n2, = struct.unpack_from("<i", buf, 614 + base)
    if n1 != n2 or n1 < 0:
        return False
    if len(buf) - data_start != n1 * record_bytes:
        return False
    yr, mo, dy, hr, mn, sc = struct.unpack_from("<6i", buf, 618 + base)
    if not _is_valid_datetime(yr, mo, dy, hr, mn, sc):
        return False
    model_num, = struct.unpack_from("<i", buf, 650 + base)
    if not (100 <= model_num <= 9999):
        return False
    return True


def _resync_base(
    buf: bytes, nominal_base: int, expected_tech_id: int, record_bytes: int, path: Path
) -> int:
    """若存在非空 Header/Note 等变长字段导致偏移整体平移, 按结构不变量扫描重对齐。"""
    max_delta = len(buf) - (1682 + nominal_base)
    candidates: list[int] = []
    for delta in range(1, min(max_delta + 1, 8192)):
        candidate = nominal_base + delta
        if _layout_matches(buf, candidate, expected_tech_id, record_bytes):
            candidates.append(candidate)
    if len(candidates) == 1:
        warnings.warn(
            f"CHI .bin header in {path.name} is shifted by +{candidates[0] - nominal_base} bytes "
            "(likely non-empty Header/Note or extra metadata); resynchronized via payload self-check.",
            UserWarning,
            stacklevel=3,
        )
        return candidates[0]
    raise ValueError(
        f"Invalid or corrupted CHI .bin layout in {path}: "
        f"point count / timestamp / payload length self-check failed at base={nominal_base}."
    )


def _decode_ascii_len_prefixed(buf: bytes, offset: int) -> tuple[str, int]:
    if offset + 4 > len(buf):
        raise ValueError("Unexpected EOF while reading string length in CHI .bin header.")
    length, = struct.unpack_from("<i", buf, offset)
    offset += 4
    if length < 0 or offset + length > len(buf):
        raise ValueError(f"Invalid string length {length} in CHI .bin header.")
    text = buf[offset : offset + length].decode("ascii", "replace")
    return text, offset + length


def _format_model_name(model_num: int) -> str:
    if model_num == 650:
        return "CHI650F"
    if model_num == 660:
        return "CHI660E"
    return f"CHI{model_num}"


def parse_chi_bin(path: str | Path) -> ParsedCHI650FData:
    """解析单个 CHI650F ``.bin`` 文件 (支持 ``IMP``/EIS 与 ``CV``)。"""
    file_path = Path(path)
    if not file_path.is_file():
        raise ValueError(f"CHI .bin file does not exist: {file_path}")

    buf = file_path.read_bytes()
    if len(buf) < MIN_HEADER_BYTES:
        raise ValueError(
            f"File {file_path} is too small ({len(buf)} bytes) to be a valid CHI .bin file."
        )

    magic, = struct.unpack_from("<I", buf, 0)
    if magic != CHI_BIN_MAGIC:
        raise ValueError(
            f"Unsupported CHI .bin magic 0x{magic:08x} in {file_path} "
            f"(expected 0x{CHI_BIN_MAGIC:08x})."
        )

    pos = 4
    short_tech, pos = _decode_ascii_len_prefixed(buf, pos)
    long_tech, pos = _decode_ascii_len_prefixed(buf, pos)

    if short_tech not in _TECH_SPECS:
        raise ValueError(
            f"Unsupported CHI technique {short_tech!r} ({long_tech!r}) in {file_path}. "
            f"Supported techniques: {sorted(_TECH_SPECS)}."
        )
    expected_tech_id, record_bytes = _TECH_SPECS[short_tech]

    software_version: str | None = None
    if pos + 32 <= len(buf):
        ver_len, = struct.unpack_from("<i", buf, pos + 28)
        if 0 < ver_len <= 32 and pos + 32 + ver_len <= pos + 65:
            raw_ver = buf[pos + 32 : pos + 32 + ver_len]
            if all(32 <= byte < 127 for byte in raw_ver):
                software_version = raw_ver.decode("ascii")

    p = pos + 65
    if p + 4 > len(buf):
        raise ValueError(f"Unexpected EOF at source-reference flag in {file_path}.")
    has_src, = struct.unpack_from("<i", buf, p)
    p += 4
    src_ref: str | None = None
    if has_src:
        if p + 4 > len(buf):
            raise ValueError(f"Unexpected EOF at source-reference length in {file_path}.")
        str_len, = struct.unpack_from("<i", buf, p)
        p += 4
        if str_len < 0 or p + str_len > len(buf):
            raise ValueError(f"Invalid source-reference string length {str_len} in {file_path}.")
        src_ref = buf[p : p + str_len].decode("gbk", "replace").rstrip("\x00") or None
        p += str_len

    base = p - 98
    if not _layout_matches(buf, base, expected_tech_id, record_bytes):
        base = _resync_base(buf, base, expected_tech_id, record_bytes, file_path)

    tech_id, channel_index = struct.unpack_from("<2i", buf, 586 + base)
    n_points, = struct.unpack_from("<i", buf, 606 + base)
    yr, mo, dy, hr, mn, sc = struct.unpack_from("<6i", buf, 618 + base)
    timestamp = f"{yr:04d}-{mo:02d}-{dy:02d}T{hr:02d}:{mn:02d}:{sc:02d}"
    model_num, = struct.unpack_from("<i", buf, 650 + base)
    segments_int, = struct.unpack_from("<i", buf, 662 + base)
    instrument_model = _format_model_name(model_num)

    init_e, = struct.unpack_from("<f", buf, 1082 + base)
    high_e, = struct.unpack_from("<f", buf, 1090 + base)
    low_e, = struct.unpack_from("<f", buf, 1094 + base)
    scan_rate, = struct.unpack_from("<f", buf, 1098 + base)
    init_pn_val, = struct.unpack_from("<f", buf, 1106 + base)
    segment_cfg, = struct.unpack_from("<f", buf, 1110 + base)
    sample_interval, = struct.unpack_from("<f", buf, 1118 + base)
    sensitivity, = struct.unpack_from("<f", buf, 1122 + base)
    quiet_time, = struct.unpack_from("<f", buf, 1126 + base)
    amplitude, = struct.unpack_from("<f", buf, 1146 + base)
    low_f_actual, = struct.unpack_from("<f", buf, 1150 + base)
    low_f_cfg, = struct.unpack_from("<f", buf, 1166 + base)
    high_f_cfg, = struct.unpack_from("<f", buf, 1170 + base)
    cycles_raw = struct.unpack_from("<6f", buf, 1178 + base)

    raw_payload = buf[1682 + base :]

    if short_tech == "IMP":
        arr = np.frombuffer(raw_payload, dtype="<f4").reshape(-1, 4).astype(float)
        df = pd.DataFrame(
            {
                "Frequency (Hz)": arr[:, 0],
                "Z' (ohm)": arr[:, 2],
                'Z" (ohm)': arr[:, 3],
            }
        )
        low_f_clean = clean_float(low_f_cfg)
        cycles: dict[str, int] = {".1-1Hz": int(round(cycles_raw[0]))}
        if low_f_clean < 0.1:
            cycles[".01-.1Hz"] = int(round(cycles_raw[1]))
        if low_f_clean <= 0.01:
            cycles[".001-.01Hz"] = int(round(cycles_raw[2]))
        if low_f_clean <= 0.001:
            cycles[".0001-.001Hz"] = int(round(cycles_raw[3]))

        freqs = arr[:, 0]
        params: dict[str, Any] = {
            "init_e_v": clean_float(init_e),
            "high_frequency_hz": clean_float(high_f_cfg),
            "low_frequency_hz": low_f_clean,
            "low_freq_actual_hz": clean_float(low_f_actual),
            "amplitude_v": clean_float(amplitude),
            "quiet_time_sec": clean_float(quiet_time),
            "cycles": cycles,
            "data_points": n_points,
            "measured_freq_range_hz": (
                [clean_float(float(freqs.max())), clean_float(float(freqs.min()))]
                if len(freqs) > 0
                else []
            ),
        }
        metadata: dict[str, Any] = {
            "technique": "EIS",
            "short_tech": short_tech,
            "long_tech": long_tech,
            "tech_id": tech_id,
            "channel_index": channel_index,
            "timestamp": timestamp,
            "instrument_model": instrument_model,
            "model_number": model_num,
            "software_version": software_version,
            "header": "",
            "note": "",
            "source_ref": src_ref,
            "source_format": "bin",
            "source_path": str(file_path),
            "parameters": params,
        }
        return ParsedCHI650FData(
            technique="EIS",
            short_tech=short_tech,
            long_tech=long_tech,
            data=df,
            metadata=metadata,
        )

    # short_tech == "CV"
    currents = np.frombuffer(raw_payload, dtype="<f4").astype(float)
    init_pn = "P" if init_pn_val > 0 else "N"
    potentials = reconstruct_cv_potentials(
        n_points=n_points,
        init_e=init_e,
        high_e=high_e,
        low_e=low_e,
        init_pn=init_pn,
        sample_interval=sample_interval,
    )
    segments = assign_cv_segments(potentials)
    df = pd.DataFrame(
        {
            "Potential (V)": potentials,
            "Current (A)": currents,
            "Segment": segments,
            "Time": np.arange(n_points, dtype=int),
        }
    )
    segments_configured = int(round(segment_cfg)) if segment_cfg > 0 else segments_int
    params = {
        "init_e_v": clean_float(init_e),
        "high_e_v": clean_float(high_e),
        "low_e_v": clean_float(low_e),
        "init_pn": init_pn,
        "scan_rate_v_s": clean_float(scan_rate),
        "segments_configured": segments_configured,
        "segments_recorded": int(segments.max()) if len(segments) > 0 else 0,
        "sample_interval_v": clean_float(sample_interval),
        "quiet_time_sec": clean_float(quiet_time),
        "sensitivity_a_v": clean_float(sensitivity),
        "data_points": n_points,
    }
    metadata = {
        "technique": "CV",
        "short_tech": short_tech,
        "long_tech": long_tech,
        "tech_id": tech_id,
        "channel_index": channel_index,
        "timestamp": timestamp,
        "instrument_model": instrument_model,
        "model_number": model_num,
        "software_version": software_version,
        "header": "",
        "note": "",
        "source_ref": src_ref,
        "source_format": "bin",
        "source_path": str(file_path),
        "parameters": params,
    }
    return ParsedCHI650FData(
        technique="CV",
        short_tech=short_tech,
        long_tech=long_tech,
        data=df,
        metadata=metadata,
    )
