"""A run's progress display (a step of minutes on a local model should show it's still moving):
the requests' activity events (throttled; a job's listener by its cancel event), the step strip in the data pack Map's
colours, the line under it, the app's progress bar, and a drafting window's live line. No API calls."""
import _isolation  # noqa: F401,E402 -- first: the user's own data never reaches a test (tests/_isolation.py)
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QColor  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from parameter_extractor import packs  # noqa: E402
from parameter_extractor.config.run_config import RunConfig  # noqa: E402
from parameter_extractor.run_context import (ProgressEvent as E, RunContext, activity_for, activity_text,  # noqa: E402
                                             report_activity)

app = QApplication.instance() or QApplication([])


def _pump(t=0.2):
    end = time.time() + t
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)


def _ctx(tmp, **kw):
    return RunContext(config=RunConfig.from_settings(api_key="x", output_dir=Path(tmp)), run_dir=Path(tmp) / "run",
                      total_steps=5, **kw)


def test_activity_is_throttled_and_reaches_the_job():
    with tempfile.TemporaryDirectory() as tmp:
        got = []
        ctx = _ctx(tmp, on_progress=got.append)
        for n in range(50):                       # a stream of pieces: one event a second, a change at once
            ctx.activity("chemistry", "writing", n)
        ctx.activity("chemistry", "done")
        ctx.activity("kinetics", "reading")
        assert [(e.stage, e.state) for e in got] == [("chemistry", "writing"), ("chemistry", "done"),
                                                     ("kinetics", "reading")]
        assert all(e.kind == "activity" and e.where == "run" for e in got)
        assert activity_text(E(1, 5, "chemistry", "", kind="activity", state="writing", tokens=1240),
                             "Solution chemistry") == "Solution chemistry: writing the answer (~1,240 tokens)"
        # a job's own contexts (pack drafting) reach the window listening to the job's cancel event, only then
        cancel, other, heard = threading.Event(), threading.Event(), []
        with activity_for(cancel, heard.append):
            report_activity(_ctx(tmp, cancel_event=cancel), "pack_survey", "reading")
            report_activity(_ctx(tmp, cancel_event=other), "pack_survey", "reading")
        report_activity(_ctx(tmp, cancel_event=cancel), "pack_survey", "writing", 10)
        assert [e.state for e in heard] == ["reading"]
        report_activity(object(), "x", "reading")    # a stand-in context: nothing happens

        def broken(_e):
            raise RuntimeError("a display that fails")
        _ctx(tmp, on_progress=broken).activity("chemistry", "reading")   # never stops the request


