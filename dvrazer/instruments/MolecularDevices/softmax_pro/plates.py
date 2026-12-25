"""SoftMax Pro plate models and well/time helpers.

Extracted from the monolithic ``softmax_pro.py`` module; behavior is
unchanged.
"""

import warnings
from io import StringIO
from dataclasses import dataclass
import pandas as pd
from ....abstract.signal import ContDescAnno
from ....abstract.signal_1d import ContinuousSignal1D
from ....abstract.signal_1d_collection import (
    Signal1DCollection,
    ContinuousSignal1DCollection,
)
from ....concrete.multi_well_plates import (
    MultiWellPlate,
    PLATE_COL_NAMES,
    PLATE_ROW_NAMES,
)


def well_num_to_row_num(well_num: int) -> int:
    if well_num == 6:
        return 2
    elif well_num == 12:
        return 3
    elif well_num == 24:
        return 4
    elif well_num == 48:
        return 6
    elif well_num == 96:
        return 8
    elif well_num == 384:
        return 16
    else:
        raise ValueError("Unsupported plate well number")


def well_num_to_col_num(well_num: int) -> int:
    if well_num == 6:
        return 3
    elif well_num == 12:
        return 4
    elif well_num == 24:
        return 6
    elif well_num == 48:
        return 8
    elif well_num == 96:
        return 12
    elif well_num == 384:
        return 24
    else:
        raise ValueError("Unsupported plate well number")


def time_to_seconds(time: str):
    if "." in time:
        day = int(time.split(".")[0])
        time = time.split(".")[1]
    else:
        day = 0
    h, m, s = map(int, time.split(":"))
    return day * 3600 * 24 + h * 3600 + m * 60 + s


