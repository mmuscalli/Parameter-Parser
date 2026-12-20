"""
Figures: detected plot images, the model's suggested reading of a plot
(FigurePlan), and what the user digitized by hand (DigitizedFigure).

Flow: ingestion/figure_finder.py finds FigureCandidates while the PDF is
parsed -> the user chooses Skip or Digitize per figure -> for Digitize, the
figure_planner stage returns a FigurePlan (axis meanings, series, conditions)
as editable suggestions -> the user calibrates axes and clicks points ->
DigitizedFigure -> ingestion/figure_rows.py turns each series into a set of
rows. Skipped figures never reach the dataset.

Coordinates: pixel positions (px, py) are in the rendered page image, whose
resolution is FigureCandidate.render_scale pixels per PDF point.
"""
from __future__ import annotations
from typing import List, Literal, Optional, Tuple

from pydantic.json_schema import SkipJsonSchema
from pydantic import BaseModel, ConfigDict, Field, field_validator

from parameter_extractor.schemas.common import NOTE_DESC, capped

BBox = Tuple[float, float, float, float]   # x0, top, x1, bottom in PDF points


class FigureCandidate(BaseModel):
    figure_id: str                 # "Fig. 3"
    number: int
    page: int                      # 1-based
    caption: str                   # best-effort text; OCR can garble it (the image is authoritative)
    figure_bbox: BBox              # estimated plot area, above the caption
    caption_bbox: BBox
    page_image: str                # path to the rendered page (PNG)
    crop_image: str                # path to figure + caption crop, as shown to the model
    render_scale: float            # page image pixels per PDF point
    # numbers in the PDF's text layer inside the figure (vector plots' tick labels):
    # (centre x, centre y, value) in page-image pixels; empty for plots that are images
    tick_numbers: List[Tuple[float, float, float]] = Field(default_factory=list)
    # words of 2+ characters in the PDF's text layer inside the figure (x0, top, x1, bottom), page-image
    # pixels: automatic point finding skips them (letters with holes look like markers). Single characters
    # are left out: a scan's OCR layer can read a marker as 'o' or '+'.
    text_boxes: List[Tuple[float, float, float, float]] = Field(default_factory=list)
    # the same words with their text (x0, top, x1, bottom, text): a legend entry's name
    words: List[Tuple[float, float, float, float, str]] = Field(default_factory=list)
    # a legend written in the caption ('♦=glycine'): (x0, top, x1, bottom, marker description, name), page-image
    # pixels (digitizing/caption_legend.py)
    legend: List[Tuple[float, float, float, float, str, str]] = Field(default_factory=list)
    # a figure in the paper's supplementary information (Fig. S1): `page` counts on from the paper's pages,
    # `page_label` is the supplement's own ('S3')
    supplement: bool = False
    page_label: str = ""
    prefix: str = ""               # an appendix's letter: 'A' for 'Fig. A1' (Riggi2023)
    # the shapes the PDF draws the figure with (digitizing/vectors.py), page-image pixels; '' for a figure that is a
    # picture, or one drawn with too many shapes
    vector_file: str = ""

    @property
    def tag(self) -> str:
        """'3', 'A1' (appendix), or 'S3' for a supplement's figure: file and audit names."""
        return f"S{self.number}" if self.supplement else f"{self.prefix}{self.number}"


# ---- the model's suggestions (structured output of the figure_planner stage) ----

# The figure planner answers through a NON-strict tool (prompt caching): a field with a default is optional
# there, and Sonnet once left `panels` out entirely (Riggi2023 Fig. 2) and once poured everything
# into an axis `note`. Every field of the plan is required in the schema sent; Python defaults stay.
def _require_all(schema: dict) -> None:
    schema["required"] = list(schema.get("properties", {}))


class SpeciesAmount(BaseModel):
    model_config = ConfigDict(json_schema_extra=_require_all)
    name: str = Field(description="Species name from the controlled vocabulary, e.g. 'NaCl', 'Gly'; "
                                   "a species not in it keeps the paper's name (never left out).")
    concentration_mM: Optional[float] = Field(description="Initial concentration in mM (mol dm-3 x 1000).")
    basis: Literal["stated", "indirect"] = Field(
        default="stated",
        description="'stated': the paper gives this as the starting concentration. 'indirect': the paper "
                    "gives it another way -- e.g. measured in a control run without reaction, or for the feed "
                    "or injected solution -- and it's the best available value (say what in `source`).")
    source: str = Field(default="", description="Where and how the paper gives it, e.g. 'Methods: outlet "
                                                "concentration in the 27 C control run, hand-operated system'.")