def test_the_step_strip_follows_a_run():
    from parameter_extractor.gui.run_progress import DONE, LEFT_OUT, PENDING, ProgressBar, RunProgress
    from parameter_extractor.gui.structure_canvas import step_nodes
    pack = packs.activate("prebiotic_chemistry")
    bar = ProgressBar()
    view = RunProgress(bar)
    view.resize(900, 200)
    view.start(pack)
    view.show()
    names = [n.name for g in view.strip.groups for n in g]
    mapped = step_nodes(pack, view.palette())
    assert names[:3] == ["parse", "structure_planner", "metadata"] and names[-1] == "assemble"
    assert set(names[3:-1]) == {n for n, _l, _c in mapped} - {"structure_planner", "metadata"}
    colors = {n: c.name() for n, _l, c in mapped}
    assert view.strip.node("chemistry").color.name() == colors["chemistry"]       # the Map's colours
    assert view.strip.node("experimental_conditions").color.name() == colors["experimental_conditions"]
    view.event_in(E(1, 6, "parse", "Reading the paper"))
    view.event_in(E(2, 6, "structure_planner", "Planning"))
    assert view.strip.node("parse").state == DONE and view.strip.node("structure_planner").state == "running"
    assert view.strip.node("metadata").state == "running"                        # asked alongside the plan
    view.event_in(E(2, 6, "structure_planner", "", kind="activity", state="writing", tokens=300))
    assert "Row plan" in view.text() and "~300 tokens" in view.text() and "Step 2 of 6" in view.text()
    view.event_in(E(3, 6, "metadata", "Bibliographic metadata done"))
    view.event_in(E(3, 6, "parallel", "Extracting in parallel", kind="stages",
                    stages=("experimental_conditions", "chemistry", "kinetics", "term_search")))
    middle = [n.name for n in view.strip.groups[2]]
    assert middle == ["experimental_conditions", "chemistry", "kinetics", "term_search"], middle   # what runs
    assert view.strip.node("structure_planner").state == DONE and view.strip.node("metadata").state == DONE
    view.event_in(E(3, 6, "kinetics", "", kind="activity", state="queued"))
    view.event_in(E(3, 6, "chemistry", "", kind="activity", state="reading"))
    view.event_in(E(3, 6, "chemistry", "", kind="activity", state="done"))      # a request ended: not the step
    assert view.strip.node("chemistry").state == "reading"
    assert "waiting for the model server" in view.text()
    view.event_in(E(4, 6, "kinetics", "Kinetics: left out -- broke off twice", state="left_out"))
    view.event_in(E(4, 6, "kinetics", "", kind="activity", state="writing", tokens=9))   # late: ignored
    assert view.strip.node("kinetics").state == LEFT_OUT
    view.event_in(E(5, 6, "chemistry", "Solution chemistry done"))
    view.event_in(E(5, 6, "repair", "", kind="activity", state="writing", tokens=50))    # outside the strip
    assert "repair" in view.extra and "~50 tokens" in view.text()
    view.event_in(E(6, 6, "assemble", "Assembling rows"))
    assert all(n.state != PENDING for n in view.strip.groups[2]) and view.strip.node("assemble").state == "running"
    assert bar.maximum() == 6 and bar.value() == 5
    _pump()
    assert view.strip.height() >= view.strip.CHIP_H and view.strip._placed      # laid out and drawn
    view.strip.grab()
    # hovering: every chip says what it did, also after Qt has asked the height at a narrower trial width (the
    # chips after a wrap at that width showed nothing)
    from parameter_extractor.gui import run_progress
    from PySide6.QtCore import QEvent, QPointF
    from PySide6.QtGui import QMouseEvent
    shown = []
    real = run_progress.QToolTip.showText
    run_progress.QToolTip.showText = lambda pos, text, w=None: shown.append(text)
    try:
        view.strip.heightForWidth(300)
        view.strip._place()
        for placed in list(view.strip._placed):
            view.strip.heightForWidth(250)
            c = placed.rect.center()
            shown.clear()
            view.strip.mouseMoveEvent(QMouseEvent(QEvent.Type.MouseMove, c, view.strip.mapToGlobal(c.toPoint()).toPointF(),
                                                  Qt.MouseButton.NoButton, Qt.MouseButton.NoButton,
                                                  Qt.KeyboardModifier.NoModifier))
            want = "Done:" if placed.node.name == "__done__" else placed.node.label     # the finished steps' chip
            assert shown and shown[0].startswith(want), (placed.node.name, shown)
    finally:
        run_progress.QToolTip.showText = real
    view.finish(True)
    assert view.strip.node("assemble").state == DONE and view.strip.node("kinetics").state == LEFT_OUT
    assert [z for z, _ in view.strip.zones()] == ["plan"] * 4       # ended: every step in its planned place
    assert "Took" in view.line.text() and not view.strip._animating()
    view.finish(True, took=545)                       # the run's saved start to finish: the Summary's Total too
    assert view.line.text().startswith("Took 9:05 from start to finish"), view.line.text()
    view.close()



