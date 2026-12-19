"""File > Review a run's unread figures… and the link at the end of a queue that read its figures automatically
: the figures a finished run or queue didn't digitize (unread_figures.py), every paper's in ONE figure review --
choose or skip them paper after paper (pausable: Back to the overview / Choose the rest), then digitize the chosen
ones from the overview, grouped by paper -- each with why automatic reading left it out and its saved suggestions in
the editor. Figures of different papers share ids ('Fig. 1'), so the review tells them apart by paper folder and id
(`key_of`). The figures digitized there are saved outside the earlier folders, each as it is saved, and the run (or
queue) is rebuilt with them: its answers reused, nothing asked of the model, a new folder.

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


def key_of(u) -> str:
    """What tells a figure apart among several papers' (their ids repeat): its run folder and its id."""
    return f"{u.run_dir}/{u.figure.figure_id}"


def _plans(unread, key=None) -> "callable":
    """The saved suggestions of each figure (`key`: figure -> its key, default its id)."""
    plans = {key_of(u): u.plan for u in unread} if key else {u.figure.figure_id: u.plan for u in unread}

    def plan_for(fig):
        from parameter_extractor.errors import PipelineError
        plan = plans.get(key(fig) if key else fig.figure_id)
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
    box.setInformativeText("Choose the ones to digitize or skip, paper after paper, plots first, with why each "
                           "wasn't read automatically; 'Back to the overview' digitizes the ones chosen so far. "
                           "Then the dataset is rebuilt with them in a new folder -- the run's answers reused, "
                           "nothing sent, no cost.")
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
    added, problems = unread_figures.new_folder(), []
    figures, owner, keyed = [], {}, []        # owner: id(figure shown) -> its UnreadFigure
    for run_dir in papers:
        for u in (u for u in unread if u.run_dir == run_dir):
            try:
                fig = unread_figures.with_images(u, added / run_dir.name / "images")
            except PipelineError as e:
                problems.append(str(e))
                break                             # its PDF is gone: the paper's other figures too
            figures.append(fig)
            owner[id(fig)] = u
            keyed.append(u)
    if not figures:
        QMessageBox.warning(main, title, "The figures couldn't be shown:\n\n" + "\n".join(problems))
        return None

    def key(fig) -> str:
        return key_of(owner[id(fig)])
    shown = list(dict.fromkeys(u.run_dir for u in keyed))
    names = {key_of(u): (f"Paper {shown.index(u.run_dir) + 1} of {len(shown)} · {u.paper}" if len(shown) > 1
                         else u.paper) for u in keyed}
    columns = list(dict.fromkeys(c for run_dir in shown for c in _columns(run_dir, main.registry_path)))
    bridge = figure_dialog.PlanBridge(_plans(keyed, key), parent=main)
    dialog = figure_dialog.FigureReviewDialog(figures, columns, plan_bridge=bridge, parent=main,
                                              notes={key_of(u): u.reason for u in keyed}, key=key, papers=names)
    dialog.setWindowTitle("Unread figures -- " + (keyed[0].paper if len(shown) == 1 else f"{len(shown)} papers"))
    dialog.set_background_status(f"{len(figures)} figure(s) not digitized in {len(shown)} paper(s)")

    def write(k: str, fig) -> None:               # each figure as it is saved, where unread_figures.save puts it
        try:
            unread_figures.save([fig], owner_dir(k), added)
        except Exception as e:                    # never in the way of the review; saved again at the end
            from parameter_extractor.gui.error_log import record
            record(f"Couldn't save {getattr(fig, 'figure_id', 'a figure')} as it was digitized: {e}")
    by_key = {key_of(u): u.run_dir for u in keyed}

    def owner_dir(k: str) -> Path:
        return by_key[k]
    dialog.figure_saved_as.connect(write)
    dialog.exec()
    saved = dialog.saved_items()
    for k, fig in saved:
        unread_figures.save([fig], owner_dir(k), added)
    if problems:
        QMessageBox.warning(main, title, "Some papers' figures couldn't be shown:\n\n" + "\n".join(problems))
    if not saved:
        main.status.setText("No figures digitized: nothing to rebuild.")
        return None
    return added
