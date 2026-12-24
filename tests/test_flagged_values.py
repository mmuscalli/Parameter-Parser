"""
Offline tests for which values a flag is about and the Flagged values window (flag_targets.py, gui/flagged_values.py): flags about exactly the same values merged (different kinds, located
precisely), older run folders consolidated when opened, the window's rows / every-row flags / details / image / ticks /
corrections. eder1994 replay, no API.

Run with: python tests/test_flagged_values.py
"""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from parameter_extractor import api_client, corrections as corr, flag_targets as ft, run_folder  # noqa: E402
from parameter_extractor.pipeline import run_pipeline  # noqa: E402
from parameter_extractor.validation.plausibility_checks import Flag  # noqa: E402
from test_pipeline_offline import PDF, _config, _have_inputs, _replay_send  # noqa: E402

SRC = "Table 2, Conditions (right block, third group)"


def _index():
    obs = [{"full_id": f"0010130{i}", "column": "initial_BaCl2_aq_mM", "value": "2500.0",
            "source": SRC + " [mM computed by the pipeline from 2.5 mol dm-3]", "quote": "2.50 mol dm-3 87 °C"}
           for i in (1, 2, 3)]
    obs += [{"full_id": f"0010100{i}", "column": "initial_BaCl2_aq_mM", "value": "1670.0",          # the 1.67 block
             "source": "Table 2, Conditions [mM computed by the pipeline from 1.67 mol dm-3]",
             "quote": "Ba2+ 1.67 mol dm-3 80 °C"} for i in (1, 2, 3)]
    obs += [{"full_id": f"0010120{i}", "column": "initial_CaCl2_aq_mM", "value": "2500.0", "source": "Table 2",
             "quote": ""} for i in (1, 2, 3)]
    obs += [{"full_id": f"0010120{i}", "column": "experiment_type", "value": "Batch", "source": "", "quote": ""}
            for i in (1, 2, 3)]
    return ft.Index(obs)


def test_flags_about_the_same_values_are_merged():
    idx = _index()
    ident = Flag("identity_not_quoted", "BaCl2: the quote for 1 value(s) doesn't name it", quote="2.50 mol dm-3 87 °C",
                 source=SRC)
    low = Flag("low_confidence", "initial BaCl2 = 2.5 mol dm-3 (set 'Ba2+') has confidence 'medium'.", source=SRC)
    cells, precise = ft.located(low, idx)
    assert precise and cells == {(f"0010130{i}", "initial_BaCl2_aq_mM") for i in (1, 2, 3)}
    merged, _ = ft.consolidate([low, ident], {}, idx)
    assert len(merged) == 1 and merged[0].kind == "identity_not_quoted"        # the stronger reason leads
    assert "Also flagged for the same value(s):\n- (low confidence) initial BaCl2" in merged[0].message
    # the same kind twice (one per species / planet): kept apart; a guess (every row of a column): not merged
    twin = Flag("identity_not_quoted", "BaCl2: a second, other note", source=SRC)
    assert len(ft.consolidate([ident, twin], {}, idx)[0]) == 2
    a = Flag("low_confidence", "experiment_type = 'Batch' for every experiment set has confidence 'medium'.")
    b = Flag("derived_value", "experiment_type filled from the setup.")
    assert not ft.located(a, idx)[1] and len(ft.consolidate([a, b], {}, idx)[0]) == 2
    # a location every cell of the column shares tells nothing apart; the quote does (eder1994 CaCl2)
    ca = [{"full_id": f"00101{n}00{i}", "column": "initial_CaCl2_aq_mM", "value": "2500.0",
           "source": "Table 2, Conditions [mM computed by the pipeline from 2.5 mol dm-3]",
           "quote": q} for n, q in (("2", "2.50 mol dm-3 80 °C"), ("3", "2.50 mol dm-3 87 °C")) for i in (1, 2, 3)]
    ca_idx = ft.Index(ca)
    ca_flag = Flag("identity_not_quoted", "CaCl2: the quote for 1 value(s) doesn't name it", source="Table 2, Conditions",
                   quote="2.50 mol dm-3 80 °C")
    cells, precise = ft.located(ca_flag, ca_idx)
    assert precise and cells == {(f"00101200{i}", "initial_CaCl2_aq_mM") for i in (1, 2, 3)}
    assert not ft.located(Flag("low_confidence", "CaCl2 has confidence 'medium'", source="Table 2, Conditions"),
                          ca_idx)[1]
    # flags about the paper aren't about values
    assert ft.targets(Flag("reused_answer", "Resumed from ..."), idx) == set()


