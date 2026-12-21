"""
The figure digitizer's walkthrough (the 'Walkthrough' button in its tool bar): the tools, the figure, the selected
series, each tab and what its parts do, the keys, and moving between figures. The same form as the other windows'
walkthroughs (gui/tour.py); every control the editor shows is covered by a step (tests/test_walkthrough_coverage.py).

Built for one DigitizerWidget: in a run (four tabs, columns of the dataset) or reading figures for themselves
(`plain`: three tabs, axes named freely, files per figure). The window around it (the figure review) adds a last
step when it has the buttons between figures.
"""
from __future__ import annotations

from typing import List

from parameter_extractor.gui.tour import Step, rich


def tour_steps(w) -> List[Step]:
    """The steps for the editor `w` (a DigitizerWidget)."""
    plain = w.plain
    tab = {w.tabs.tabText(i): i for i in range(w.tabs.count())}

    def on(name):
        return lambda: w.tabs.setCurrentIndex(tab[name])

    def page(name):
        return w.tabs.widget(tab[name])

    def sliders(*spins):
        return [x for s in spins for x in (getattr(s, "slider", None), s)]

    def scrolled_to(name, widget):
        """The tab shown, scrolled so that `widget` (a section's lowest control) is in view with room above."""
        def show():
            on(name)()
            from PySide6.QtWidgets import QScrollArea
            parent = widget().parentWidget()
            while parent is not None and not isinstance(parent, QScrollArea):
                parent = parent.parentWidget()
            if parent is not None:
                parent.ensureWidgetVisible(widget(), 0, 30)
        return show

    def dialog(*names):
        window = w.window()
        return [getattr(window, n, None) for n in names]

    where = ("Each figure's points go into a file of their own (and the rows you choose to make of them)."
             if plain else "Each series becomes rows of the dataset, its values in the columns you choose.")
    steps = [
        Step("Digitizing a figure",
             rich("The values a plot shows, read off it in three steps:", [
                      ("1. Calibrate", "Two known values on each axis."),
                      ("2. Series", "One per line or kind of marker."),
                      ("3. Points", "Clicked by hand, or found by the Find tab's tools; then checked.")],
                  where)),
        Step("The tools",
             rich("What a click on the figure does. One tool is on at a time.", [
                 ("Move", "Pan: drag the figure about. Scroll or pinch zooms with any tool."),
                 ("Calibrate", "X axis / Y axis: click two numbered ticks on each axis."),
                 ("Place", "Add points, Delete, Error bars (click a bar's ends), Box (a box plot)."),
                 ("Find", "Curve (points along a line), Peaks (a spectrum's), Legend (a series from a legend "
                          "entry)."),
                 ("Magnifier / Undo", "An enlarged view beside the cursor while placing; undo the last change "
                                      "(Ctrl+Z).")],
                 "The line under the tools says what the tool does, and what the last action found."),
             targets=lambda: [w.toolbar]),
        Step("The figure",
             rich("The page the figure is on. Zoom in on the plot before placing points: clicks are read to half a "
                  "pixel of the page, and snap to markers, bars and ticks where the PDF draws them.", [
                      ("Points", "The selected series' points are large, with a white ring; the others small and "
                                 "faint. Drag one to move it; right-click removes it."),
                      ("Calibration", "X1 / X2 and Y1 / Y2 are the markers on the axes; a dashed guide runs through "
                                      "each pair.")],
                  "The coordinates under the cursor are shown under the figure."),
             targets=lambda: [w.canvas, w.hover_label]),
        Step("The selected series",
             rich("Always in view, on every tab: where new points go.", [
                 ("Its look", "Its colour, name, how its markers look in the figure, and how many points it has."),
                 ("◀ ▶ (or Tab / Shift+Tab)", "The previous / next series, from anywhere in the window; the number "
                                              "keys 1-9 over the figure pick one."),
                 ("+ New series", "An empty series to fill.")],
                 "A long name is shortened here; its whole text is in the tooltip."),
             targets=lambda: [w.series_strip]),
        Step("Axes",
             rich("The tabs: Axes, Series, Find" + ("" if plain else " and Figure") + ". First the axes: nothing can "
                  "be read before they are calibrated.", [
                 ("Coordinate system", "Each panel, second y axis, part of a broken axis or inset has its own; + "
                                       "adds one."),
                 ("Kind", "An x-y plot or a ternary diagram."),
                 ("Settings from…", "Another figure of the paper's calibration and settings.")]),
             targets=lambda: [w.tabs.tabBar(), page("Axes")], show=on("Axes")),
        Step("Calibrating an axis",
             rich("With the X axis tool, click two numbered ticks far apart and type their values (X1, X2); the "
                  "same for Y. Or let the Find tab do it.", [
                      ("Check", "A third tick: warns if it doesn't fit."),
                      ("Scale", "Log scale; categories for an axis of names."),
                      ("Name" if plain else "Column",
                       "The axis's name in the files." if plain else "The column its values go in (× a multiplier)."),
                      ("Rounding", "Snap values to whole numbers or decimals.")]),
             targets=lambda: [w.mode_buttons["x"], w.mode_buttons["y"], w.axis_boxes["x"], w.axis_boxes["y"]],
             show=on("Axes")),
        Step("A colour scale",
             rich("Points or cells coloured by a third value (a colour bar beside the plot): place the bar's two "
                  "ends and type their values; each point's colour is then read as a value on that scale."),
             targets=lambda: [w.colour_expander], show=on("Axes")),
        Step("Series",
             rich("The series of the figure and the selected one's details.", [
                 ("The list", "Double-click to rename; + / − add and remove. 'Show only this one' hides the others' "
                              "points where they overlap."),
                 ("Details", "The coordinate system it is read against, a segment of stacked bars, notes."),
                 ("Points", "Each point's values as read off the axes; pick one to select it on the figure and "
                            "move it with the arrow keys.")]
                 + ([] if plain else [("Conditions and composition", "What differs between the series (a "
                                                                     "temperature, a starting concentration): "
                                                                     "written into its rows.")])),
             targets=lambda: [page("Series")], show=on("Series")),
        Step("Find: the axes and their titles",
             rich("Everything the app can find by itself is on this tab.", [
                 ("Calibrate this one / All", "Finds the plot's frame and places the markers on its outermost "
                                              "numbered ticks (zoom to a panel first when there are several)."),
                 ("Read the axis titles", "The words printed beside the axes, into their names."),
                 ("Click the titles…", "Where one is missed: click the x title, then the y title.")],
                 "Check the markers and names afterwards (Axes tab)."),
             targets=lambda: [w.auto_axes_btn, w.auto_axes_all_btn, w.clear_axes_btn, w.titles_btn,
                              w.click_titles_btn, w.find_axes_status],
             show=on("Find")),
        Step("Find: markers and bars",
             rich("Data points found in the plot.", [
                 ("Find all points", "Every marker and bar top, each kind of marker into a series: one named for "
                                     "it, an empty one, or a new one named from the legend."),
                 ("Points like an example…", "Click one marker: those drawn alike are shown for the selected "
                                             "series."),
                 ("Similarity", "How alike they must look, in pictures (a drawn figure's markers are exact).")]),
             targets=lambda: [w.auto_points_btn, w.auto_points_all_btn, w.find_points_btn]
             + sliders(w.similarity_spin), show=on("Find")),
        Step("Find: legends",
             rich("Legend, Curve and Peaks show what they find first, as dashed rings, with Add / Discard above the "
                  "figure (Enter / Esc).", [
                      ("Click a legend entry", "In the plot's legend or the caption's ('♦ = glycine'): a series named "
                                               "from it, with the markers drawn like its symbol."),
                      ("The caption's legend", "Listed here when the caption has one: show its markers, or add "
                                               "them all as series at once.")]),
             targets=lambda: [w.legend_btn, w.caption_list, w.caption_show_btn, w.caption_add_btn, w.caption_status,
                              w.preview_bar],
             show=on("Find")),
        Step("Find: points along a curve",
             rich("Click a line or curve: points along it, for the selected series.", [
                  ("Where", "Evenly spaced (the slider: how many), at x values you type, at another series' x "
                            "values, or at every vertex the line is drawn with.")],
                  "A line the PDF draws is read from its drawing; in a picture it is followed by its colour."),
             targets=lambda: [w.curve_btn, w.curve_how, w.curve_values, w.curve_series, w.curve_count_row]
             + sliders(w.curve_count), show=on("Find")),
        Step("Find: peaks",
             rich("Spectra and chromatograms: click the trace, and its peaks are shown.", [
                 ("Prominence / Apart / At most", "How tall a peak must stand, how far apart, how many; the rings "
                                                  "follow the sliders as they move."),
                 ("Area share", "Each peak's share of its series' total area, into the column chosen here.")]),
             targets=lambda: [w.peaks_btn, w.area_column_combo] + sliders(w.peak_share, w.peak_apart, w.peak_most),
             show=scrolled_to("Find", lambda: w.area_column_combo if w.area_column_combo.isVisible() else w.peak_most)),
        Step("Find: error bars" + ("" if plain else " and automatic steps"),
             rich("Error bars are read with the points they belong to when this is on; the Error bars tool sets "
                  "them by hand.", [] if plain else [
                      ("When suggestions arrive", "The model's suggestions name the series and axes; then the axes "
                                                  "can be calibrated and the points found without a click.")],
                  "These choices are remembered for the next figures."),
             targets=lambda: [w.auto_errors_box, w.auto_axes_box, w.auto_points_box, w.points_status],
             show=scrolled_to("Find", lambda: w.points_status)),
    ]
    if "Figure" in tab:
        steps.append(Step("Figure",
                          rich("What holds for the whole figure.", [
                              ("Data from another paper", "When the figure reproduces another paper's data: its "
                                                          "reference (the rows are marked as cited)."),
                              ("One row per x value", "When the series are columns of one experiment rather than "
                                                      "experiments of their own.")]),
                          targets=lambda: [page("Figure")], show=on("Figure")))
    steps.append(Step("Keys",
                      rich("For working quickly:", [
                          ("Tab / Shift+Tab", "The next / previous series, from anywhere in the window."),
                          ("1-9", "Over the figure: that series."),
                          ("Arrow keys", "Nudge the point just placed or picked (Shift: further)."),
                          ("Enter / Esc", "Keep or drop what a Find tool shows; Esc also stops clicking titles."),
                          ("Ctrl+Z", "Undo; a whole automatic step at once.")])))
    if any(dialog("prev_btn", "next_btn")):
        steps.append(Step("Between figures",
                          rich("Each figure keeps its editor until you finish, so you can go back.", [
                              ("◀ ▶", "The previous / next figure."),
                              ("Back to the overview", "Every figure as a card: digitize, skip, or see what's "
                                                       "done.")]),
                          targets=lambda: dialog("prev_btn", "overview_btn", "next_btn", "save_btn",
                                                 "cancel_digitizing_btn")))
    return steps
