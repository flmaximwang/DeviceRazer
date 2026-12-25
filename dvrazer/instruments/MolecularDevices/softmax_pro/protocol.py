"""SoftMax Pro post-processing protocol (standard curve, unknowns)."""

from dataclasses import dataclass, field
import numpy as np
import pandas as pd
import scipy.stats as st
import matplotlib.pyplot as plt
from ....concrete.multi_well_plates import MultiWellPlate


@dataclass
class SoftMaxPro_Protocol:
    """
    对 SoftMax Pro 读板结果进行后处理的协议对象。

    根据用户定义的组 (groups) 从 :class:`MultiWellPlate` 提取各孔吸光度,
    拟合标准曲线, 并反算未知孔浓度。

    组定义 (dict):

    - standards 组 (必须且唯一)::

        {
            "name": "standards",
            "type": "standards",
            "fit": "linear",   # 拟合方式, 当前仅支持 "linear" (线性回归)
            "series": [
                {"value": 0, "unit": "mg/ml", "wells": ["A1", "A2", "A3"]},
                {"value": 0.125, "unit": "mg/ml", "wells": ["B1", "B2", "B3"]},
                ...
            ],
        }

      ``fit`` key 控制标准曲线的拟合方式, value 为 ``"linear"`` 时使用线性回归
      (``scipy.stats.linregress``), 这也是默认值。

    - unknown 组 (可多个)::

        {"name": "sampleA", "type": "unknown", "wells": ["A4", "B4", "C4"]}

    - unknown_dilution 组 (可多个) —— 带稀释梯度的未知样品::

        {
            "name": "Elution",
            "type": "unknown_dilution",
            "series": [                                     # 每个 series = 一个稀释梯度
                {"dilution_factor": 1.0, "wells": ["B4", "B5", "B6"]},
                {"dilution_factor": 2.0, "wells": ["C4", "C5", "C6"]},
                {"dilution_factor": 4.0, "wells": ["D4", "D5", "D6"]},
                ...
            ],
        }

      每个 ``series`` 项是一个稀释梯度, ``dilution_factor`` 为该梯度的稀释倍数
      (原始样品被稀释的倍数, 如 2 倍稀释写 ``2.0``)。语义镜像 SoftMax Pro 导出的
      ``Unk_Dilution`` 组: 逐孔 ``Concentration`` 是**未校正的原始反算浓度**
      (由标准曲线反算), 每个梯度的**首行**额外给出 ``Dilution`` (稀释倍数) 与
      ``AdjResult`` = ``MeanResult × Dilution`` (校正到原始样品浓度); 同梯度其余行的
      这几列为 NaN。

    使用示例::

        protocol = SoftMaxPro_Protocol([standards, sampleA, elution])
        result = protocol.apply(plate)      # 返回 self
        result.plot_standard_curve()        # 绘制标准曲线图 (返回 Figure)
        result["sampleA"]                   # 按组名取该组浓度结果 (DataFrame)
        result.results                      # 全部结果: Well, Group, Value, InRange, Concentration, ...
        result.summary                      # 每组 (稀释组为每梯度) 汇总: Mean/SD/CV%/AdjResult

    Attributes
    ----------
    groups : list[dict]
        组定义列表。
    results : pandas.DataFrame
        未知孔的逐孔浓度结果表 (调用 :meth:`apply` 后可用), 列包括 Well,
        Group, Value (吸光度), InRange (吸光度是否落在标准品量程内),
        Concentration (未校正的反算浓度), Unit, 以及每个梯度首行的统计列
        MeanResult / Std.Dev. / CV%, 稀释组还带 Dilution / AdjResult
        (与 SoftMax Pro Group 区块一致)。
    summary : pandas.DataFrame
        未知组的汇总统计表: ``unknown`` 组每组一行, ``unknown_dilution`` 组
        每个稀释梯度一行, 含 Group, n (孔数), MeanValue / SD_Value (吸光度),
        MeanConcentration / SD_Concentration (浓度), CV%, nInRange (量程内
        孔数), 稀释组另有 Dilution 与 AdjResult = MeanConcentration × Dilution,
        以及 FittedConcentration (稀释线性回归给出的原始样品浓度, 组内各行相同)。
    standards_data : pandas.DataFrame
        标准曲线数据表 (Conc, Value 均值, SD)。
    fit_result : scipy.stats.linregress 结果
        标准曲线拟合结果 (调用 :meth:`apply` 后可用)。
    standard_curve : matplotlib Figure
        标准曲线图 (调用 :meth:`apply` 后可用)。
    dilution_fit : dict[str, scipy.stats.linregress 结果 | None]
        每个 ``unknown_dilution`` 组一个稀释线性回归结果 (组名 → ``linregress``
        结果): 以 ``1/dilution_factor`` 为 x、未校正反算浓度为 y 做线性回归,
        ``slope`` 即原始样品浓度, ``intercept`` 理想接近 0。梯度数不足 2 的组为
        ``None``; 非稀释组不出现在该 dict 中。

    Methods
    -------
    plot_standard_curve(groups="all")
        绘制标准曲线图并返回 Figure (每组未知样品以平均浓度 ± 误差棒绘制;
        可用 ``groups`` 指定只绘制某些组)。
    plot_unknown_dilution_curve(groups="all")
        绘制 ``unknown_dilution`` 组的稀释线性图并返回 Figure: 以
        ``1/dilution`` 为 x、未校正反算浓度 (均值 ± SD) 为 y 散点, 叠加线性
        回归直线, 并标注方程/R² 与 "slope = 原始样品浓度"。
    __getitem__(group_name)
        按组名返回该组的浓度结果子表 (DataFrame)。
    """

    groups: list[dict] = field(default_factory=list)

    _plate = None
    _results = None
    _summary = None
    _standards_data = None
    _standard_curve_fig = None
    _fit_result = None
    _dilution_fits = None
    _standard_group = None
    _unit = None

    _SUPPORTED_FITS = ("linear",)
    _SUPPORTED_TYPES = ("unknown", "unknown_dilution")

    @staticmethod
    def _well_to_marker(well: str) -> tuple[str, int]:
        """将 "A1" 形式的孔位转为 (行字母, 列号) 元组, 供 MultiWellPlate 索引。"""
        row = well[0]
        col = int(well[1:])
        return row, col

    @classmethod
    def _group_levels(cls, group: dict) -> list[dict]:
        """把一个未知组定义展开为若干"梯度" (level)。

        ``unknown`` 组展开为单个梯度 (``dilution`` 为 ``None``);
        ``unknown_dilution`` 组的每个 ``series`` 项展开为一个稀释梯度,
        该项的 ``dilution_factor`` 作为 ``dilution``。

        Returns
        -------
        list[dict]
            ``[{"dilution": float | None, "wells": [...]}, ...]``
        """
        name = group.get("name", "unknown")
        gtype = group.get("type", "unknown")
        if gtype == "unknown":
            if "wells" not in group:
                raise ValueError(
                    f"Group {name!r} of type 'unknown' needs a 'wells' list."
                )
            return [{"dilution": None, "wells": list(group["wells"])}]
        if gtype == "unknown_dilution":
            if "series" not in group:
                raise ValueError(
                    f"Group {name!r} of type 'unknown_dilution' needs a 'series' "
                    f"list of {{'dilution_factor': ..., 'wells': [...]}} items."
                )
            levels = []
            for i, series in enumerate(group["series"]):
                if "dilution_factor" not in series:
                    raise ValueError(
                        f"Group {name!r} series #{i + 1} needs a 'dilution_factor'."
                    )
                if "wells" not in series:
                    raise ValueError(
                        f"Group {name!r} series #{i + 1} needs a 'wells' list."
                    )
                levels.append(
                    {
                        "dilution": float(series["dilution_factor"]),
                        "wells": list(series["wells"]),
                    }
                )
            if not levels:
                raise ValueError(
                    f"Group {name!r} of type 'unknown_dilution' has an empty 'series'."
                )
            return levels
        raise ValueError(
            f"Unsupported group type {gtype!r} for group {name!r}. "
            f"Supported: {list(cls._SUPPORTED_TYPES)} (plus 'standards')."
        )

    def apply(self, plate: MultiWellPlate) -> "SoftMaxPro_Protocol":
        """
        对给定孔板执行协议: 提取标准品吸光度 -> 拟合标准曲线 ->
        反算未知孔浓度, 并生成标准曲线图。

        Parameters
        ----------
        plate : MultiWellPlate
            该协议的孔板数据 (例如 ``SoftMaxPro_Project["Plate1"]`` 返回的板)。

        Returns
        -------
        SoftMaxPro_Protocol
            自身, 便于链式调用。
        """
        self._plate = plate
        standards = [g for g in self.groups if g.get("type") == "standards"]
        unknowns = [g for g in self.groups if g.get("type") != "standards"]
        if len(standards) != 1:
            raise ValueError(
                f"Exactly one standards group (type='standards') is required, "
                f"got {len(standards)}."
            )
        standard_group = standards[0]

        fit = standard_group.get("fit", "linear")
        if fit not in self._SUPPORTED_FITS:
            raise ValueError(
                f"Unsupported fit method {fit!r}. Supported: {list(self._SUPPORTED_FITS)}"
            )

        # --- 提取标准品吸光度 ---
        std_rows = []
        unit = ""
        for series in standard_group["series"]:
            value = series["value"]
            unit = series.get("unit", "")
            wells = series["wells"]
            od_values = [float(plate[self._well_to_marker(w)]) for w in wells]
            std_rows.append(
                {
                    "Conc": value,
                    "Value": float(np.mean(od_values)),
                    "SD": (
                        float(np.std(od_values, ddof=1)) if len(od_values) > 1 else 0.0
                    ),
                    "Wells": ", ".join(wells),
                }
            )
        standards_data = pd.DataFrame(std_rows)
        self._standards_data = standards_data

        # --- 拟合标准曲线 ---
        if fit == "linear":
            fit_result = st.linregress(standards_data["Conc"], standards_data["Value"])
        else:  # pragma: no cover - guarded above
            raise ValueError(f"Unsupported fit method {fit!r}")
        self._fit_result = fit_result

        slope = fit_result.slope
        intercept = fit_result.intercept

        # --- 反算未知孔浓度 ---
        # 量程 = 各标准品浓度点吸光度均值的范围, 对齐 SoftMax 的 MinStd / MaxStd
        # (即 Group Summaries 里的 Min(MeanValue) / Max(MeanValue))。
        std_mean_values = [row["Value"] for row in std_rows]
        min_std = min(std_mean_values)
        max_std = max(std_mean_values)

        result_rows = []
        summary_rows = []
        dilution_levels: dict[str, list[tuple[float, float]]] = {}
        for group in unknowns:
            name = group.get("name", "unknown")
            for level in self._group_levels(group):
                wells = level["wells"]
                dilution = level["dilution"]
                ods = [float(plate[self._well_to_marker(w)]) for w in wells]
                concs = [(od - intercept) / slope for od in ods]
                # SoftMax 的 R 列: 吸光度落在标准品量程外则标记
                in_range = [bool(min_std <= od <= max_std) for od in ods]
                n = len(wells)
                mean_conc = float(np.mean(concs))
                sd_conc = float(np.std(concs, ddof=1)) if n > 1 else 0.0
                # SoftMax Pro 的 Cv 以 |mean| 为分母, 故取绝对值
                cv = float(sd_conc / abs(mean_conc) * 100) if mean_conc != 0 else np.nan
                mean_od = float(np.mean(ods))
                sd_od = float(np.std(ods, ddof=1)) if n > 1 else 0.0
                # AdjResult = MeanResult × Dilution, 即校正回原始样品浓度
                adj_result = mean_conc * dilution if dilution is not None else np.nan
                for i, (well, od, conc, flag) in enumerate(
                    zip(wells, ods, concs, in_range)
                ):
                    result_rows.append(
                        {
                            "Well": well,
                            "Group": name,
                            "Value": od,
                            "InRange": flag,
                            "Concentration": conc,
                            "Unit": unit,
                            "MeanResult": mean_conc if i == 0 else np.nan,
                            "Std.Dev.": sd_conc if i == 0 else np.nan,
                            "CV%": cv if i == 0 else np.nan,
                            "Dilution": (
                                dilution if (i == 0 and dilution is not None) else np.nan
                            ),
                            "AdjResult": adj_result if i == 0 else np.nan,
                        }
                    )
                if dilution is not None:
                    dilution_levels.setdefault(name, []).append((dilution, mean_conc))
                summary_rows.append(
                    {
                        "Group": name,
                        "n": n,
                        "MeanValue": mean_od,
                        "SD_Value": sd_od,
                        "MeanConcentration": mean_conc,
                        "SD_Concentration": sd_conc,
                        "CV%": cv,
                        "Dilution": dilution if dilution is not None else np.nan,
                        "AdjResult": adj_result,
                        "nInRange": int(sum(in_range)),
                    }
                )
        results = pd.DataFrame(result_rows)
        self._results = results

        # --- 稀释线性回归: 未校正反算浓度 vs 1/dilution_factor ---
        # 理想情况下 c_反算 = c_原始 / dilution, 即反算浓度对 1/dilution 为过原点
        # 直线: 斜率 = 原始样品浓度, 截距应接近 0 (偏离提示基质效应/本底)。
        dilution_fits = {}
        for name, pairs in dilution_levels.items():
            if len(pairs) >= 2:
                xs = [1.0 / dilution for dilution, _ in pairs]
                ys = [conc for _, conc in pairs]
                dilution_fits[name] = st.linregress(xs, ys)
            else:  # 只有一个梯度, 无法做回归
                dilution_fits[name] = None
        self._dilution_fits = dilution_fits

        summary = pd.DataFrame(summary_rows)
        if not summary.empty:
            # 稀释线性回归给出的原始样品浓度 (同一稀释组内每个梯度行相同)
            fitted_concentrations = {
                name: (fit.slope if fit is not None else np.nan)
                for name, fit in dilution_fits.items()
            }
            summary["FittedConcentration"] = [
                fitted_concentrations.get(group_name, np.nan)
                for group_name in summary["Group"]
            ]
        self._summary = summary

        # --- 标准曲线图 ---
        self._standard_group = standard_group
        self._unit = unit
        self._standard_curve_fig = self._build_standard_curve_figure(
            standard_group=standard_group,
            unit=unit,
            standards_data=standards_data,
            fit_result=fit_result,
            summary=summary,
        )
        return self

    def _build_standard_curve_figure(
        self,
        standard_group: dict,
        unit: str,
        standards_data: pd.DataFrame,
        fit_result,
        summary: pd.DataFrame,
    ):
        """构建标准曲线图: 标准点散点 + 拟合直线 + 每组未知样品的均值/误差棒。"""
        fig, ax = plt.subplots()
        std = standards_data

        # 标准品散点 + 误差棒
        ax.errorbar(
            std["Conc"],
            std["Value"],
            yerr=std["SD"],
            fmt="o",
            color="black",
            markersize=1,
            capsize=3,
            label=standard_group.get("name", "standards"),
        )
        # 拟合直线
        xs = np.linspace(std["Conc"].min() * 0.9, std["Conc"].max() * 1.1, 100)
        ax.plot(
            xs,
            fit_result.slope * xs + fit_result.intercept,
            color="red",
            linewidth=1.5,
            label="linear fit",
        )
        # 未知组: 每组用平均浓度(x) ± 平均吸光度(y), 画 error bar, 分组分开
        # (unknown_dilution 组的每个稀释梯度各为一个点, 图例标注稀释倍数)
        if summary is not None and not summary.empty:
            for i, row in summary.iterrows():
                label = str(row["Group"])
                dilution = row.get("Dilution")
                if dilution is not None and pd.notna(dilution):
                    label = f"{label} {float(dilution):g}×"
                ax.errorbar(
                    row["MeanConcentration"],
                    row["MeanValue"],
                    xerr=row["SD_Concentration"],
                    yerr=row["SD_Value"],
                    fmt="x",
                    color=f"C{i + 1}",
                    markersize=1,
                    capsize=3,
                    label=label,
                    zorder=3,
                )
        r2 = fit_result.rvalue**2
        ax.set_xlabel(f"Concentration ({unit})" if unit else "Concentration")
        ax.set_ylabel("Absorbance")
        ax.set_title(
            f"Standard curve: y = {fit_result.slope:.4f}x "
            f"{fit_result.intercept:+.4f}  (R² = {r2:.4f})"
        )
        ax.legend()
        return fig

    @property
    def results(self) -> pd.DataFrame:
        """未知孔浓度结果表 (调用 :meth:`apply` 后可用)。

        列为 ``Well``, ``Group``, ``Value`` (吸光度), ``InRange`` (吸光度是否
        落在标准品量程 MinStd..MaxStd 内, 对应 SoftMax 的 R 列标记),
        ``Concentration`` (由标准曲线反算、**未做稀释校正**的浓度), ``Unit``,
        以及每个梯度首行 (该梯度第一个孔) 的统计: ``MeanResult`` (梯度平均浓度),
        ``Std.Dev.`` (浓度标准差), ``CV%`` (变异系数 = Std.Dev./|MeanResult|*100)、
        ``Dilution`` (稀释倍数) 和 ``AdjResult`` (= MeanResult × Dilution,
        即校正回原始样品浓度; 非稀释组为 NaN)。与 SoftMax Pro Group 区块的导出
        格式一致, 同梯度其余行的这几列为 NaN。
        """
        if self._results is None:
            raise RuntimeError("Call apply(plate) before accessing results.")
        return self._results

    @property
    def summary(self) -> pd.DataFrame:
        """未知组汇总统计表 (调用 :meth:`apply` 后可用)。

        ``unknown`` 组每组一行, ``unknown_dilution`` 组每个稀释梯度一行:
        ``Group``, ``n`` (孔数), ``MeanValue`` / ``SD_Value`` (吸光度均值/标准差),
        ``MeanConcentration`` / ``SD_Concentration`` (**未校正**浓度均值/标准差),
        ``CV%``, ``nInRange`` (落在标准品量程内的孔数); 稀释组另有 ``Dilution``
        (稀释倍数)、``AdjResult`` (= MeanConcentration × Dilution, 校正回原始
        样品浓度) 与 ``FittedConcentration`` (稀释线性回归给出的原始样品浓度,
        组内每个梯度行相同); 非稀释组的这几列为 NaN。
        """
        if self._summary is None:
            raise RuntimeError("Call apply(plate) before accessing summary.")
        return self._summary

    @property
    def standards_data(self) -> pd.DataFrame:
        """标准曲线数据表 (调用 :meth:`apply` 后可用)。"""
        if self._standards_data is None:
            raise RuntimeError("Call apply(plate) before accessing standards_data.")
        return self._standards_data

    @property
    def fit_result(self):
        """标准曲线拟合结果 (调用 :meth:`apply` 后可用)。"""
        if self._fit_result is None:
            raise RuntimeError("Call apply(plate) before accessing fit_result.")
        return self._fit_result

    @property
    def standard_curve(self):
        """标准曲线图 (matplotlib Figure, 调用 :meth:`apply` 后可用)。"""
        if self._standard_curve_fig is None:
            raise RuntimeError("Call apply(plate) before accessing standard_curve.")
        return self._standard_curve_fig

    def plot_standard_curve(self, groups="all"):
        """绘制并返回标准曲线图。

        Parameters
        ----------
        groups : str | list[str] | tuple[str], default="all"
            要绘制的未知组。默认 ``"all"`` 绘制全部未知组;
            也可传入一个或多个组名 (如 ``groups=["SampleA", "SampleB"]``),
            此时只绘制指定的未知组 (标准点与拟合直线始终绘制)。

        Returns
        -------
        matplotlib Figure
            标准曲线图。
        """
        if groups == "all":
            summary = self.summary
        else:
            if isinstance(groups, str):
                groups = [groups]
            summary = self.summary[self.summary["Group"].isin(list(groups))]
            missing = [g for g in groups if g not in set(self.summary["Group"])]
            if missing:
                raise KeyError(
                    f"Unknown group(s) {missing} not found in results. "
                    f"Available groups: {sorted(self.summary['Group'].unique())}"
                )
        if self._standard_group is None or self._unit is None:
            raise RuntimeError("Call apply(plate) before plotting.")
        return self._build_standard_curve_figure(
            standard_group=self._standard_group,
            unit=self._unit,
            standards_data=self.standards_data,
            fit_result=self.fit_result,
            summary=summary,
        )

    @property
    def dilution_fit(self) -> dict:
        """每个 ``unknown_dilution`` 组的稀释线性回归结果 (调用 :meth:`apply` 后可用)。

        以 ``1/dilution_factor`` 为 x、未校正反算浓度为 y 做
        ``scipy.stats.linregress`` 回归: ``slope`` 即原始样品浓度,
        ``intercept`` 应接近 0。梯度数不足 2 的组映射为 ``None``;
        非 ``unknown_dilution`` 组不出现在该 dict 中。
        """
        if self._dilution_fits is None:
            raise RuntimeError("Call apply(plate) before accessing dilution_fit.")
        return self._dilution_fits

    def plot_unknown_dilution_curve(self, groups="all"):
        """绘制并返回稀释线性图 (每个 ``unknown_dilution`` 组一条回归直线)。

        以 ``1/dilution_factor`` 为 x、未校正反算浓度 (均值 ± SD) 为 y 画点,
        叠加线性回归直线; 回归斜率即原始样品浓度 (图上标注方程、R² 与斜率)。

        Parameters
        ----------
        groups : str | list[str], default="all"
            要绘制的稀释组名 (``"all"`` 绘制全部 ``unknown_dilution`` 组);
            传入普通 ``unknown`` 组名会抛 ``KeyError``。

        Returns
        -------
        matplotlib Figure
            稀释线性图。
        """
        fits = self._dilution_fits
        if fits is None:
            raise RuntimeError("Call apply(plate) before plotting.")
        available = list(fits)
        if not available:
            raise ValueError(
                "plot_unknown_dilution_curve requires at least one group of type "
                "'unknown_dilution' (use plot_standard_curve for 'unknown' groups)."
            )
        if groups == "all":
            selected = available
        else:
            if isinstance(groups, str):
                groups = [groups]
            missing = [g for g in groups if g not in available]
            if missing:
                raise KeyError(
                    f"Unknown dilution group(s) {missing}. "
                    f"Available groups: {sorted(available)}"
                )
            selected = list(groups)
        no_fit = [g for g in selected if fits[g] is None]
        if no_fit:
            raise ValueError(
                f"Group(s) {no_fit} have fewer than 2 dilution levels — "
                f"a dilution regression needs at least 2."
            )
        return self._build_dilution_curve_figure(selected, fits)

    def _build_dilution_curve_figure(self, groups: list[str], fits: dict):
        """构建稀释线性图: 每组 (1/dilution, 平均反算浓度±SD) 散点 + 回归直线。"""
        fig, ax = plt.subplots()
        annotations = []
        x_points: list[float] = []
        summary = self.summary
        for i, name in enumerate(groups):
            rows = summary[(summary["Group"] == name) & summary["Dilution"].notna()]
            dilutions = np.asarray(rows["Dilution"], dtype=float)
            xs = 1.0 / dilutions
            ys = np.asarray(rows["MeanConcentration"], dtype=float)
            yerr = np.asarray(rows["SD_Concentration"], dtype=float)
            color = f"C{i}"
            ax.errorbar(
                xs,
                ys,
                yerr=yerr,
                fmt="o",
                color=color,
                capsize=3,
                label=f"{name} (mean ± SD)",
            )
            fit = fits[name]
            if fit is None:  # pragma: no cover - 调用方已拦截
                raise ValueError(f"Group {name!r} has no dilution regression result.")
            x_line = np.linspace(0.0, float(np.max(xs)) * 1.05, 100)
            ax.plot(
                x_line,
                fit.slope * x_line + fit.intercept,
                color=color,
                linewidth=1.5,
                linestyle="--",
                label=f"{name} linear fit",
            )
            annotations.append(
                f"{name}: y = {fit.slope:.4f}x {fit.intercept:+.4f}  "
                f"(R² = {fit.rvalue**2:.4f})\n"
                f"    slope = {fit.slope:.4f} {self._unit} (original concentration)"
            )
            x_points.extend(xs.tolist())
        # x 轴刻度直接标出对应稀释倍数, 便于与实验梯度对应
        tick_values = sorted({round(x, 6) for x in x_points})
        ax.set_xticks(tick_values, labels=[f"1/{1 / x:g}" for x in tick_values])
        ax.set_xlabel("Relative concentration (1/dilution)")
        ax.set_ylabel(
            f"Back-calculated concentration ({self._unit})"
            if self._unit
            else "Back-calculated concentration"
        )
        ax.set_title("Dilution linearity")
        ax.set_xlim(-0.02, max(tick_values) * 1.08)
        ax.text(
            0.02,
            0.98,
            "\n".join(annotations),
            transform=ax.transAxes,
            va="top",
            ha="left",
            fontsize=9,
        )
        ax.legend()
        return fig

    def __getitem__(self, key: str) -> pd.DataFrame:
        """按组名返回该组的浓度结果子表 (调用 :meth:`apply` 后可用)。

        Parameters
        ----------
        key : str
            未知组名 (即组定义中的 ``"name"``), 例如 ``protocol["20d42243"]``。

        Returns
        -------
        pandas.DataFrame
            该组全部孔的 ``results`` 子表 (Well, Value, Concentration, ...)。
        """
        if self._results is None:
            raise RuntimeError("Call apply(plate) before accessing results.")
        subset = self._results[self._results["Group"] == key]
        if subset.empty:
            raise KeyError(
                f"Group {key!r} not found in results. "
                f"Available groups: {sorted(self._results['Group'].unique())}"
            )
        return subset.reset_index(drop=True)