def test_a_quote_that_doesnt_contain_its_value():
    """An eder1994 run: reagent_suppliers 'Fluka (...); Merck (...); Senn Chemical (...)' quoted as 'All chemicals
    were used without further purification.' -> one flag for the column, with the passage naming the suppliers; it
    merges with the column's medium-confidence flag (same cells). Numbers, the app's own values and quotes sharing a
    word with their value aren't flagged."""
    from types import SimpleNamespace as N
    from parameter_extractor.validation.quotes import unrelated_quotes
    value = "Fluka (NH4Cl, KCl); Merck (NaCl, BaCl2); Senn Chemical (glycine)"
    quote = "All chemicals were used without further purification."
    obs = [N(full_id=f"00100100{i}", column="reagent_suppliers", value=value, quote=quote, source="Experimental",
             origin="experimental conditions") for i in range(3)]
    obs += [N(full_id="001001001", column="initial_temperature_C", value=80.0, quote="at 353 K", source="",
              origin="experimental conditions"),
            N(full_id="001001001", column="stirring_agitation", value="without stirring", quote="no stirring was used",
              source="", origin="experimental conditions"),
            N(full_id="001001001", column="solvent_name", value="distilled water", quote="aqueous", source="",
              origin="experimental conditions")]
    pages = ["Introduction text about peptides.",
             "The salts NH4Cl and KCl were obtained from Fluka, NaCl from Merck,\nglycine from Senn Chemical. " + quote]
    flags = unrelated_quotes(obs, pages)
    assert len(flags) == 1 and flags[0].kind == "quote_unrelated" and flags[0].page == 2
    assert "reagent_suppliers" in flags[0].message and "3 row(s)" in flags[0].message
    assert "Fluka" in flags[0].message and "Senn Chemical" in flags[0].message and flags[0].quote == quote
    low = Flag("low_confidence", "Medium confidence: reagent_suppliers = Fluka ...", quote=quote)
    index = ft.Index([{"full_id": o.full_id, "column": o.column, "value": str(o.value), "source": o.source,
                       "quote": o.quote} for o in obs])
    merged, _ = ft.consolidate([low, flags[0]], {}, index)
    assert len(merged) == 1 and merged[0].kind == "quote_unrelated" and "Medium confidence" in merged[0].message


def test_a_flag_naming_a_set_is_placed_on_that_set():
    """An eder1994 run: "initial BaCl2 = 2.5 mol dm-3 (set 'Ba2+ 2.50 mol dm-3, 87 C') has confidence
    'medium'" had no quote and the source every BaCl2 cell shares, so it was shown on the 1.67 M cells too. The set
    label it names places it."""
    labels = ["Ba2+ 1.67 mol dm-3, 80 C", "Ba2+ 2.50 mol dm-3, 87 C"]
    obs = [{"full_id": f"0010{s}00{i}", "set_id": f"0010{s}", "column": "initial_BaCl2_aq_mM", "value": v,
            "source": "Table 2, Conditions", "quote": q}
           for s, v, q in (("01", "1670.0", "Ba2+ 1.67 mol dm-3 80 °C"), ("02", "2500.0", "Ba2+ 2.50 mol dm-3 87 °C"))
           for i in (1, 2, 3)]
    index = ft.Index(obs, set_labels=labels)
    low = Flag("low_confidence", "initial BaCl2 = 2.5 mol dm-3 (set 'Ba2+ 2.50 mol dm-3, 87 C') has confidence "
                                 "'medium'.", source="Table 2, Conditions")
    cells, precise = ft.located(low, index)
    assert precise and cells == {(f"00100200{i}", "initial_BaCl2_aq_mM") for i in (1, 2, 3)}
    # a label inside a longer one isn't named by it
    assert ft.Index([], set_labels=["Na+ 3.33 M", "Na+ 3.33 M, 81 C"]).sets_named("set 'Na+ 3.33 M, 81 C'") == {"002"}