class SoftMaxPro_Plate:
    """
    An object to represent a plate in Molecular Devices SoftMax Pro software. The data is usually organized
    in a specific format, which can be parsed to extract the kinetic or endpoint data for each plate. The extracted
    data is stored as a MultiWellPlate object, which contains the data matrix and the corresponding metadata.
    """

    @staticmethod
    def parse_metadata(text: str) -> dict[str, str]:
        """
        For every plate (block), there is a line of text containing the metadata of the plate, which is organized
        in a specific format. This function parses the metadata line and extracts the relevant information,
        such as plate name, read method, read mode, data type, data point number, duration, interval,
        wavelength number, excitation wavelengths, column start and number, plate well number, emission wavelengths,
        cutoff type and wavelength, flashes per read, PMT gain, row start and number. The extracted information
        is returned as a dictionary.
        """
        components = text.split("\t")
        _ = components.pop(0)  # "Plate:"
        plate_name = components.pop(0)
        _ = components.pop(0)  # A strange number 1.3
        _ = components.pop(0)  # "PlateFormat"
        method = components.pop(0)  # Kinetic, Endpoint, or Spectrum
        mode = components.pop(0)  # Absorbance, Fluorescence, or Luminescence)
        if method == "Kinetic":
            if mode == "Fluorescence":
                read_from_bottom = components.pop(0)
                data_type = components.pop(0)
                assert data_type in [
                    "Raw",
                    "Reduced",
                ], f"Unsupported data type {data_type} for kinetic fluorescence method"
                calibrate = components.pop(0)
                data_point_num = int(components.pop(0))
                duration_seconds = int(components.pop(0))
                interval_seconds = int(components.pop(0))
                _ = components.pop(0)  # Unknown
                _ = components.pop(0)  # Unknown
                _ = components.pop(0)  # Unknown
                wavelength_num = int(components.pop(0))  # Wavelength number
                excitation_wavelengths = list(
                    map(int, components.pop(0).split())
                )  # Excitation wavelengths
                col_start = int(components.pop(0))
                col_num = int(components.pop(0))
                plate_well_num = int(components.pop(0))
                emission_wavelengths = list(
                    map(int, components.pop(0).split())
                )  # Emission wavelengths
                cutoff_type = components.pop(0)  # Cutoff type
                cutoff_wavelength = int(components.pop(0))  # Cutoff wavelength
                _ = components.pop(0)  # Unknown
                _ = components.pop(0)  # Unknown
                flashes_per_read = int(components.pop(0))  # Flashes per read
                PMT_gain = components.pop(0)  # PMT gain
                _ = components.pop(0)  # Unknown
                _ = components.pop(0)  # Unknown
                row_start = int(components.pop(0))
                row_num = int(components.pop(0))
                _ = components.pop(0)  # Unknown
                return {
                    "plate_name": plate_name,
                    "method": method,
                    "mode": mode,
                    "read_from_bottom": read_from_bottom,
                    "calibrate": calibrate,
                    "data_type": data_type,
                    "data_point_num": data_point_num,
                    "duration_seconds": duration_seconds,
                    "interval_seconds": interval_seconds,
                    "wavelength_num": wavelength_num,
                    "excitation_wavelengths": excitation_wavelengths,
                    "col_start": col_start,
                    "col_num": col_num,
                    "plate_well_num": plate_well_num,
                    "emission_wavelengths": emission_wavelengths,
                    "cutoff_type": cutoff_type,
                    "cutoff_wavelength": cutoff_wavelength,
                    "flashes_per_read": flashes_per_read,
                    "PMT_gain": PMT_gain,
                    "row_start": row_start,
                    "row_num": row_num,
                }
            elif mode == "Absorbance":
                data_type = components.pop(0)
                assert data_type in [
                    "Raw",
                    "Reduced",
                ], f"Unsupported data type {data_type} for kinetic absorbance method"
                calibrate = components.pop(0)
                data_point_num = int(components.pop(0))
                duration_seconds = int(components.pop(0))
                interval_seconds = int(components.pop(0))
                _ = components.pop(0)  # Unknown
                _ = components.pop(0)  # Unknown
                _ = components.pop(0)  # Unknown
                wavelength_num = int(components.pop(0))  # Wavelength number
                wavelengths = list(map(int, components.pop(0).split()))  # Wavelengths
                col_start = int(components.pop(0))
                col_num = int(components.pop(0))
                plate_well_num = int(components.pop(0))
                row_start = int(components.pop(0))
                row_num = int(components.pop(0))
                _ = components.pop(0)  # Unknown
                return {
                    "plate_name": plate_name,
                    "method": method,
                    "mode": mode,
                    "data_type": data_type,
                    "calibrate": calibrate,
                    "data_point_num": data_point_num,
                    "duration_seconds": duration_seconds,
                    "interval_seconds": interval_seconds,
                    "wavelength_num": wavelength_num,
                    "wavelengths": wavelengths,
                    "col_start": col_start,
                    "col_num": col_num,
                    "plate_well_num": plate_well_num,
                    "row_start": row_start,
                    "row_num": row_num,
                }
            else:
                raise ValueError(f"Unsupported read mode {mode} for kinetic method")
        elif method == "Endpoint":
            if mode == "Absorbance":
                data_type = components.pop(0)
                calibrate = components.pop(0)
                data_point_num = int(components.pop(0))
                _ = components.pop(0)
                _ = components.pop(0)
                _ = components.pop(0)
                _ = components.pop(0)
                _ = components.pop(0)
                wavelength_num = components.pop(0)
                wavelengths = list(map(int, components.pop(0).split()))
                col_start = int(components.pop(0))
                col_num = int(components.pop(0))
                plate_well_num = int(components.pop(0))
                row_start = int(components.pop(0))
                row_num = int(components.pop(0))
                _ = components.pop(0)
                return {
                    "plate_name": plate_name,
                    "method": method,
                    "calibrate": calibrate,
                    "data_point_num": data_point_num,
                    "wavelength_num": wavelength_num,
                    "wavelengths": wavelengths,
                    "col_start": col_start,
                    "col_num": col_num,
                    "plate_well_num": plate_well_num,
                    "row_start": row_start,
                    "row_num": row_num,
                }
        elif method == "Spectrum":
            if mode == "Absorbance":
                data_type = components.pop(0)
                assert data_type in [
                    "Raw",
                    "Reduced",
                ], f"Unsupported data type {data_type} for spectrum absorbance method"
                calibrate = components.pop(0)
                data_point_num = int(components.pop(0))
                _ = components.pop(0)  # Unknown
                _ = components.pop(0)  # Unknown
                wavelength_min = int(components.pop(0))
                wavelength_max = int(components.pop(0))
                wavelength_interval = int(components.pop(0))
                _ = components.pop(0)  # Unknown
                _ = components.pop(0)  # Unknown
                col_start = int(components.pop(0))
                col_num = int(components.pop(0))
                plate_well_num = int(components.pop(0))
                row_start = int(components.pop(0))
                row_num = int(components.pop(0))
                _ = components.pop(0)  # Unknown
                return {
                    "plate_name": plate_name,
                    "method": method,
                    "mode": mode,
                    "data_type": data_type,
                    "calibrate": calibrate,
                    "data_point_num": data_point_num,
                    "wavelength_min": wavelength_min,
                    "wavelength_max": wavelength_max,
                    "wavelength_interval": wavelength_interval,
                    "col_start": col_start,
                    "col_num": col_num,
                    "plate_well_num": plate_well_num,
                    "row_start": row_start,
                    "row_num": row_num,
                }
            elif mode == "Fluorescence":
                read_from_bottom = components.pop(0)
                data_type = components.pop(0)
                assert data_type in ["Raw", "Reduced"]
                calibrate = components.pop(0)
                data_point_num = int(components.pop(0))
                _ = components.pop(0)  # Unknown
                _ = components.pop(0)  # Unknown
                wavelength_min = int(components.pop(0))
                wavelength_max = int(components.pop(0))
                wavelength_interval = int(components.pop(0))
                _ = components.pop(0)  # Unknown
                _ = components.pop(0)  # Unknown
                col_start = int(components.pop(0))
                col_num = int(components.pop(0))
                plate_well_num = int(components.pop(0))
                _ = components.pop(0)  # Unknown
                cutoff_type = components.pop(0)  # Cutoff type
                cutoff_wavelength = int(components.pop(0))  # Cutoff wavelength
                spectrum_type = components.pop(0)  # Scanning type
                excitation_wavelength = int(components.pop(0))  # Excitation wavelength
                flashes_per_read = int(components.pop(0))  # Flashes per read
                _ = components.pop(0)  # Unknown
                _ = components.pop(0)  # Unknown
                _ = components.pop(0)  # Unknown
                row_start = int(components.pop(0))
                row_num = int(components.pop(0))
                _ = components.pop(0)  # Unknown
                return {
                    "plate_name": plate_name,
                    "method": method,
                    "mode": mode,
                    "data_type": data_type,
                    "read_from_bottom": read_from_bottom,
                    "calibrate": calibrate,
                    "data_point_num": data_point_num,
                    "wavelength_min": wavelength_min,
                    "wavelength_max": wavelength_max,
                    "wavelength_interval": wavelength_interval,
                    "col_start": col_start,
                    "col_num": col_num,
                    "plate_well_num": plate_well_num,
                    "cutoff_type": cutoff_type,
                    "cutoff_wavelength": cutoff_wavelength,
                    "spectrum_type": spectrum_type,
                    "excitation_wavelength": excitation_wavelength,
                    "flashes_per_read": flashes_per_read,
                    "row_start": row_start,
                    "row_num": row_num,
                }
            else:
                raise ValueError(f"Unsupported read mode {mode} for spectrum method")
        else:
            raise ValueError(f"Unsupported read method {method}")

    @staticmethod
    def parse_read_area(
        plate_well_num: int,
        col_start: int,
        col_num: int,
        row_start: int,
        row_num: int,
        wavelengths: list[int] = None,
    ) -> list[tuple[str, int]]:
        """
        Calculate the well markers (a list of well markers) for the read area based on the plate well number, column start and number, row start and number.
        The well markers are returned as a list of tuples, where each tuple contains the row name and column name corresponding to a well in the read area.
        The row names and column names are determined by the plate well number and the column and row start and number.
        """
        well_markers = []
        plate_row_names_for_well_num = PLATE_ROW_NAMES[plate_well_num]
        plate_col_names_for_well_num = PLATE_COL_NAMES[plate_well_num]
        if wavelengths is None:
            for i in range(row_start - 1, row_start + row_num - 1):
                for j in range(col_start - 1, col_start + col_num - 1):
                    well_markers.append(
                        (
                            plate_row_names_for_well_num[i],
                            plate_col_names_for_well_num[j],
                        )
                    )
        else:
            for i in range(row_start - 1, row_start + row_num - 1):
                for j in range(col_start - 1, col_start + col_num - 1):
                    for wavelength in wavelengths:
                        well_markers.append(
                            (
                                plate_row_names_for_well_num[i],
                                f"{plate_col_names_for_well_num[j]}_{wavelength}",
                            )
                        )
        return well_markers

    @staticmethod
    def read_text_to_data(text: str) -> pd.DataFrame:
        """
        Read the text corresponding to a read and convert it to a pandas DataFrame. The text is organized in a specific format, which can be parsed to extract the data matrix for this read. The data matrix is returned as a pandas DataFrame directly correspinding to the plate layout, with the row and column names corresponding to the well positions.
        """
        data = pd.read_csv(
            StringIO(text),
            header=None,
            sep="\t",
        )
        marker = data.iloc[0, 0]
        temperature = data.iloc[0, 1]
        plate_data = data.iloc[0:, 2:-2]
        plate_shape = plate_data.shape

        return marker, temperature, plate_data, plate_shape

    @staticmethod
    def parse_read(
        text: str,
        metadata: dict,
    ):
        """
        Each read is organized as text separated by tabs.
        This function parses the text and extracts the data matrix for this read.
        The data matrix is returned as a pandas DataFrame directly correspinding to the plate layout,
        with the row and column names corresponding to the well positions.

        Parameters
        ----------
        text: str
            The text corresponding to this read, which is organized in a specific format.
        wavelengths: list[int], optional
            The list of wavelengths for this read, which is used to determine the column names for the data matrix.
            If the read method is kinetic and the read mode is absorbance,
            the wavelengths are used to determine the column names for the data matrix.

        Return
        ------
        marker: str
            The marker of this read, which is usually the time for kinetic reads
            and the wavelength for spectrum reads.
        temperature: float
            The temperature for this read.
        plate_data: pd.DataFrame
            The data matrix for this read, with the row and column names
            corresponding to the well positions.
        """

        read_method = metadata["method"]
        if read_method == "Kinetic":
            return SoftMaxPro_Plate_Kinetic._parse_read(text, metadata=metadata)
        elif read_method == "Spectrum":
            return SoftMaxPro_Plate_Spectrum._parse_read(text, metadata=metadata)
        elif read_method == "Endpoint":
            return SoftMaxPro_Plate_Endpoint._parse_read(text, metadata=metadata)
        else:
            raise ValueError(f"Unsupported read method {read_method}")

    @staticmethod
    def parse_block(
        textIO: StringIO,
    ) -> "MultiWellPlate | Signal1DCollection | SoftMaxPro_Group":
        """
        Automatically parse the block of text corresponding to a plate and extract the data.
        The parsing method is determined by the read method specified in the metadata.
        For kinetic read method, the data is organized as a series of reads,
        and each read contains a data matrix corresponding to the plate layout.
        The extracted data is returned as a SoftMaxProPlateKinetic object,
        which contains the metadata and the data for this plate.
        For endpoint and spectrum read methods, the parsing method is not implemented yet.
        Blocks starting with ``Group:`` (template reduction groups, e.g. BCA standard
        curve) are parsed by :meth:`SoftMaxPro_Group.parse_block`.
        """
        textIO.seek(0)
        first_line = textIO.readline()
        if first_line.startswith("Group:"):
            # Imported lazily to avoid a circular import (group.py does not
            # import plates.py, but keeping this local is simplest and safe).
            from .group import SoftMaxPro_Group

            return SoftMaxPro_Group.parse_block(textIO)
        textIO.seek(0)
        metadata_text = textIO.readline()
        metadata = SoftMaxPro_Plate.parse_metadata(metadata_text)
        if metadata["method"] == "Endpoint":
            return SoftMaxPro_Plate_Endpoint._parse_block(
                textIO=textIO, metadata=metadata
            )
        elif metadata["method"] == "Kinetic":
            return SoftMaxPro_Plate_Kinetic._parse_block(
                textIO=textIO,
                metadata=metadata,
            )
        elif metadata["method"] == "Spectrum":
            return SoftMaxPro_Plate_Spectrum._parse_block(
                textIO=textIO,
                metadata=metadata,
            )
        else:
            raise ValueError(f"Unsupported read method {metadata['method']}")


