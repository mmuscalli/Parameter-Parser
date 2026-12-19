"""The figures a finished run didn't digitize, offered for reading by hand afterwards (in an
unattended queue a figure automatic reading can't parse is otherwise lost; a normal run shows every figure).

A run folder (or every paper folder of a queue) is read back: figures_found.json (what was found), run_summary.json
(what was digitized, and why the others weren't), the saved figure suggestions (figure_planner.fig<N>.output.json).
Page images are rendered again from the PDF when the run didn't keep them. Nothing is asked of the model.

The figures read by hand are saved under a folder of their own (`new_folder()`, one subfolder per earlier run
folder) -- a run never writes into another run's folder -- and a rebuild of the run or queue adds them
(RunConfig.added_figures, resume.saved_figures): the dataset with its new figure rows, in a new folder, free.

The paper's own figures only: a supplement's are left out (they're never read automatically either).
"""
from __future__ import annotations
from parameter_extractor.pdfium_lock import pdfium_locked

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

from parameter_extractor.schemas.figures import FigureCandidate, FigurePlan

# the order figures are offered in: plots of values first, pictures last
DATA_PLOT, UNKNOWN, NO_RESULTS, PICTURE = range(4)
NO_RESULTS_START = "read, but it plots no result values"


@dataclass
class UnreadFigure:
    figure: FigureCandidate
    run_dir: Path
    paper: str                       # the paper's name (its run folder's, without the time)
    reason: str = ""                 # why automatic reading left it out ('' when the run didn't read figures itself)
    plan: Optional[FigurePlan] = None    # the run's saved suggestions for it, if any
    kind: int = UNKNOWN

    @property
    def picture(self) -> bool:
        return self.kind == PICTURE


def _read(path: Path):
    try:
        return json.loads(path.read_text()) if path.is_file() else None
    except (OSError, ValueError):
        return None


def _reasons(run_dir: Path, summary: dict) -> dict:
    """figure id -> why automatic reading left it out: run_summary's figures (0.6.28 on), else the run's flags."""
    out = {f["figure_id"]: f["reason"] for f in summary.get("figures", []) if f.get("reason")}
    from parameter_extractor.resume import saved_figure_notes
    for note in saved_figure_notes(run_dir, [f.get("figure_id", "") for f in summary.get("figures", [])]):
        figure_id, _, reason = note.partition(": ")
        out.setdefault(figure_id, reason)
    return out


def _kind(figure: FigureCandidate, reason: str, plan: Optional[FigurePlan]) -> int:
    from parameter_extractor.pipeline import not_a_plot
    if (plan is not None and not plan.is_data_plot) or (plan is None and not_a_plot(figure.caption)):
        return PICTURE
    if reason.startswith(NO_RESULTS_START):
        return NO_RESULTS
    return DATA_PLOT if plan is not None else UNKNOWN


def in_run(run_dir: Path) -> List[UnreadFigure]:
    """The run's own figures it didn't digitize, plots of values first. [] for a folder that isn't a finished run."""
    run_dir = Path(run_dir)
    summary = _read(run_dir / "run_summary.json")
    found = _read(run_dir / "figures_found.json")
    if not isinstance(summary, dict) or not isinstance(found, list):
        return []
    done = {f["figure_id"] for f in summary.get("figures", []) if str(f.get("status", "")).startswith("digitized")}
    reasons = _reasons(run_dir, summary)
    paper = run_dir.name.rsplit("_", 1)[0]
    out = []
    for raw in found:
        try:
            figure = FigureCandidate.model_validate(raw)
        except ValueError:
            continue
        if figure.supplement or figure.figure_id in done:
            continue
        saved = run_dir / f"figure_planner.fig{figure.tag}.output.json"
        try:
            plan = FigurePlan.model_validate_json(saved.read_text()) if saved.is_file() else None
        except ValueError:
            plan = None
        reason = reasons.get(figure.figure_id, "")
        out.append(UnreadFigure(figure, run_dir, paper, reason, plan, _kind(figure, reason, plan)))
    return sorted(out, key=lambda u: (u.kind, u.figure.number))


def run_folders(folder: Path) -> List[Path]:
    """A run folder itself, or a queue's paper folders (each paper's latest), in the queue's order."""
    from parameter_extractor import resume
    folder = Path(folder)
    if resume.is_queue_folder(folder) and not (folder / resume.CONFIG_FILE).is_file():
        return [Path(p["run_dir"]) for p in resume.queue_papers(folder) if p.get("run_dir")]
    return [folder]


def in_folder(folder: Path) -> List[UnreadFigure]:
    """Every unread figure of a run or a queue, paper by paper."""
    return [u for run in run_folders(folder) for u in in_run(run)]


def source_pdf(run_dir: Path) -> Optional[str]:
    """The PDF the run read (a local file, or the one it downloaded), if it's still there."""
    summary = _read(Path(run_dir) / "run_summary.json") or {}
    source = _read(Path(run_dir) / "source.json") or {}
    for pdf in (summary.get("source_pdf"), source.get("pdf")):
        if pdf and Path(pdf).is_file():
            return pdf
    return None


@pdfium_locked
def with_images(unread: UnreadFigure, out_dir: Path) -> FigureCandidate:
    """The figure with its page image and figure crop: the run's own when it kept them, else rendered again from
    the PDF into `out_dir` (as figure_finder.find_figures renders them: same scale, so every position the run
    saved -- tick numbers, text boxes, the suggestions' -- still fits)."""
    f = unread.figure
    if Path(f.page_image).is_file() and Path(f.crop_image).is_file():
        return f
    pdf_path = source_pdf(unread.run_dir)
    if pdf_path is None:
        from parameter_extractor.errors import PipelineError
        raise PipelineError(f"{unread.paper}: its PDF isn't where the run found it any more, so {f.figure_id} "
                            f"can't be shown.")
    import pypdfium2 as pdfium
    out_dir.mkdir(parents=True, exist_ok=True)
    page_path = out_dir / Path(f.page_image).name
    if not page_path.is_file():
        pdf = pdfium.PdfDocument(pdf_path)
        try:
            pdf[f.page - 1].render(scale=f.render_scale).to_pil().convert("RGB").save(page_path)
        finally:
            pdf.close()
    from PIL import Image
    fx0, ftop, fx1, _ = f.figure_bbox
    _, _, cx1, cbottom = f.caption_bbox
    crop_path = out_dir / Path(f.crop_image).name
    with Image.open(page_path) as img:
        img.crop([round(v * f.render_scale) for v in (fx0, ftop, max(fx1, cx1), cbottom + 2)]).save(crop_path)
    return f.model_copy(update={"page_image": str(page_path), "crop_image": str(crop_path)})


def new_folder() -> Path:
    """Where this session's figures read by hand are kept until the rebuild has them (and afterwards, in case it
    stopped): <app data>/figures_added/<time>/."""
    from parameter_extractor.registry import default_registry_path
    folder = default_registry_path().parent / "figures_added" / time.strftime("%Y%m%d-%H%M%S")
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def save(digitized, run_dir: Path, folder: Path) -> None:
    """Figures read by hand for the run in `run_dir`, saved where the rebuild looks (RunConfig.added_figures)."""
    from parameter_extractor.digitizing.annotate import save_digitized
    for fig in digitized:
        save_digitized(fig, Path(folder) / Path(run_dir).name)


def counts(folder: Path) -> dict:
    """{'plots': unread figures that aren't pictures, 'pictures': the others} of a run or a queue."""
    unread = in_folder(folder)
    pictures = sum(u.picture for u in unread)
    return {"plots": len(unread) - pictures, "pictures": pictures}