def test_the_details_show_the_part_about_this_value():
    """A grouped flag lists several values; the panel shows the one about the selected value (its set label, else its
    quote's numbers), with the lead-in and 'Check the paper.'; brackets with '; ' inside stay one item."""
    from parameter_extractor.gui.flagged_values import _about, _split_merged
    msg = ("CaCl2: the quotes for 3 value(s) don't name it -- inferred: Ca2+ 1.67 mol dm-3, 85 C (Ca2+ from CaCl2); "
           "Ca2+ 2.50 mol dm-3, 80 C (row; follows the Ca block); Ba2+ 2.50 mol dm-3, 87 C (layout). Check the paper.")
    text, left = _about(msg, ["Ca2+ 2.50 mol dm-3, 80 C"], [])
    assert left == 2 and text == ("CaCl2: the quotes for 3 value(s) don't name it -- inferred: Ca2+ 2.50 mol dm-3, "
                                  "80 C (row; follows the Ca block). Check the paper.")
    assert _about(msg, [], ["1.67", "85"])[0].count("1.67") == 1             # by the quote's numbers
    assert _about(msg, [], ["9.9"]) == (msg, 0)                               # nothing names it: all of it
    head, merged = _split_merged("A.\nAlso flagged for the same value(s):\n- (low confidence) B.\n- (derived value) C.")
    assert head == "A." and merged == [("low_confidence", "B."), ("derived_value", "C.")]


def test_flag_text_is_laid_out():
    """A grouped flag's message as a lead-in, one value per line and its closing sentences (one
    block of text); quoted values and sentences joined by '; ' stay whole; a value's printed form from its notes."""
    from parameter_extractor.gui.flagged_values import flag_body_html, printed_form
    html = flag_body_html("CaCl2: the quotes for 3 value(s) don't name it -- inferred: Ca2+ 1.67 mol dm-3, 85 C (a; b); "
                          "Ba2+ 2.50 mol dm-3, 87 C (layout). Check the paper.")
    assert html.count("<li>") == 2 and "(a; b)</li>" in html and html.endswith("<p class='tail'>Check the paper.</p>")
    assert html.startswith("<p>CaCl2: the quotes for 3 value(s) don&#x27;t name it -- inferred:</p>")
    moved = flag_body_html("2 value(s) moved to calculated_ columns: set described as calculated -- a_mM -> b_mM; "
                           "c_mM -> d_mM. Rows: 001, 002.")
    assert "<li>a_mM → b_mM</li><li>c_mM → d_mM</li>" in moved and "<p class='tail'>Rows: 001, 002.</p>" in moved
    assert "<li>" not in flag_body_html("col has several values for the same rows: 'C-18(2); C18(2)' (kept together).")
    assert "<li>" not in flag_body_html("x = 1 is NOT stated in the paper (assumed); included because you chose to.")
    ranged = flag_body_html("t_C: 3 value(s) printed as a range (001 = 50:300; 002 = 50:300; 003 = 50:300 ...).")
    assert ranged.count("<li>") == 3 and "50:300 ...</li>" in ranged
    assert flag_body_html("One plain sentence.") == "<p>One plain sentence.</p>"
    assert printed_form(["mM computed by the pipeline from 7e-14 M"]) == (("7e-14 M", "converted to mM"), [])
    assert printed_form(["read from '4 °C'", "unbuffered"]) == (("4 °C", "read as a number"), ["unbuffered"])
    assert printed_form(["range"]) == (None, ["range"])