@dataclass
class SoftMaxPro_Plate_Kinetic(ContinuousSignal1DCollection):

    metadata: dict = None

    @classmethod
    def _parse_block(
        cls,
        textIO: StringIO,
        metadata: dict,
    ) -> "SoftMaxPro_Plate_Kinetic":
        """
        This function should be called by the parse_block function of the SoftMaxProPlate class when the read method is kinetic.
        Each block corresponds to a plate and contains multiple reads. This function parses the block and extracts
        the metadata and the data for this plate. The metadata is extracted using the parse_metadata function, and the data is extracted using the parse_read function. The extracted data is organized as a MultiWellPlateSeries object, which contains a list of MultiWellPlate objects corresponding to each read, and a pandas DataFrame containing the time and temperature information for each read. The metadata and the data are returned as a SoftMaxProPlateKinetic object.
        """
        header = textIO.readline()
        plate_well_num = metadata["plate_well_num"]
        row_num = len(PLATE_ROW_NAMES[plate_well_num])
        data_point_num = metadata["data_point_num"]
        data_raw = {"Time": [], "Temperature": []}
        read_area = SoftMaxPro_Plate.parse_read_area(
            plate_well_num=metadata["plate_well_num"],
            col_start=metadata["col_start"],
            col_num=metadata["col_num"],
            row_start=metadata["row_start"],
            row_num=metadata["row_num"],
            wavelengths=metadata["wavelengths"],
        )
        for wavelength in metadata["wavelengths"]:
            for well_marker in read_area:
                data_raw[well_marker] = []
        early_terminated = False
        for i in range(data_point_num):
            read_text = ""
            for j in range(row_num):
                # Read text row by row
                line = textIO.readline()
                if not line:
                    early_terminated = True
                    break
                read_text += line
            if early_terminated:
                warnings.warn(
                    f"Plate {metadata['plate_name']} contains less data points than expected, which indicates an interrupted experiment."
                )
                break
            time, temperature, plate_data = SoftMaxPro_Plate.parse_read(
                read_text, metadata=metadata
            )
            seconds = time_to_seconds(time)
            data_raw["Time"].append(seconds)
            data_raw["Temperature"].append(temperature)
            for well_marker in read_area:
                data_raw[well_marker].append(
                    plate_data.loc[well_marker[0], well_marker[1]]
                )
            textIO.readline()  # Read the empty line between reads
        signals: list[ContinuousSignal1D] = []
        for value_name in data_raw:
            if value_name == "Time":
                continue
            elif value_name == "Temperature":
                value_unit = "°C"
            else:
                if metadata["mode"] == "Absorbance":
                    value_unit = "AU"
                elif metadata["mode"] == "Fluorescence":
                    value_unit = "RFU"
                else:
                    raise ValueError(f"Unsupported read mode {metadata['mode']}")
            signal = ContinuousSignal1D.from_data(
                data=pd.DataFrame(
                    {
                        "Time": data_raw["Time"],
                        value_name: data_raw[value_name],
                    }
                ),
                axis_name="Time",
                axis_unit="s",
                value_name=metadata["mode"],
                value_unit=value_unit,
                name=(
                    f"{value_name[0]}{value_name[1]}"
                    if isinstance(value_name, tuple)
                    else value_name
                ),
            )
            signals.append(signal)
        res = cls(
            signals=signals,
            description_annotations=[
                ContDescAnno(
                    name="Time",
                    unit="s",
                ),
                ContDescAnno(
                    name=metadata["mode"],
                    unit=value_unit,
                ),
            ],
            visible_signal_names=[signal.name for signal in signals],
        )
        res.metadata = metadata
        return res

    @classmethod
    def _parse_read(cls, text: str, metadata: dict):
        time, temperature, plate_data, _ = SoftMaxPro_Plate.read_text_to_data(text)
        wavelengths = metadata["wavelengths"]
        plate_well_num = metadata["plate_well_num"]
        cols_per_wavelength = len(PLATE_COL_NAMES[plate_well_num])

        # Drop separator columns between adjacent wavelength blocks.
        if len(wavelengths) > 1:
            separator_indices = [
                k * cols_per_wavelength + (k - 1) for k in range(1, len(wavelengths))
            ]
            separator_col_names = [plate_data.columns[i] for i in separator_indices]
            plate_data = plate_data.drop(columns=separator_col_names)

        plate_shape = plate_data.shape

        expected_col_num = {
            6: (2, 3 * len(wavelengths)),
            12: (3, 4 * len(wavelengths)),
            24: (4, 6 * len(wavelengths)),
            48: (6, 8 * len(wavelengths)),
            96: (8, 12 * len(wavelengths)),
            384: (16, 24 * len(wavelengths)),
        }
        flag = False
        for i in expected_col_num:
            if plate_shape == expected_col_num[i]:
                col_names = PLATE_COL_NAMES[i]
                row_names = PLATE_ROW_NAMES[i]
                flag = True
                break
        if not flag:
            raise ValueError(
                f"Unsupported plate shape {plate_shape} for {len(wavelengths)} wavelengths."
            )
        col_names_with_wavelengths = []
        for wavelength in wavelengths:
            for col_name in col_names:
                col_names_with_wavelengths.append(f"{col_name}_{wavelength}")
        plate_data.columns = col_names_with_wavelengths
        plate_data.index = row_names
        return time, temperature, plate_data

    def set_default_annotations(self):
        super().set_default_annotations()
        limit = None
        for signal in self.signals:
            if signal.name == "Temperature":
                continue
            else:
                if limit is None:
                    limit = [
                        signal.value_annotation.limit[0],
                        signal.value_annotation.limit[1],
                    ]
                else:
                    if signal.value_annotation.limit[0] < limit[0]:
                        limit[0] = signal.value_annotation.limit[0]
                    if signal.value_annotation.limit[1] > limit[1]:
                        limit[1] = signal.value_annotation.limit[1]
        self.value_annotation.limit = limit
        self.align_values(self.signal_names, limit[0], limit[1])
        self.value_annotation.ticklabel_space_major = (limit[1] - limit[0]) / 9