def test_the_strip_flows_one_way():
    """While a run is under way the chips flow right to left -- done (folded into one chip),
    under way, waiting at the server (in the order it answers), not started -- so a chip only ever moves left, and
    everything under way sits together on the lit panel."""
    from parameter_extractor.gui.run_progress import ProgressBar, RunProgress
    view = RunProgress(ProgressBar())
    view.resize(1000, 200)
    view.start(packs.activate("prebiotic_chemistry"))
    view.show()
    zones = lambda: [(z, [n.name for n in nodes]) for z, nodes in view.strip.zones()]   # noqa: E731
    assert [z for z, _ in zones()] == ["plan"] * 4                       # nothing started: as planned
    view.event_in(E(1, 6, "parse", "Reading"))
    assert zones()[0] == ("now", ["parse"]) and zones()[1][0] == "later"
    view.event_in(E(2, 6, "structure_planner", "Planning"))
    assert zones()[:2] == [("done", ["__done__"]), ("now", ["structure_planner", "metadata"])]
    view.event_in(E(3, 6, "metadata", "done"))
    steps = ("experimental_conditions", "chemistry", "analysis")
    view.event_in(E(3, 6, "parallel", "", kind="stages", stages=steps))
    for name in steps:                                               # a one-at-a-time server: all queued...
        view.event_in(E(3, 6, name, "", kind="activity", state="queued"))
        time.sleep(0.01)
    view.event_in(E(3, 6, "chemistry", "", kind="activity", state="reading"))   # ...one answered
    z = dict(zones())
    assert z["now"] == ["chemistry"] and z["next"] == ["experimental_conditions", "analysis"], z
    assert view.strip.zones()[0][1][0].label == "3 done"
    positions = []

    def xs():
        view.strip._place()
        return {pl.node.name: (pl.rect.y(), pl.rect.x()) for pl in view.strip._placed}   # reading order
    positions.append(xs())
    view.event_in(E(4, 6, "chemistry", "Solution chemistry done"))
    view.event_in(E(4, 6, "experimental_conditions", "", kind="activity", state="reading"))
    positions.append(xs())
    # nothing moved later in reading order (a narrow window wraps the strip: back up a row is earlier)
    moved = {n: (positions[0][n], positions[1][n]) for n in positions[1] if n in positions[0]}
    assert all(new[0] < old[0] - 0.5 or (abs(new[0] - old[0]) <= 0.5 and new[1] <= old[1] + 0.5)
               for old, new in moved.values()), moved
    assert dict(zones())["now"] == ["experimental_conditions"]
    assert "Solution chemistry: done" in view.strip.describe_done()
    _pump(0.2)
    view.strip.grab()


def test_the_figure_review_shows_the_steps_and_when_suggestions_come():
    """The digitizer covers the main window -- the figure review shows the same steps, smaller,
    and where the figure suggestions are expected: a model server answers the steps under way first, then the
    suggestions before every step still waiting (local_models.URGENT_STAGES)."""
    from parameter_extractor.gui.run_progress import DONE, ProgressBar, RunProgress
    view = RunProgress(ProgressBar())
    view.start(packs.activate("prebiotic_chemistry"))
    mirror = view.mirror()
    mirror.resize(700, 80)
    mirror.show()
    nodes = lambda: [n.name for g in mirror.strip.groups for n in g]   # noqa: E731
    assert mirror.strip.nodes()[0] is view.strip.nodes()[0]              # the same nodes: the same states, colours
    assert mirror.strip.CHIP_H < view.strip.CHIP_H
    assert nodes()[-2:] == ["figure_planner", "assemble"]                 # not asked yet: after the steps
    assert "asked for each figure" in view.describe_node(view.suggest)
    view.event_in(E(1, 6, "parse", "Reading"))
    view.event_in(E(2, 6, "structure_planner", "Planning"))
    view.suggestions(1, 0)                                                 # asked during the row plan
    assert view.suggest.state == "queued"
    view.event_in(E(3, 6, "metadata", "done"))
    view.event_in(E(3, 6, "parallel", "", kind="stages", stages=("experimental_conditions", "chemistry")))
    view.event_in(E(3, 6, "experimental_conditions", "", kind="activity", state="queued"))
    view.event_in(E(3, 6, "chemistry", "", kind="activity", state="queued"))
    zone = lambda z: [n.name for n in dict(mirror.strip.zones()).get(z, [])]   # noqa: E731
    assert zone("next")[0] == "figure_planner", zone("next")               # asked first: answered first
    view.event_in(E(3, 6, "figure_planner", "", kind="activity", state="writing", tokens=80))
    view.event_in(E(3, 6, "figure_planner", "", kind="activity", state="done"))
    view.suggestions(1, 1)
    assert view.suggest.state == DONE and "1 of 1 arrived" in view.describe_node(view.suggest)
    # a second figure asked while one step is answered and another waits: between them
    view.event_in(E(3, 6, "experimental_conditions", "", kind="activity", state="reading"))
    time.sleep(0.01)
    view.suggestions(2, 1)
    assert "experimental_conditions" in zone("now"), mirror.strip.zones()   # answered now
    assert zone("next")[:2] == ["figure_planner", "chemistry"], zone("next")  # then the suggestions, then the rest
    tip = view.describe_node(view.suggest)
    assert "1 of 2 arrived" in tip and "first" in tip, tip
    assert "Step 3 of 6" in mirror.line.text(), mirror.line.text()
    mirror.grab()
    view.finish(True)
    assert mirror.strip.node("assemble").state == DONE and view.strip.node("figure_planner") is None
    mirror.deleteLater()
    _pump(0.1)
    view.suggestions(2, 2)                                                 # its window gone: no error
    assert view.suggest.state == DONE