class AxisVariable(BaseModel):
    # every field required in the schema sent to the model: with the new optional fields Sonnet
    # wrote everything into `note` and ran on ("ok. --- end. --- ok ...") until it stopped, one panel planned
    # (the same failure as aa57186-25's stages, stages/optional.py). Python defaults stay for old answers.
    model_config = ConfigDict(json_schema_extra=_require_all)
    label: str = Field(description="Axis title exactly as printed, e.g. 't/h' or '% Gly-Gly'.")
    column: Optional[str] = Field(
        description="The template column this axis's values belong in (e.g. 'duration_hr', "
                    "'sampled_Gly-Gly_aq_%yield'), chosen from the provided column list; null "
                    "if no column fits (e.g. a derived rate or a hydration enthalpy).")
    multiplier: float = Field(
        default=1.0,
        description="Factor that converts a value read off the axis into the column's unit, e.g. "
                    "1000 for an axis in mol dm-3 going into an _mM column, 0.001 for an axis "
                    "labelled '10^3 x (% yield)'.")
    scale: Literal["linear", "log"] = "linear"
    # averaged values (Riggi2023: 'avg. max. linear oligomer length' over triplicates)
    # -> '<name>_avg_<unit>' columns and set type "Average"
    average: bool = Field(default=False, description="True when the plotted values are AVERAGES over several runs "
                                                     "or replicates (axis label or caption: avg., mean, "
                                                     "averaged across triplicates).")
    # the digitizer should already hold the column a value goes in, also (Riggi2023 Fig. 2)
    # when it's a new one, and a bar chart's x axis is a list of categories, not numbers
    new_column: str = Field(default="", description="Only when `column` is null because no listed column fits: "
                                                    "a short snake_case name for a NEW column, ending in the "
                                                    "unit's suffix (_mM, _hr, _C, _bar, _nt, _%yield ...), "
                                                    "e.g. 'max_linear_oligomer_length_nt'; '' for a derived "
                                                    "quantity that shouldn't be stored.")
    categorical: bool = Field(default=False, description="True for an axis of CATEGORIES (a bar chart's mineral "
                                                         "names): `column` is the column the category itself "
                                                         "goes in (e.g. 'solid_material_name'), and each series "
                                                         "gives its category as a condition in that column.")
    # plotted values that are LOGARITHMS go in their own (Cleaves2008 Fig. 2, 'Log % yield')
    # '<name>_log10_<unit>' column as plotted -- not into the yield column, not converted
    log_values: bool = Field(default=False, description="True when the plotted values are LOGARITHMS of the "
                                                        "quantity (axis titled 'Log % yield', 'log [Gly]', 'log k'); "
                                                        "`column` is still the quantity's own column -- the app stores "
                                                        "the logarithms in a column of their own. False for an axis "
                                                        "that is only drawn on a log scale (ticks 1, 10, 100).")
    log_values_set: SkipJsonSchema[Optional[bool]] = None   # the user's choice in the digitizer (None: as planned / title)
    log_base_set: SkipJsonSchema[str] = ""          # ... and its base, 'log10' / 'ln' ('': from the title, else log10)
    # plotted values that are a RECIPROCAL of the quantity (an Arrhenius plot's '1000/T'): k, the value being k / quantity;
    # converted back to the quantity. None: from the axis title ('1000/T', '10^4/T', '1/T'); 0: not a reciprocal
    reciprocal_set: SkipJsonSchema[Optional[float]] = None
    # the user's rounding in the digitizer (values snap to this many decimals); not the model's
    decimals: SkipJsonSchema[Optional[int]] = None
    # ... and a value within this many pixels of a whole number becomes that whole number (0 = off): bars ending
    # on whole lengths read 2.1 from a click or an axis line a few pixels off, while 3.5 averages stay
    whole_within_px: SkipJsonSchema[float] = 0.0
    # False when the user chose '(none -- not stored)' in the digitizer: no column is made up for the axis
    store: SkipJsonSchema[bool] = True
    tick_labels: List[float] = Field(
        default_factory=list,
        description="The numbers printed at this axis's labelled ticks, in order from the low end of the "
                    "axis (left / bottom) to the high end, exactly as printed, e.g. [200, 250, 300, 350, "
                    "400, 450]. Used to place the calibration markers automatically.")
    note: Optional[str] = Field(default=None, description=NOTE_DESC)

    @field_validator("note")
    @classmethod
    def _short_note(cls, v):
        return capped(v, 200) if v else v