def test_values_the_app_wrote_say_how():
    """A value the app wrote shows how: a row label's quantity, a formula and its inputs, a sum and
    its parts; source_notes as fields; a derived_value flag titled by what it did; a formula's flag on the column it
    calculates, not its inputs."""
    from types import SimpleNamespace as NS
    from parameter_extractor import flag_targets as ft
    from parameter_extractor.gui.flagged_values import flag_title, how_made, source_note_rows
    label = how_made("row label", "the row plan's label '100 C, 20 min'")
    assert label[0] == "taken from the row's label by the app" and "100 C, 20 min" in label[1][0][1]
    formula = how_made("calculated", "formula is_last = d == series_max(d) with d = 0.3333, e = 2")
    assert formula[1] == [("Formula", "is_last = d == series_max(d)"), ("Inputs", "d = 0.3333<br>e = 2")]
    total = how_made("calculated", "sum of the reported peptide yields: Gly-Gly 0.5 + (Gly)3 0.1 (also detected "
                                   "without an amount, not counted: (Gly)4)")
    assert total[1][0] == ("Added", "Gly-Gly 0.5<br>(Gly)3 0.1") and total[1][1][0] == "Not counted"
    assert how_made("chemistry", "Table 1") is None
    assert source_note_rows("set: glycine 3e-4 M or 1e-9 M; temperature 25 C or 300 C; sample source: ") == \
        [("Set", "glycine 3e-4 M or 1e-9 M<br>temperature 25 C or 300 C")]
    assert source_note_rows("digitized from Fig. 2, point 2; Log % yield")[0][0] == "Source"
    assert flag_title(NS(kind="derived_value", message="4 value(s) taken from the rows' own labels in the row plan "
                                                       "(set 001): ...")) == "Taken from the row's label"
    assert flag_title(NS(kind="derived_value", message="something else")) == "Calculated by the app"
    index = ft.Index([], ["full_id", "is_last_sample", "duration_hr"])
    flag = NS(message="is_last_sample calculated for 29 row(s) by the research area's formula is_last_sample = "
                      "duration_hr == series_max(duration_hr) (1 for the last time point).")
    assert ft._columns(flag, index) == ["is_last_sample"]


def test_values_are_located_on_table_images():
    """table_locate: a cell's value boxed on its table image, from the PDF's text layer -- the
    value itself ('5.6' printed '5.60'), else the numbers of its quote where they occur together (eder1994 Table 2:
    '2.50 mol dm-3 80 °C' and '... 87 °C' both print 2.50); exponents and charges are not numbers."""
    from parameter_extractor.ingestion.table_locate import Word, locate, numbers_in
    assert numbers_in("Ca2+ 2.50 mol dm-3 80 °C") == [2.5, 80.0]
    w = lambda text, x, y: Word(text, (x, y, x + 30, y + 20))          # noqa: E731
    words = [w("2.50", 100, 200), w("mol", 140, 200), w("80", 100, 222), w("2.50", 100, 266), w("87", 100, 288),
             w("5.60", 300, 222), w("80", 600, 500)]
    assert locate(words, "5.6", "245.8 5.60") == ([(300, 222, 330, 242)], "the value")
    boxes, how = locate(words, "2500.0", "2.50 mol dm-3 80 °C")
    assert how == "the numbers of its quote" and set(boxes) == {(100, 222, 130, 242), (100, 200, 130, 220)}
    boxes, _ = locate(words, "2500.0", "2.50 mol dm-3 87 °C")
    assert set(boxes) == {(100, 288, 130, 308), (100, 266, 130, 286)}
    assert locate(words, "7.1", "7.1") == ([], "")


def test_table_crops_save_their_place_and_older_ones_are_found():
    """New runs save each crop's place on its page (crop_px); for older runs it's found by matching the crop."""
    if not _have_inputs():
        return
    import pypdfium2 as pdfium
    from PIL import Image
    from parameter_extractor.ingestion import table_locate as tl
    from parameter_extractor.ingestion.pdf_parser import render_offset
    with tempfile.TemporaryDirectory() as tmp:
        with patch.object(api_client, "_send", _replay_send):
            result = run_pipeline(PDF, _config(Path(tmp)))
        entry = next(t for t in result.tables if t.get("crop_px"))
        doc = pdfium.PdfDocument(str(PDF))
        page = doc[entry["page_no"] - 1]
        found = tl._find_crop(page, entry, render_offset(page), entry["scale"], Image.open(entry["image"]))
        doc.close()
        assert list(found) == entry["crop_px"][:2]
        words = tl.TableWords(PDF, entry)
        assert not words.problem and len(words.words) > 20