@dataclass
class SoftMaxPro_Plate_Spectrum(ContinuousSignal1DCollection):

    metadata: dict = None

    @classmethod
    def _parse_block(cls, textIO: StringIO, metadata: dict):
        """
        This function should be called by the parse_block function of the SoftMaxProPlate class when the read method is "Spectrum".
        Each block corresponds to a plate and contains multiple reads. This function parses the block and extracts
        the metadata and the data for this plate. The metadata is extracted using the parse_metadata function, and the data is extracted using the parse_read function. The extracted data is organized as a MultiWellPlateSeries object, which contains a list of MultiWellPlate objects corresponding to each read, and a pandas DataFrame containing the time and temperature information for each read. The metadata and the data are returned as a SoftMaxProPlateKinetic object.
        """
        header = textIO.readline()
        plate_well_num = metadata["plate_well_num"]
        row_num = len(PLATE_ROW_NAMES[plate_well_num])
        data_point_num = metadata["data_point_num"]
        data_raw = {"Wavelength": [], "Temperature": []}
        read_area = SoftMaxPro_Plate.parse_read_area(
            plate_well_num=metadata["plate_well_num"],
            col_start=metadata["col_start"],
            col_num=metadata["col_num"],
            row_start=metadata["row_start"],
            row_num=metadata["row_num"],
        )
        for well_marker in read_area:
            data_raw[well_marker] = []
        early_terminated = False
        for i in range(data_point_num):
            read_text = ""
            for j in range(row_num):
                read_text += textIO.readline()
                if len(read_text) == 0:
                    early_terminated = True
                    break
            if early_terminated:
                warnings.warn(
                    f"Plate {metadata['plate_name']} contains less data points than expected, which indicates an interrupted experiment."
                )
                break
            wavelength, temperature, plate_data = SoftMaxPro_Plate.parse_read(
                read_text, metadata=metadata
            )
            data_raw["Wavelength"].append(wavelength)
            data_raw["Temperature"].append(temperature)
            for well_marker in read_area:
                data_raw[well_marker].append(
                    plate_data.loc[well_marker[0], well_marker[1]]
                )
            textIO.readline()  # Read the empty line between reads
        signals: list[ContinuousSignal1D] = []
        for value_name in data_raw:
            if value_name == "Wavelength":
                continue
            elif value_name == "Temperature":
                value_unit = "°C"
            else:
                if metadata["mode"] == "Absorbance":
                    value_unit = "AU"
                elif metadata["mode"] == "Fluorescence":
                    value_unit = "RFU"
                else:
                    raise ValueError(f"Unsupported read mode {metadata['mode']}")
            signal = ContinuousSignal1D.from_data(
                data=pd.DataFrame(
                    {
                        "Wavelength": data_raw["Wavelength"],
                        value_name: data_raw[value_name],
                    },
                ),
                axis_name="Wavelength",
                axis_unit="nm",
                value_name=metadata["mode"],
                value_unit=value_unit,
                name=(
                    f"{value_name[0]}{value_name[1]}"
                    if isinstance(value_name, tuple)
                    else value_name
                ),
            )
            signals.append(signal)
        res = cls(
            signals=signals,
            description_annotations=[
                ContDescAnno(
                    name="Wavelength",
                    unit="nm",
                ),
                ContDescAnno(
                    name=metadata["mode"],
                    unit=value_unit,
                ),
            ],
            visible_signal_names=[signal.name for signal in signals],
        )
        res.metadata = metadata
        return res

    @staticmethod
    def _parse_read(text: str, metadata: dict):
        wavelength, temperature, plate_data, plate_shape = (
            SoftMaxPro_Plate.read_text_to_data(text)
        )
        expected_col_num = {
            6: (2, 3),
            12: (3, 4),
            24: (4, 6),
            48: (6, 8),
            96: (8, 12),
            384: (16, 24),
        }
        flag = False
        for i in expected_col_num:
            if plate_shape == expected_col_num[i]:
                col_names = PLATE_COL_NAMES[i]
                row_names = PLATE_ROW_NAMES[i]
                flag = True
                break
        if not flag:
            raise ValueError(
                f"Unsupported plate shape {plate_shape} for spectrum read."
            )
        plate_data.columns = col_names
        plate_data.index = row_names
        return wavelength, temperature, plate_data