class SeriesCondition(BaseModel):
    """Any other experimental condition of a series (pressure, flow rate, volume,
    atmosphere, residence time, ...): the column it belongs in and the value AS PRINTED,
    with its unit -- converted to the column's unit by the app (units.py), not the model.
    Flat, no Optional fields (structured-output grammar size)."""
    model_config = ConfigDict(json_schema_extra=_require_all)
    column: str = Field(description="The column this condition belongs in, chosen from the column list, e.g. "
                                    "'initial_pressure_bar', 'flow_rate_mL_min', 'headspace_gas_name'. If no "
                                    "column fits, a short snake_case name for a new one.")
    value: str = Field(description="As printed, with its unit, e.g. '22.2 MPa', '10 mL min-1', 'N2'.")
    source: str = Field(default="", description="Where it's stated, e.g. 'caption', 'Methods', 'legend'.")


class PlannedSeries(BaseModel):
    model_config = ConfigDict(json_schema_extra=_require_all)
    label: str = Field(description="How the series is identified, e.g. 'pH 1.93' or 'Na+'.")
    marker: Optional[str] = Field(default=None, description="Marker/line style, e.g. 'open diamond', 'dashed line'.")
    set_label: Optional[str] = Field(
        default=None, description="Exact structure-plan set_label if this series is the same "
                                  "experiment as a tabulated set, else null.")
    initial_species: List[SpeciesAmount] = Field(
        default_factory=list, description="COMPLETE initial composition of this series, including "
                                          "components common to all series.")
    initial_temperature_C: Optional[float] = None
    initial_pH: Optional[float] = None
    conditions: List[SeriesCondition] = Field(
        default_factory=list,
        description="Every OTHER stated condition of this series (pressure, flow rate, volumes, gas, "
                    "residence time, ...), including ones shared by the whole panel or figure.")
    y_column: str = Field(
        default="",
        description="Only when this series' y values belong in a DIFFERENT column than its panel's y-axis "
                    "column -- an axis shared by several quantities (e.g. 'Concentration of Gly-Gly and "
                    "diketopiperazine': the diketopiperazine series -> its own column). '' otherwise.")
    notes: Optional[str] = None


class PlannedPanel(BaseModel):
    model_config = ConfigDict(json_schema_extra=_require_all)
    name: str = Field(description="'main', or e.g. '(a)', '(b)', 'right y-axis' when a figure "
                                  "has several panels or a second axis.")
    x: AxisVariable
    y: AxisVariable
    series: List[PlannedSeries] = Field(default_factory=list)


class ConcentrationFound(BaseModel):
    """A concentration the paper gives for a species in this figure's experiments, as
    printed; the app converts it and fills it into the series it applies to (only where
    the series has no concentration for that species yet). Flat, no Optional fields."""
    model_config = ConfigDict(json_schema_extra=_require_all)
    species: str = Field(description="Species name as in the series' initial_species, e.g. 'Gly'.")
    value: str = Field(description="As printed, with its unit, e.g. '0.065 M', '1.0 mol dm-3', '50 mM'; a power "
                                   "of ten as '10^-1 M' (when the text shows '10 - 1 M' or '10-1 M', its superscript "
                                   "was lost: check the figure).")
    # series labels repeat across panels ('DKP' in A and B), so a (Cleaves2008 Fig. 2)
    # concentration for panel A also reached panel B's series
    panel: str = Field(default="", description="The panel it applies to, exactly as in `panels` (e.g. '(A)'); '' "
                                               "when it holds in every panel.")
    series: List[str] = Field(default_factory=list,
                              description="Exact labels of the series it applies to (within `panel`); [] = all "
                                          "series (of that panel).")
    basis: Literal["stated", "indirect"] = Field(
        default="stated", description="'indirect' when the paper gives it another way than as the starting "
                                      "concentration (control run without reaction, feed/injected solution).")
    source: str = Field(default="", description="Where and how it's given, e.g. 'Methods: outlet concentration "
                                                "in the control run, hand-operated injection system'.")