def test_the_flagged_values_window():
    if not _have_inputs():
        return
    from PySide6.QtCore import QCoreApplication, Qt
    from PySide6.QtWidgets import QApplication
    QCoreApplication.setOrganizationName("ParameterExtractorTests")
    app = QApplication.instance() or QApplication([])
    from parameter_extractor.gui import flagged_values
    from parameter_extractor.gui.flagged_values import FlaggedValuesWindow
    with tempfile.TemporaryDirectory() as tmp:
        with patch.object(api_client, "_send", _replay_send):
            result = run_pipeline(PDF, _config(Path(tmp)))
        opened = run_folder.load_result(result.run_dir)
        changes = []
        w = FlaggedValuesWindow(opened, on_changed=lambda: changes.append(1))
        t = w.table
        cols = [t.horizontalHeaderItem(c).text() for c in range(t.columnCount())]
        assert cols[:3] == ["full_id", "set_id", "sample_id"]
        flagged_rows = {fid for fid, _ in w.cell_flags}
        assert t.rowCount() == len(flagged_rows) and t.rowCount() < len(result.rows)  # only rows with a flagged value
        assert w.everywhere                                       # e.g. total_sampled_peptides_yield on every row
        r, c = next((r, c) for r in range(t.rowCount()) for c in range(t.columnCount())
                    if w._cell_of(r, c) in w.cell_flags)
        assert t.item(r, c).background().color().name() == "#ff9646"
        t.setCurrentCell(r, c)
        app.processEvents()
        text = w.details.toPlainText()
        assert w.flag_list.count() >= 1 and "This value" in text
        flag0 = w.flag_list.item(0).data(Qt.ItemDataRole.UserRole)[0]
        from parameter_extractor.gui.flagged_values import kind_label
        assert w.flag_list.item(0).text().startswith(kind_label(flag0.kind))
        assert text.startswith("This value") and kind_label(flag0.kind) in text      # the value first, then its flags
        if w.image_caption.text():                                 # a table, figure or page image where there is one
            assert "Table" in w.image_caption.text() or "page" in w.image_caption.text()
        item = w.flag_list.item(0)
        key = item.data(Qt.ItemDataRole.UserRole)[1]
        item.setCheckState(Qt.CheckState.Checked)                  # ticked here = ticked in Things to check
        assert key in corr.load_checked(result.run_dir) and changes      # (the list is rebuilt after a tick)
        assert cols[-1] == "source_notes"                          # always last: what the row is
        assert not w.everywhere_list.isVisible() and w.everywhere_row.isVisibleTo(w)   # collapsed by default
        # the image zooms
        if w.image_path:
            w.set_zoom(1.0)
            first = w.image.pixmap().deviceIndependentSize().width()
            w.zoom_by(1)
            assert w.current_zoom() > 1.0 and w.image.pixmap().deviceIndependentSize().width() > first
            w.set_zoom(None)
            assert "fit width" in w.zoom_label.text()
        # Review all: the every-row flags' values in the table; selecting one of them selects its values
        before_rows = t.rowCount()
        w.review_all_btn.setChecked(True)
        assert w.review_all_btn.text() == "Remove their columns from the table"
        assert t.rowCount() >= before_rows and t.rowCount() == len({fid for fid, _ in w.cell_flags})
        w.everywhere_toggle.setChecked(True)
        w.everywhere_list.setCurrentRow(0)
        _flag, _key, _cols, every_cells = w.everywhere[0]
        selected = {(fid, col) for fid, col, _v in w.selected_cells()}
        assert selected == {c for c in every_cells if c[1] not in corr.FIXED_COLUMNS}
        # several values changed at once (a bad value for any column changes nothing)
        cells = [(row["full_id"], "initial_temperature_C", row["initial_temperature_C"]) for row in w.rows[:3]]
        assert w.change_cells(cells, "not a number") and not corr.load(result.run_dir)
        assert not w.change_cells(cells, "2.5", note="checked in Table 1")
        saved = corr.load(result.run_dir)
        assert all(saved[(fid, col)].value == "2.5" and saved[(fid, col)].note == "checked in Table 1"
                   for fid, col, _v in cells)
        w.revert_cells(cells)
        assert not corr.load(result.run_dir)
        w.review_all_btn.setChecked(False)
        assert t.rowCount() == before_rows
        r, c = next((r, c) for r in range(t.rowCount()) for c in range(t.columnCount())
                    if w._cell_of(r, c) in w.cell_flags)
        # a value read from a saved table is boxed on its image (selected or hovered)
        located = next(((fid, col) for (fid, col), o in w.cell_info.items() if w._saved_table(o.get("source", ""))
                        and col.endswith("%yield")), None)
        if located:                                   # (the selected value alone decides; hovering does nothing)
            w._cell, w._flag = located, None
            w._refresh_place()
            assert w._boxes and "boxed where the table" in w.image_caption.text()
            assert not w.table.hasMouseTracking()
        # correcting a flagged value from here
        full_id, column = w._cell_of(r, c)
        if column not in corr.FIXED_COLUMNS and "_mM" in column:
            t.item(r, c).setText("1.5")
            app.processEvents()
            assert corr.load(result.run_dir)[(full_id, column)].value == "1.5"
        # Mark all flags checked: every flag of the window ticked (after asking), the button then off
        assert w.review_all_btn.text() == "Add their columns to the table" and w.mark_all_btn.isEnabled()
        with patch.object(flagged_values.QMessageBox, "question",
                          lambda *a, **k: flagged_values.QMessageBox.StandardButton.No):
            assert w.mark_all_checked() == 0                                 # declined: nothing ticked
        with patch.object(flagged_values.QMessageBox, "question",
                          lambda *a, **k: flagged_values.QMessageBox.StandardButton.Yes):
            n = w.mark_all_checked()
        assert n > 0 and w.all_flag_keys() <= corr.load_checked(result.run_dir) and not w.mark_all_btn.isEnabled()
        assert not any(w._open(c) for c in w.cell_flags)
        w.close()
        app.processEvents()