def test_a_quiet_local_step_says_so():
    from parameter_extractor.gui.run_progress import ProgressBar, RunProgress
    view = RunProgress(ProgressBar())
    view.start(packs.activate("prebiotic_chemistry"))
    view.event_in(E(2, 6, "structure_planner", "Planning"))
    view.event_in(E(2, 6, "structure_planner", "", kind="activity", state="reading"))
    view.last_event -= 200                          # nothing for over three minutes
    assert "No word from the model for 3:" in view.text() and "asked again" in view.text()       # Claude
    view.local = True
    assert "a local model reads a long paper" in view.text()
    view.last_event += 150                          # under the limit: no note
    assert "No word" not in view.text()


def test_drafting_windows_say_when_nothing_has_moved():
    """The drafting windows' line (JobStatus) adds how long nothing has moved, and what ends it."""
    from parameter_extractor.gui.run_progress import JobStatus, quiet_note
    job = JobStatus()
    job.start()
    job.activity(E(0, 1, "pack_survey", "", kind="activity", state="reading"))
    job.acts.last_event -= 200
    job.heard -= 200
    job._refresh()
    assert "No word from the model for 3:" in job.live.text(), job.live.text()
    job.progress(1, 4)                              # a paper done: news
    job._refresh()
    assert "No word" not in job.live.text()
    assert "still working on this computer" in quiet_note("running", "Reading", 120)
    assert quiet_note("writing", "x", 30) == ""
    job.stop()


def test_the_bar():
    from parameter_extractor.gui.run_progress import ProgressBar, clock
    bar = ProgressBar(minimum=0, maximum=4)
    seen = []
    bar.valueChanged.connect(seen.append)
    bar.setValue(2)
    bar.setValue(2)
    bar.setValue(9)
    assert seen == [2, 4] and bar.fraction() == 1.0 and not bar._animating()      # full: still
    bar.setRange(0, 0)
    assert bar.indeterminate() and bar._animating()
    bar.setActive(False)
    assert not bar._animating()
    bar.show()
    bar.setActive(True)
    _pump(0.15)
    assert bar._timer.isActive()
    bar.hide()
    assert not bar._timer.isActive()                # no frames while hidden
    assert clock(75) == "1:15" and clock(3725) == "1:02:05"


def test_a_drafting_window_shows_its_requests():
    from parameter_extractor.gui.run_progress import JobStatus
    job = JobStatus()
    job.start()
    assert job.bar.isVisibleTo(job) and job.bar.indeterminate()
    job.activity(E(0, 1, "pack_survey", "", kind="activity", state="writing", tokens=800, where="smith2020"))
    job.activity(E(0, 1, "pack_survey", "", kind="activity", state="reading", where="jones2021"))
    assert job.live.text().startswith("smith2020: writing the answer (~800 tokens) · 1 more under way")
    job.activity(E(0, 1, "pack_survey", "", kind="activity", state="done", where="smith2020"))
    assert job.live.text().startswith("jones2021: reading the paper")
    job.progress(1, 3)
    assert job.bar.maximum() == 3 and job.bar.value() == 1
    job.stop()
    assert not job.isVisible() and not job.bar._animating()