class FigurePlan(BaseModel):
    model_config = ConfigDict(json_schema_extra=_require_all)
    figure_id: str
    is_data_plot: bool = Field(description="True if the figure plots numeric data on calibrated axes.")
    plot_kind: Literal["scatter", "line", "scatter_with_fit", "bar", "other"]
    panels: List[PlannedPanel] = Field(default_factory=list)
    duplicates_tabulated_data: bool = Field(
        description="True if the plotted points appear to be the same values already given in a table.")
    data_source: str = Field(
        default="", description="'' if the plotted data was measured in this paper; otherwise the original "
                                "reference (e.g. a figure 'redrawn from ref. 12' -> that reference as the "
                                "reference list gives it).")
    duplicate_note: Optional[str] = None
    # each temperature is its own experiment and the series are the products (Cleaves2008 Fig. 2)
    # measured in it -- one row per x value, one column per series, not one row per point
    rows_by_x: bool = Field(
        default=False,
        description="True when each x value is ONE experiment and the series are different quantities measured in "
                    "it (e.g. the yields of glycine, DKP, gly2, gly3 at each temperature, each run separately): the "
                    "app then makes one row per x value with each series in its own column -- give every series "
                    "its own `y_column`. False when each series is its own experiment followed over x (a time "
                    "course, a titration).")
    # said once for the whole figure instead of on each of its series (Riggi2023 Fig. 2 repeated
    # ten paper-wide conditions on all 29 bars -- 63% of a 13.6K-token answer)
    shared_conditions: List[SeriesCondition] = Field(
        default_factory=list,
        description="Conditions every series of THIS figure shares that the paper doesn't state for all its "
                    "experiments -- each once here, not on the series.")
    concentrations: List[ConcentrationFound] = Field(
        default_factory=list,
        description="EVERY concentration the paper gives (anywhere: caption, passages, concentration "
                    "passages) for the species of these series, with the series each applies to.")
    notes: Optional[str] = None


# ---- what the user digitized -------------------------------------------------

class CalibrationPoint(BaseModel):
    px: float
    py: float
    value: Optional[float] = None


class AxisCalibration(BaseModel):
    p1: Optional[CalibrationPoint] = None
    p2: Optional[CalibrationPoint] = None
    log: bool = False
    # a third labelled tick clicked to check the two (the digitizer says how far off it reads); never used to read
    check: Optional[CalibrationPoint] = None

    def complete(self) -> bool:
        return (self.p1 is not None and self.p2 is not None and self.p1.value is not None
                and self.p2.value is not None and self.p1.value != self.p2.value
                and (not self.log or (self.p1.value > 0 and self.p2.value > 0)))


class ColorScale(BaseModel):
    """A colour bar: its two ends clicked with their values, and the colours sampled between them (from p1 to p2) --
    a point's colour then reads as a value (a colour-coded scatter plot, a heatmap's cell)."""
    p1: Optional[CalibrationPoint] = None
    p2: Optional[CalibrationPoint] = None
    log: bool = False
    colors: List[Tuple[int, int, int]] = Field(default_factory=list)

    def complete(self) -> bool:
        return (self.p1 is not None and self.p2 is not None and self.p1.value is not None
                and self.p2.value is not None and self.p1.value != self.p2.value and len(self.colors) >= 2
                and (not self.log or (self.p1.value > 0 and self.p2.value > 0)))


class DigitizedPanel(BaseModel):
    name: str = "main"
    x_cal: AxisCalibration = Field(default_factory=AxisCalibration)
    y_cal: AxisCalibration = Field(default_factory=AxisCalibration)
    x: AxisVariable = Field(default_factory=lambda: AxisVariable(label="x", column=None))
    y: AxisVariable = Field(default_factory=lambda: AxisVariable(label="y", column=None))
    # bars running sideways: the categories (x, as for upright bars) down the side, the values (y) along the bottom --
    # the y calibration then lies along the horizontal axis
    horizontal_bars: bool = False
    # a third variable shown by colour: its column and the colour bar's calibration
    z: Optional[AxisVariable] = None
    z_cal: ColorScale = Field(default_factory=ColorScale)
    # a ternary diagram: the three corners clicked (A, B, C; each one's value = its component's value there, 100 for
    # percentages); x and y are then components A and B (their calibrations derived from the corners), `c` is C
    ternary: bool = False
    corners: List[Optional[CalibrationPoint]] = Field(default_factory=list)
    c: Optional[AxisVariable] = None
    # a peak's area share (% of its series' total area) goes in this column, for peaks found on a spectrum
    area_column: str = ""