def test_opened_from_things_to_check():
    """The way a user opens it: the button on Things to check (MainWindow.review_flagged_values), and the main tabs
    refreshed after a tick made in the window."""
    if not _have_inputs():
        return
    from PySide6.QtCore import QCoreApplication, QSettings, Qt
    from PySide6.QtWidgets import QApplication
    QCoreApplication.setOrganizationName("ParameterExtractorTests")
    app = QApplication.instance() or QApplication([])
    from parameter_extractor.gui import flagged_values, main_window
    with tempfile.TemporaryDirectory() as tmp:
        with patch.object(api_client, "_send", _replay_send):
            result = run_pipeline(PDF, _config(Path(tmp)))
        QSettings().clear()
        w = main_window.MainWindow()
        w.registry_path = Path(tmp) / "registry.json"
        w.show_result(result)
        total = len([c for _g, c in w._flag_entries()])
        ticked = lambda: sum(c.checkState(0) == Qt.CheckState.Checked for _g, c in w._flag_entries())

        def use(window):                    # stands in for the user: tick the first flag of the first flagged value
            r, c = next((r, c) for r in range(window.table.rowCount()) for c in range(window.table.columnCount())
                        if window._cell_of(r, c) in window.cell_flags)
            window.table.setCurrentCell(r, c)
            window.flag_list.item(0).setCheckState(Qt.CheckState.Checked)
            return 0
        with patch.object(flagged_values.FlaggedValuesWindow, "exec", use):
            assert w.review_flagged_btn.isEnabled()
            w.review_flagged_btn.click()
        app.processEvents()
        assert ticked() == 1 and len([c for _g, c in w._flag_entries()]) == total   # the tick reached the tab
        check = [c for _g, c in w._flag_entries() if w._entry_tier(c) == "check"]
        left = sum(c.checkState(0) != Qt.CheckState.Checked for c in check)
        assert w.tabs.tabText(w.tabs.indexOf(w._flags_page)) == (
            f"Things to check ({left} of {len(check)} left)" if left < len(check) else f"Things to check ({len(check)})")
        w.close()
        app.processEvents()