def test_a_long_queue_is_condensed():
    """More than ALL_SHOWN papers: never more chips than the condensed set, however long the queue -- the finished
    folded (also after the end), at most NOW_SHOWN under way, the next few -- and the strip keeps one height, so a
    long queue doesn't grow the window paper by paper. The folded chips list their papers."""
    from types import SimpleNamespace as NS
    from parameter_extractor.gui import run_progress as rp
    app = QApplication.instance() or QApplication([])  # noqa: F841
    for n in (8, 60, 150):
        papers = [NS(prefix=f"p{i}", label=f"Paper{i:03d}", status="waiting", error="", step="") for i in range(n)]
        qp = rp.QueueProgress(rp.ProgressBar())
        qp.resize(1300, 300)
        qp.show()
        qp.start(NS(papers=papers))
        heights = set()
        for i, p in enumerate(papers):
            p.status = "extracting"
            qp.paper_changed(p)
            if i >= 7:
                papers[i - 7].status = "finished"
                qp.paper_changed(papers[i - 7])
            shown = [x for _z, nodes in qp.papers.zones() for x in nodes]
            if n > rp.ALL_SHOWN:
                assert len(shown) <= 1 + rp.NOW_SHOWN + 1 + rp.NEXT_SHOWN + 1, len(shown)
                heights.add(qp.papers.height())
        if n > rp.ALL_SHOWN:
            assert len(heights) == 1, (heights, [t for k, t in enumerate(trace) if k == 0 or t[1:] != trace[k-1][1:]], qp.steps_host.height())                            # one height through the run
            busy = next(x for _z, nodes in qp.papers.zones() for x in nodes if x is qp._busy)
            assert busy.label == "+3 more under way" and len(qp.folded(busy)) == 3
        for p in papers:
            p.status = "finished"
            qp.paper_changed(p)
        qp.finish()
        zones = qp.papers.zones()
        if n > rp.ALL_SHOWN:                                             # ended: still folded
            assert [z for z, _nodes in zones] == ["done"] and zones[0][1][0].label == f"{n} done"
            assert len(qp.folded(zones[0][1][0])) == n
        else:                                                            # a short queue: every paper as it ended
            assert sum(len(nodes) for _z, nodes in zones) == n
        qp.deleteLater()


def test_a_queue_keeps_one_height_on_a_narrow_window():
    """A queue's paper chips and each paper's steps stay on one row at any width -- labels shortened, the chips that
    still don't fit folded into a '+N' chip that lists (and offers) them -- so nothing under them moves as papers
    start, and switching to another paper's steps moves nothing either."""
    from types import SimpleNamespace as NS
    from parameter_extractor.gui import run_progress as rp
    from parameter_extractor.run_context import ProgressEvent
    app = QApplication.instance() or QApplication([])  # noqa: F841
    papers = [NS(prefix=f"p{i}", label=f"AVeryLongPaperLabel{i:03d}", status="waiting", error="", step="")
              for i in range(39)]
    qp = rp.QueueProgress(rp.ProgressBar())
    qp.resize(560, 300)
    qp.show()
    qp.start(NS(papers=papers))
    sizes = set()
    for i, p in enumerate(papers[:8]):
        p.status = "extracting"
        qp.paper_changed(p)
        qp.event_in(p, ProgressEvent(1, 6, "structure_planner", "Planning the experiment structure and a long message that goes on"))
        app.processEvents()
        qp.papers._place()
        assert all(pl.rect.right() <= qp.papers.width() + 0.5 for pl in qp.papers._placed)   # nothing cut off
        sizes.add((qp.papers.height(), qp.sizeHint().height()))
    assert len(sizes) == 1, sizes
    assert qp.papers.overflowed and qp.papers.overflow.label == f"+{len(qp.papers.overflowed)}"
    heights = set()
    for p in papers[:8]:                                   # each paper's steps: the same height
        qp._clicked(qp.nodes[id(p)])
        app.processEvents()
        heights.add((qp.steps[id(p)].sizeHint().height(), qp.sizeHint().height()))
    assert len(heights) == 1, heights
    qp._clicked(qp.papers.overflow)
    assert qp._menu.actions()                              # the folded papers, offered
    qp.deleteLater()