class DigitizedPoint(BaseModel):
    px: float
    py: float
    # an error bar: the pixel heights of its upper and lower ends, None when not marked;
    # written as '<y column>_err_plus' / '_err_minus' (the minus negative), like the conditions' uncertainties
    err_hi_py: Optional[float] = None
    err_lo_py: Optional[float] = None
    # an error bar in x: the pixel x of its left and right ends ('<x column>_err_plus' / '_err_minus')
    err_left_px: Optional[float] = None
    err_right_px: Optional[float] = None
    # a box plot's box (the point is its median): pixel y of the upper whisker's end, the box's top and bottom, the
    # lower whisker's end -- written as '<y column>_whisker_high', '_q3', '_q1', '_whisker_low'; None = not marked
    box: Optional[List[Optional[float]]] = None
    # the colour at the point (read against the panel's colour scale) and, for a peak found on a trace, its area in
    # axis units (x × y)
    rgb: Optional[Tuple[int, int, int]] = None
    area: Optional[float] = None


class DigitizedSeries(BaseModel):
    label: str
    panel: int = 0                                  # index into DigitizedFigure.panels
    points: List[DigitizedPoint] = Field(default_factory=list)
    initial_species: List[SpeciesAmount] = Field(default_factory=list)
    initial_temperature_C: Optional[float] = None
    initial_pH: Optional[float] = None
    conditions: List[SeriesCondition] = Field(default_factory=list)   # pressure, flow rate, ... (editable)
    y_column: str = ""                              # overrides the panel's y column for this series ('' = use it)
    notes: Optional[str] = None
    # a stacked bar chart's series: each point is a segment's top, its value measured from the top of the segment
    # below it (another series' point at the same x), not from the axis
    stacked: bool = False


class DigitizedFigure(BaseModel):
    figure_id: str
    number: int
    page: int
    caption: str
    render_scale: float
    page_image: str
    figure_bbox: Optional[BBox] = None              # the detected area, PDF points (for the audit image)
    tick_numbers: List[Tuple[float, float, float]] = Field(default_factory=list)   # see FigureCandidate
    text_boxes: List[Tuple[float, float, float, float]] = Field(default_factory=list)  # see FigureCandidate
    words: List[Tuple[float, float, float, float, str]] = Field(default_factory=list)  # see FigureCandidate
    legend: List[Tuple[float, float, float, float, str, str]] = Field(default_factory=list)  # see FigureCandidate
    data_source: str = ""                           # original reference if the plotted data is cited
    rows_by_x: bool = False                         # one row per x value, series as columns (FigurePlan.rows_by_x)
    panels: List[DigitizedPanel] = Field(default_factory=lambda: [DigitizedPanel()])
    series: List[DigitizedSeries] = Field(default_factory=list)
    plan: Optional[FigurePlan] = None               # the suggestions it started from, for the audit trail
    supplement: bool = False                        # see FigureCandidate
    page_label: str = ""
    prefix: str = ""
    vector_file: str = ""                           # see FigureCandidate
    # digitized without the editor ("Digitize easy figures automatically", digitizing/auto_figure.py)
    auto_digitized: bool = False
    auto_summary: str = ""
    # where fig-<N>.digitized.png was cut from the page render, page pixels (digitizing/annotate.save_digitized); the
    # Flagged values window boxes points on it. None: an older file, cut by annotate.figure_area_box
    annotated_box: Optional[List[float]] = None
    # what applying the suggestions' concentrations needs checked ('10-1 M' read as 10^-1 M; not convertible) --
    # reported with the figure's rows (figure_rows) and shown in the digitizer
    plan_notes: List[str] = Field(default_factory=list)
    # time spent on it in the editor, seconds (gui/figure_dialog.FigureClock): `time_open_s` while its editor was
    # shown, `time_active_s` the part with input (pauses of more than FigureClock.IDLE_S between clicks / keys not
    # counted). None: not digitized by hand, or an older file
    time_open_s: Optional[float] = None
    time_active_s: Optional[float] = None

    @property
    def tag(self) -> str:
        return f"S{self.number}" if self.supplement else f"{self.prefix}{self.number}"
