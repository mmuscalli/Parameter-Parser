"""File > Review a run's unread figures… and the link at the end of a queue that read its figures automatically
: the figures a finished run or queue didn't digitize (unread_figures.py), paper by paper in the
usual figure review -- each with why automatic reading left it out and its saved suggestions in the editor. The
figures digitized there are saved outside the earlier folders and the run (or queue) is rebuilt with them: its
answers reused, nothing asked of the model, a new folder.

`review(main, folder)` returns the folder of figures read by hand (RunConfig.added_figures) when any were, else None;
the main window starts the rebuild.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtWidgets import QCheckBox, QMessageBox

from parameter_extractor import unread_figures

NO_SUGGESTIONS = ("No suggestions were saved for this figure (the run didn't ask for them: its caption named a "
                  "picture, or figures weren't read automatically). Calibrate the axes and click the points by hand.")


def _columns(run_dir: Path, registry_path) -> list:
    """The columns the digitizer offers for that run: its data pack's (as the run had them) and the remembered ones."""
    from parameter_extractor import packs
    from parameter_extractor.registry import VariableRegistry
    from parameter_extractor.resume import saved_settings
    pack = packs.available().get(saved_settings(run_dir).get("pack", "")) or packs.current()
    return list(dict.fromkeys(pack.vocab["all_columns"] + VariableRegistry(registry_path).known_columns()))


def _plans(unread) -> "callable":
    plans = {u.figure.figure_id: u.plan for u in unread}

    def plan_for(fig):
        from parameter_extractor.errors import PipelineError
        plan = plans.get(fig.figure_id)
        if plan is None:
            raise PipelineError(NO_SUGGESTIONS)
        return plan
    return plan_for


def review(main, folder: Path) -> Optional[Path]:
    from parameter_extractor.errors import PipelineError
    from parameter_extractor.gui import figure_dialog
    title = "Review unread figures"
    try:
        unread = unread_figures.in_folder(folder)
    except PipelineError as e:
        QMessageBox.warning(main, title, str(e))
        return None
    if not unread:
        QMessageBox.information(main, title, f"{Path(folder).name}: every figure found in its papers was digitized "
                                             f"(or none was found, or it isn't a finished run's folder).")
        return None
    pictures = sum(u.picture for u in unread)
    plots = len(unread) - pictures
    papers = list(dict.fromkeys(u.run_dir for u in unread))
    box = QMessageBox(QMessageBox.Icon.Question, title,
                      f"{plots} figure(s) of {len(papers)} paper(s) weren't digitized"
                      + (f", and {pictures} more were taken for pictures (schemes, spectra, apparatus...)"
                         if pictures else "") + ".", parent=main)
    box.setInformativeText("They're shown paper by paper, plots first, with why each wasn't read automatically. "
                           "Choose the ones to digitize; they open in the digitizer with the run's suggestions. "
                           "Then the dataset is rebuilt with them in a new folder -- the run's answers reused, "
                           "nothing sent, no cost. Closing a paper's window moves on to the next paper.")
    with_pictures = QCheckBox(f"Include the {pictures} figure(s) taken for pictures")
    if pictures:
        box.setCheckBox(with_pictures)
    start = box.addButton("Review them", QMessageBox.ButtonRole.AcceptRole)
    box.addButton(QMessageBox.StandardButton.Cancel)
    box.exec()
    if box.clickedButton() is not start:
        return None
    if not with_pictures.isChecked():
        unread = [u for u in unread if not u.picture]
        papers = list(dict.fromkeys(u.run_dir for u in unread))
    added, n_added, problems = unread_figures.new_folder(), 0, []
    for i, run_dir in enumerate(papers):
        mine = [u for u in unread if u.run_dir == run_dir]
        try:
            figures = [unread_figures.with_images(u, added / run_dir.name / "images") for u in mine]
        except PipelineError as e:
            problems.append(str(e))
            continue
        bridge = figure_dialog.PlanBridge(_plans(mine), parent=main)
        dialog = figure_dialog.FigureReviewDialog(figures, _columns(run_dir, main.registry_path), plan_bridge=bridge,
                                                  parent=main, notes={u.figure.figure_id: u.reason for u in mine})
        dialog.setWindowTitle(f"Unread figures -- {mine[0].paper} (paper {i + 1} of {len(papers)})")
        dialog.set_background_status(f"{len(mine)} figure(s) not digitized in this paper")
        figure_dialog.save_as_you_go(dialog, added / run_dir.name)       # where unread_figures.save puts them
        closed = dialog.exec() != dialog.DialogCode.Accepted
        if dialog.digitized:
            unread_figures.save(dialog.digitized, run_dir, added)
            n_added += len(dialog.digitized)
        if closed and i + 1 < len(papers):
            more = QMessageBox.question(main, title, f"Go on to the next paper ({len(papers) - i - 1} left)?"
                                        + (f" The {n_added} figure(s) digitized so far are kept." if n_added else ""))
            if more != QMessageBox.StandardButton.Yes:
                break
    if problems:
        QMessageBox.warning(main, title, "Some papers' figures couldn't be shown:\n\n" + "\n".join(problems))
    if not n_added:
        main.status.setText("No figures digitized: nothing to rebuild.")
        return None
    return added