def test_one_value_at_a_time_from_the_keyboard():
    """Review one by one: the values to check first; Enter checks the value's open flags on all their values and
    moves on, D checks / unchecks one value alone (kept through Enter), → skips, ← goes back, E edits the cell; the
    bar says where the review is."""
    if not _have_inputs():
        return
    from PySide6.QtCore import QCoreApplication, QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QAbstractItemView, QApplication
    QCoreApplication.setOrganizationName("ParameterExtractorTests")
    app = QApplication.instance() or QApplication([])
    from parameter_extractor import flag_review
    from parameter_extractor.gui.flagged_values import FlaggedValuesWindow
    with tempfile.TemporaryDirectory() as tmp:
        with patch.object(api_client, "_send", _replay_send):
            result = run_pipeline(PDF, _config(Path(tmp)))
        opened = run_folder.load_result(result.run_dir)
        w = FlaggedValuesWindow(opened, one_by_one=True)
        t = w.table

        def press(key, text=""):
            QApplication.sendEvent(t, QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier, text))
            app.processEvents()
        order = w.review_order()
        assert len(order) >= 2 and w.step_bar.isVisibleTo(w) and w._cell == order[0]
        rank = {tier: n for n, (tier, _l) in enumerate(flag_review.TIERS)}
        tiers = [min(rank[flag_review.tier(f)] for f, k in w.cell_flags[c] if k not in w.checked) for c in order]
        assert tiers == sorted(tiers)                                     # the things to check first
        assert w.step_head.text().startswith(f"<b>1</b> of {len(order)} to go")
        assert w.step_flag.text() and "checked and next" not in w.step_label.text()      # the keys are on the buttons
        press(Qt.Key.Key_Right)                                           # skip
        assert w._cell == order[1] and not w.checked
        press(Qt.Key.Key_Left)                                            # back
        assert w._cell == order[0]
        first = order[0]
        mine = {k for _f, k in w.cell_flags[first]}
        sharing = [c for c in order[1:] if {k for _f, k in w.cell_flags[c]} & mine]
        assert (f"also checks {len(sharing)} other value" in w.step_also.text()) == bool(sharing)   # said before ⏎
        # D: one value alone -- checked, then kept open; a value kept open stays open through ⏎
        target = sharing[0] if sharing else first
        w._go(target)
        press(Qt.Key.Key_D, "d")
        assert not w._open(target) and all(w._open(c) for c in order if c != target)
        assert w.value_btn.text() == "Mark value as unchecked (D)"
        press(Qt.Key.Key_D, "d")
        assert w._open(target) and w.value_btn.text() == "Mark value as checked (D)"
        w._go(first)
        if sharing:
            assert (f"also checks {len(sharing) - 1} other value" in w.step_also.text()) == (len(sharing) > 1)
        press(Qt.Key.Key_Return)                                          # checked, next
        if sharing:
            assert w._open(target)                                        # its own mark kept it open
            assert corr.value_mark(next(iter({k for _f, k in w.cell_flags[target]} & mine)), *target, False) \
                in corr.load_checked(result.run_dir)
        left = w.review_order()          # a flag about several values is checked for all of them at once
        assert not w._open(first) and {k for _f, k in w.cell_flags[first]} <= corr.load_checked(result.run_dir)
        assert len(left) < len(order) and set(left) < set(order) and (target in left or target == first)
        if left:
            assert w._cell == left[0] and w._cell != first, (first, w._cell)
        else:
            assert "Every flagged value is checked" in w.step_head.text()
            press(Qt.Key.Key_Left)                                        # back to the value just checked
            assert w._cell == first
        press(Qt.Key.Key_E, "e")                                          # correct: the cell is edited
        assert t.state() == QAbstractItemView.State.EditingState
        w.close()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("All flagged-value tests passed.")