def test_a_queue_shows_no_paper_steps_but_the_followed_ones_and_its_labels_never_widen_mid_run():
    """A paper's step strip is never shown for an instant when it starts (that moved everything under it), the
    strips are stacked (one height whichever paper is followed), and the chips' labels only get shorter during a run
    (chips widening again slid them over each other)."""
    from types import SimpleNamespace as NS
    from PySide6.QtCore import QEvent, QObject
    from parameter_extractor.gui import run_progress as rp
    from parameter_extractor.run_context import ProgressEvent
    app = QApplication.instance() or QApplication([])
    papers = [NS(prefix=f"p{i}", label=f"Paper{i:02d}Author19{i:02d}", status="waiting", error="", step="")
              for i in range(39)]
    qp = rp.QueueProgress(rp.ProgressBar())
    qp.resize(1100, 300)
    qp.show()
    qp.start(NS(papers=papers))
    shown_other = []

    class Watch(QObject):
        def eventFilter(self, obj, event):
            if event.type() == QEvent.Type.Show and isinstance(obj, rp.RunProgress) and qp.focus is not None \
                    and obj is not qp.steps.get(id(qp.focus)):
                shown_other.append(obj)
            return False
    watch = Watch()
    app.installEventFilter(watch)
    caps, heights = [], set()
    try:
        trace = []
        for i, p in enumerate(papers):
            p.status = "reading"
            qp.paper_changed(p)
            qp.event_in(p, ProgressEvent(1, 9, "parse", "Reading"))
            _pump(0.01)
            qp.papers._place()
            caps.append(qp.papers._cap)
            heights.add(qp.steps_host.height())
            trace.append((i, qp.steps_host.height(), qp.papers.height(), qp.height()))
        assert not shown_other
        assert caps == sorted(caps, reverse=True), caps
        assert sum(r.isVisible() for r in qp.steps.values()) == 1
        qp._clicked(qp.nodes[id(papers[2])])
        _pump(0.05)
        heights.add(qp.steps_host.height())
        assert qp.steps[id(papers[2])].isVisible() and sum(r.isVisible() for r in qp.steps.values()) == 1
        assert len(heights) == 1, (heights, [t for k, t in enumerate(trace) if k == 0 or t[1:] != trace[k-1][1:]], qp.steps_host.height())
    finally:
        app.removeEventFilter(watch)
        qp.deleteLater()


def test_figure_suggestions_stop_waiting_for_a_row_plan_when_the_run_is_cancelled():
    """A paper cancelled before its steps began never gets a row plan: the figures waiting for one stop (an app
    quitting after a cancelled queue waited on them for ever)."""
    import threading
    from types import SimpleNamespace as NS
    from parameter_extractor import pipeline
    from parameter_extractor.errors import RunCancelledError
    cancel = threading.Event()
    ex = NS(structure_ready=threading.Event(), structure=None, failure="", ctx=NS(cancel_event=cancel))
    done = []

    def ask():
        try:
            pipeline.plan_figure(ex, None)
        except RunCancelledError:
            done.append("cancelled")
    t = threading.Thread(target=ask, daemon=True)
    t.start()
    time.sleep(0.2)
    cancel.set()
    t.join(3)
    assert done == ["cancelled"]


def test_a_papers_step_labels_widen_again_as_its_steps_fold():
    """Only a queue's paper chips keep their labels from widening mid-run; a paper's own steps get their full
    labels back once the finished ones fold into the 'done' chip."""
    from parameter_extractor.gui import run_progress as rp
    app = QApplication.instance() or QApplication([])  # noqa: F841
    strip = rp.StepStrip()
    strip.one_row = True
    strip.resize(560, 40)
    strip.show()
    steps = [rp.Node(f"s{i}", f"A rather long step name {i}", QColor("teal")) for i in range(8)]
    steps[0].state = rp.RUNNING
    strip.set_groups([steps])
    strip._place()
    crowded = strip._cap
    for n in steps[:6]:
        n.state = rp.DONE
    steps[6].state = rp.RUNNING
    strip.changed()
    strip._place()
    assert crowded < strip._cap, (crowded, strip._cap)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("All run progress tests passed.")
