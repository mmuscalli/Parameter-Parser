"""
The papers step's From Zotero…: papers chosen from the user's Zotero library (zotero.py; set up in Settings > Zotero).
A library, its collections as a tree, the papers of the one chosen (or a search) with a tick each; Add brings their
PDFs into the paper list -- Zotero's own files on this computer, or downloaded from zotero.org once -- and a paper
without a PDF by its arXiv ID or DOI when it has one. This window changes nothing in the library. Requests run on
a background thread; the window stays usable. Papers a run has tagged in Zotero (gui/zotero_tagging.py) show it
in the Read column, and their RUMMAGED data files in the Data column. "Attach data" ticks, per paper, which
papers get their data attached in Zotero after the run (`attach`; the last choice of the box under the list is
the default for papers not ticked by hand).
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Dict, List, Optional

from PySide6.QtCore import QSettings, Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QPushButton, QSplitter, QTableWidget, QTableWidgetItem, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from parameter_extractor import zotero as zt
from parameter_extractor.gui.widgets import fit_to_screen, mute, style_rows

KEY_ROLE = Qt.ItemDataRole.UserRole + 1
ATTACH_COL = 6                             # the 'Attach data' column
ALL = ""                                   # the collection tree's "All papers"


def _papers(n: int) -> str:
    return f"{n} paper" if n == 1 else f"{n} papers"


class ZoteroDialog(QDialog):
    _done = Signal(int, str, object, str)  # (request number, what, result, error): from the worker thread
    _progress = Signal(int, str)

    def __init__(self, conn: zt.Connection, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Add papers from Zotero")
        fit_to_screen(self, 1200, 760)
        self.conn = conn
        self.libraries: List[zt.Library] = []
        self.shown: List[zt.Item] = []
        self.found: List[zt.Item] = []     # the collection's papers (shown: those not hidden)
        self.chosen: list = []             # what Add returns: PDF paths and PaperRefs
        self.problems: List[str] = []      # papers that couldn't be added, and why
        self.origins: dict = {}            # each added paper (as listed) -> (library, item key, file-name stem)
        self.attach: set = set()           # the added papers (as listed) whose data a run attaches in Zotero
        self._attach_all = QSettings().value("zotero/attach", False, type=bool)
        self._attach: Dict[str, bool] = {}        # item key -> attach its data (ticked by hand), across collections
        self._ticked: Dict[str, zt.Item] = {}     # item key -> item, kept across collections and searches
        self._request = 0
        self._pending = 0                  # requests not answered yet
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="zotero")
        self._done.connect(self._on_done)
        self._progress.connect(lambda n, text: self.status.setText(text) if n == self._request else None)

        v = QVBoxLayout(self)
        v.setSpacing(10)
        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(QLabel("Library:"))
        self.library_combo = QComboBox()
        self.library_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.library_combo.setMinimumContentsLength(14)
        self.library_combo.currentIndexChanged.connect(lambda _i: self._load_collections())
        top.addWidget(self.library_combo)
        top.addSpacing(16)
        self.search = QLineEdit(placeholderText="Search the chosen collection: title, author or year, then Enter")
        self.search.setClearButtonEnabled(True)
        self.search.returnPressed.connect(self._load_items)
        top.addWidget(self.search, 1)
        v.addLayout(top)

        split = QSplitter()
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.currentItemChanged.connect(lambda item, _old: self._load_items() if item is not None else None)
        split.addWidget(self.tree)
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["Paper", "Authors", "Year", "PDF", "Read", "Data", "Attach data"])
        self.table.horizontalHeaderItem(ATTACH_COL).setToolTip(
            "Tick to attach the paper's data to its Zotero entry after the run: a CSV named RUMMAGED_<author>"
            "<year>_<data pack>: the paper's rows, without the columns it has no value in (the results folder "
            "keeps every column). A file of the same name is replaced. On this computer Zotero asks first (Always Allow); zotero.org files count "
            "toward your storage.")
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for c in (1, 2, 3, 4, 5, 6):
            h.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        style_rows(self.table)
        self.table.itemChanged.connect(self._on_tick)
        rv.addWidget(self.table, 1)
        row = QHBoxLayout()
        self.tick_pdfs_btn = QPushButton("Tick those with a PDF", clicked=self.tick_with_pdf)
        self.untick_btn = QPushButton("Untick all", clicked=self.untick_all)
        self.hide_read_box = QCheckBox("Hide papers already extracted")
        self.hide_read_box.setToolTip(f"Papers tagged '{zt.TAG_DONE}' in Zotero: an earlier run read them.")
        self.hide_read_box.toggled.connect(lambda _on: self._got_items(self.found))
        self.attach_all_box = QCheckBox("Attach data to every paper")
        self.attach_all_box.setToolTip("Ticks (or unticks) Attach data for every paper; also the choice for papers "
                                       "shown later. Remembered for the next time.")
        self.attach_all_box.setChecked(self._attach_all)
        self.attach_all_box.clicked.connect(self._set_attach_all)
        row.addWidget(self.tick_pdfs_btn)
        row.addWidget(self.untick_btn)
        row.addStretch(1)
        row.addWidget(self.attach_all_box)
        row.addSpacing(12)
        row.addWidget(self.hide_read_box)
        rv.addLayout(row)
        split.addWidget(right)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 3)
        split.setSizes([280, 900])
        v.addWidget(split, 1)

        bottom = QHBoxLayout()
        self.status = QLabel()
        mute(self.status)
        bottom.addWidget(self.status, 1)
        self.cancel_btn = QPushButton("Cancel", clicked=self.reject)
        self.add_btn = QPushButton("Add", clicked=self._add)
        self.add_btn.setDefault(True)
        self.add_btn.setMinimumWidth(self.add_btn.fontMetrics().horizontalAdvance("Add 8888 papers") + 32)
        bottom.addWidget(self.cancel_btn)
        bottom.addWidget(self.add_btn)
        v.addLayout(bottom)
        self._update_add()
        self._run("libraries", lambda: zt.libraries(self.conn), "Reading your Zotero libraries…")

    # ---- background requests -------------------------------------------------------------------------------------
    def _run(self, what: str, fn, text: str) -> None:
        self._request += 1
        n = self._request
        self.status.setText(text)
        self._pending += 1

        def work():
            try:
                result, error = fn(), ""
            except zt.ZoteroError as e:
                result, error = None, str(e)
            except Exception as e:             # noqa: BLE001 -- said in the window, never a crash
                result, error = None, f"{type(e).__name__}: {e}"
            self._done.emit(n, what, result, error)
        self._pool.submit(work)

    def _on_done(self, n: int, what: str, result, error: str) -> None:
        self._pending -= 1
        if n != self._request:              # an older request (another collection was chosen since)
            return
        if error:
            self.status.setText(error)
            if what == "pdfs":
                self.add_btn.setEnabled(True)
            return
        getattr(self, f"_got_{what}")(result)

    def wait(self, timeout: float = 30) -> None:
        """Until the requests asked so far are answered (tests)."""
        import time
        from PySide6.QtWidgets import QApplication
        end = time.time() + timeout
        while time.time() < end:
            QApplication.processEvents()
            if not self._pending:
                return
            time.sleep(0.02)

    # ---- libraries, collections, papers ------------------------------------------------------------------------------
    def _got_libraries(self, libs: List[zt.Library]) -> None:
        self.libraries = libs
        self.library_combo.blockSignals(True)
        self.library_combo.clear()
        for lib in libs:
            self.library_combo.addItem(lib.name)
        self.library_combo.blockSignals(False)
        self._load_collections()

    def library(self) -> Optional[zt.Library]:
        i = self.library_combo.currentIndex()
        return self.libraries[i] if 0 <= i < len(self.libraries) else None

    def _load_collections(self) -> None:
        lib = self.library()
        if lib is not None:
            self._run("collections", lambda: zt.collections(self.conn, lib), f"Reading {lib.name}'s collections…")

    def _got_collections(self, cols: List[zt.Collection]) -> None:
        self.tree.blockSignals(True)
        self.tree.clear()
        top = QTreeWidgetItem(["All papers"])
        top.setData(0, KEY_ROLE, ALL)
        self.tree.addTopLevelItem(top)
        children = zt.tree(cols)

        def add(parent_item, parent_key):
            for c in children.get(parent_key, []):
                item = QTreeWidgetItem([c.name])
                item.setData(0, KEY_ROLE, c.key)
                (parent_item.addChild(item) if parent_item is not None else self.tree.addTopLevelItem(item))
                add(item, c.key)
        add(None, "")
        self.tree.setCurrentItem(top)          # signals still blocked: read once, below
        self.tree.blockSignals(False)
        self._load_items()

    def collection(self) -> str:
        item = self.tree.currentItem()
        return item.data(0, KEY_ROLE) if item is not None else ALL

    def _load_items(self) -> None:
        lib = self.library()
        if lib is None:
            return
        col, query = self.collection(), self.search.text().strip()
        n = self._request + 1

        once = " (read whole once; later only what changed)" if self.conn.mode == "web" else ""

        def progress(got, total):
            self._progress.emit(n, f"Reading the papers… {got} of {total}" + (once if got < total else ""))
        def load():
            found = zt.items(self.conn, lib, col, query, progress)
            try:
                files = zt.data_files(self.conn, lib)
            except zt.ZoteroError:
                files = {}                     # the papers still shown
            for it in found:
                it.data_files = files.get(it.key, [])
            return found
        self._run("items", load, "Reading the papers…")

    def _got_items(self, found: List[zt.Item]) -> None:
        self.found = found
        hidden = 0
        if self.hide_read_box.isChecked():
            kept = [i for i in found if zt.TAG_DONE not in i.tags]
            hidden, found = len(found) - len(kept), kept
        self.shown = found
        t = self.table
        t.blockSignals(True)
        t.setUpdatesEnabled(False)
        # columns sized to their contents re-measure every row each time a cell changes: fixed while filling
        h = t.horizontalHeader()
        modes = [h.sectionResizeMode(c) for c in range(t.columnCount())]
        for c in range(t.columnCount()):
            h.setSectionResizeMode(c, QHeaderView.ResizeMode.Fixed)
        t.setRowCount(0)                       # cleared first: replacing cells one by one is far slower
        t.setRowCount(len(found))
        for r, it in enumerate(found):
            title = QTableWidgetItem(it.title)
            title.setFlags(title.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            title.setCheckState(Qt.CheckState.Checked if it.key in self._ticked else Qt.CheckState.Unchecked)
            title.setData(KEY_ROLE, it.key)
            title.setToolTip("\n".join(x for x in (it.title, it.journal, it.doi and f"DOI {it.doi}",
                                                   it.arxiv and f"arXiv {it.arxiv}") if x))
            pdf = "PDF" if it.pdf_key else (f"arXiv {it.arxiv}" if it.arxiv else "DOI" if it.doi else "—")
            read = "Extracted" if zt.TAG_DONE in it.tags else "Failed" if zt.TAG_FAILED in it.tags else ""
            data = QTableWidgetItem(f"{len(it.data_files)} file{'s' if len(it.data_files) > 1 else ''}"
                                    if it.data_files else "")
            if it.data_files:
                data.setToolTip("RUMMAGED data files attached in Zotero:\n" + "\n".join(it.data_files))
            attach = QTableWidgetItem()
            attach.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            attach.setCheckState(Qt.CheckState.Checked if self.attaches(it.key) else Qt.CheckState.Unchecked)
            attach.setData(KEY_ROLE, it.key)
            attach.setToolTip("Attach this paper's data to it in Zotero after the run.")
            cells = [title, QTableWidgetItem(it.authors), QTableWidgetItem(it.year), QTableWidgetItem(pdf),
                     QTableWidgetItem(read), data, attach]
            others = [t for t in it.tags if t.startswith("RUMMAGED: ") and t not in (zt.TAG_DONE, zt.TAG_FAILED)]
            if read:
                cells[4].setToolTip(f"Tagged in Zotero by an earlier run: {', '.join([read.lower()] + others)}.")
            if not it.pdf_key:
                cells[3].setToolTip("No PDF in Zotero: added by its identifier (read from arXiv), when it has one."
                                    if it.identifier else "No PDF and no arXiv ID or DOI: it can't be added.")
            for c, cell in enumerate(cells):
                t.setItem(r, c, cell)
        for c, mode in enumerate(modes):
            h.setSectionResizeMode(c, mode)
        t.setUpdatesEnabled(True)
        t.blockSignals(False)
        with_pdf = sum(bool(i.pdf_key) for i in found)
        self.status.setText((f"{_papers(len(found))}, {with_pdf} with a PDF." if found else
                             "No papers here." if not self.search.text().strip() else "No papers match the search.")
                            + (f" {_papers(hidden)} already extracted hidden." if hidden else ""))
        self._update_add()

    # ---- choosing ------------------------------------------------------------------------------------------------------
    def attaches(self, key: str) -> bool:
        """Whether a paper's data is attached after the run: ticked by hand, else the box's choice."""
        return self._attach.get(key, self._attach_all)

    def _set_attach_all(self, on: bool) -> None:
        self._attach_all = on
        self._attach.clear()
        QSettings().setValue("zotero/attach", on)
        self.table.blockSignals(True)
        for r in range(self.table.rowCount()):
            self.table.item(r, ATTACH_COL).setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
        self.table.blockSignals(False)

    def _on_tick(self, cell: QTableWidgetItem) -> None:
        if cell.column() == ATTACH_COL:
            self._attach[cell.data(KEY_ROLE)] = cell.checkState() == Qt.CheckState.Checked
            return
        if cell.column() != 0:
            return
        it = next((i for i in self.shown if i.key == cell.data(KEY_ROLE)), None)
        if it is None:
            return
        if cell.checkState() == Qt.CheckState.Checked:
            self._ticked[it.key] = it
        else:
            self._ticked.pop(it.key, None)
        self._update_add()

    def _set_ticks(self, test) -> None:
        for r in range(self.table.rowCount()):
            cell = self.table.item(r, 0)
            it = next((i for i in self.shown if i.key == cell.data(KEY_ROLE)), None)
            if it is not None:
                cell.setCheckState(Qt.CheckState.Checked if test(it) else Qt.CheckState.Unchecked)

    def tick_with_pdf(self) -> None:
        self._set_ticks(lambda it: bool(it.pdf_key) or it.key in self._ticked)

    def untick_all(self) -> None:
        self._set_ticks(lambda it: False)
        self._ticked.clear()
        self._update_add()

    def ticked(self) -> List[zt.Item]:
        return list(self._ticked.values())

    def _update_add(self) -> None:
        n = len(self._ticked)
        self.add_btn.setText(f"Add {_papers(n)}" if n else "Add")
        self.add_btn.setEnabled(bool(n))

    # ---- adding --------------------------------------------------------------------------------------------------------
    def _add(self) -> None:
        lib, chosen = self.library(), self.ticked()
        if lib is None or not chosen:
            return
        self.add_btn.setEnabled(False)
        n = self._request + 1

        def fetch():
            from parameter_extractor.ingestion.arxiv_source import PaperRef
            out, problems, origins, attach = [], [], {}, set()
            for k, it in enumerate(chosen, start=1):
                self._progress.emit(n, f"Getting the PDFs… {k} of {len(chosen)}")
                label = " ".join(x for x in (it.authors, it.year) if x)
                if it.pdf_key:
                    try:
                        out.append(zt.pdf(self.conn, lib, it, zt.cache_dir()))
                        origins[str(out[-1])] = (lib, it.key, zt.paper_stem(it))
                        if self.attaches(it.key):
                            attach.add(str(out[-1]))
                        continue
                    except zt.ZoteroError as e:
                        if not it.identifier:
                            problems.append(str(e))
                            continue
                if it.identifier:
                    out.append(PaperRef(it.identifier, label))
                    origins[str(out[-1])] = (lib, it.key, zt.paper_stem(it))
                    if self.attaches(it.key):
                        attach.add(str(out[-1]))
                else:
                    problems.append(f"'{it.title[:60]}': no PDF in Zotero, and no arXiv ID or DOI to read it by.")
            return out, problems, origins, attach
        self._run("pdfs", fetch, "Getting the PDFs…")

    def _got_pdfs(self, result) -> None:
        self.chosen, self.problems, self.origins, self.attach = result
        self.accept()

    def done(self, r: int) -> None:
        self._request += 1                    # answers still on their way are dropped
        self._pool.shutdown(wait=False, cancel_futures=True)
        super().done(r)