@dataclass
class SoftMaxPro_Plate_Endpoint(MultiWellPlate):

    metadata: dict = None

    @classmethod
    def _parse_block(cls, textIO: StringIO, metadata: dict):
        """
        This function should be called by the parse_block function of the SoftMaxProPlate class when the read method is "Endpoint".
        Each block corresponds to a plate and contains a single read. This function parses the block and extracts
        the metadata and the data for this plate. The metadata is extracted using the parse_metadata function, and the data is extracted using the parse_read function. The extracted data is organized as a MultiWellPlate object, which contains the data matrix corresponding to the plate layout, and a pandas DataFrame containing the time and temperature information for this read. The metadata and the data are returned as a SoftMaxPlateEndpoint object.
        """
        header = textIO.readline()
        marker, temperature, plate_data = SoftMaxPro_Plate.parse_read(
            textIO.read(), metadata=metadata
        )
        res = cls(
            data=plate_data,
        )
        res.metadata = metadata
        return res

    @staticmethod
    def _parse_read(text: str, metadata: dict):
        """
        Parse a single endpoint read: a single data matrix corresponding to the
        plate layout (identical to a spectrum read, except the first column holds
        an empty marker instead of a time/wavelength).
        """
        marker, temperature, plate_data, plate_shape = (
            SoftMaxPro_Plate.read_text_to_data(text)
        )
        expected_col_num = {
            6: (2, 3),
            12: (3, 4),
            24: (4, 6),
            48: (6, 8),
            96: (8, 12),
            384: (16, 24),
        }
        col_names = None
        row_names = None
        flag = False
        for i in expected_col_num:
            if plate_shape == expected_col_num[i]:
                col_names = PLATE_COL_NAMES[i]
                row_names = PLATE_ROW_NAMES[i]
                flag = True
                break
        if not flag:
            raise ValueError(
                f"Unsupported plate shape {plate_shape} for endpoint read."
            )
        plate_data.columns = col_names
        plate_data.index = row_names
        return marker, temperature, plate_data
