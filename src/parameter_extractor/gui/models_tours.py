"""Walkthroughs of the Models window, in the format of the other windows' tours, and the main tour's branch into it
as an alternative for step 2.

- `page_steps(window, page)`: the button under the window's sidebar walks through the page shown (setup, profile,
  server), as the data pack editor's do (gui/editor_tours.py); leaving the page or closing the window ends it.
- `setup_branch_steps(window)`: the main tour's branch -- its API key step offers "Set up a local model…", which opens
  the window on the setup page with these steps; the main tour picks up again when the window closes
  (tour.main_steps).
Each is a GuidedTour (gui/tour.py): the step's controls highlighted and usable, the rest dimmed.
"""
from __future__ import annotations

from typing import List

from PySide6.QtWidgets import QDialogButtonBox

from parameter_extractor import model_profiles as mp
from parameter_extractor.gui.tour import Step, rich


def _sidebar(m) -> Step:
    return Step("The sidebar", rich("Everything this window sets up, one page each:", [
        ("Set up a local model", "Finds a model that runs well on your computer and sets it up."),
        ("Profiles", "How papers are read: which model answers each step."),
        ("Servers", "Where the models run, with their keys: the Anthropic API (Claude), other services and your own "
                    "servers.")],
        "The button under the list walks through the page shown."), lambda: [m.nav])


def _setup(m) -> List[Step]:
    return [
        Step("Where the model runs", rich("A local model runs on a computer of yours instead of Anthropic's.", [
            ("This computer", "The app reads how much of its memory a model can use on the graphics chip: that "
                              "decides which models run at a useful speed."),
            ("Another computer", "A desktop with a graphics card, or a lab server, on your own network: enter its "
                                 "Ollama address. Check again finds its graphics memory through Ollama (loading a "
                                 "model there for a moment); or enter it yourself.")]),
            lambda: [m.where_box]),
        Step("Ollama", rich("Ollama is the free program that runs the models.", [
            ("Not installed yet", "Get it from ollama.com, open it, and press <b>Check again</b>."),
            ("Running", "The line shows its version and the models it already has.")]),
            lambda: [m.ollama_box]),
        Step("Choose a model", rich("The models measured with this app, best first, for this computer.", [
            ("On this computer", "<i>Fits</i>: all of it in graphics memory. <i>Tight</i>: the fit check decides. "
                                 "<i>Too large</i>: it would run partly on the CPU, several times slower."),
            ("How it did", "Its result on the app's test paper, so you know how much review to expect.")],
            "<i>recommended</i> marks the best that fits; select another row to choose it."),
            lambda: [m.advice_box]),
        Step("Set it up", rich("One button does the rest:", [
            ("Download", "Through Ollama, with progress (several GB: minutes on a fast connection)."),
            ("Check the fit", "Loads the model at a few context lengths and keeps the longest the graphics memory "
                              "holds entirely."),
            ("Create the profile", "With the settings that worked best for that model, step by step.")],
            "You can stop at any time; a stopped download goes on from where it was next time."),
            lambda: [m.go_box]),
    ]


def _profile(m) -> List[Step]:
    p = m._current()
    conn = m.store.connection(p.connection) if p is not None else None
    server = conn is not None and not conn.is_anthropic
    steps = [
        _sidebar(m),
        Step("A profile", rich("A profile is everything about how a paper is read: where the requests go and which "
                               "model answers each.", [
            ("Runs on", "The Anthropic API (Claude) or one of your servers."),
            ("The tested defaults", "Standard, Balanced and Economy are measured as they ship: <b>Change these "
                                    "settings…</b> asks first, and <b>Reset to default</b> brings them back."),
            ("Duplicate", "A copy of your own to change freely; your own profiles can also be removed.")]),
            lambda: [m.about_box, m.note_label] + [b for b in (m.unlock_btn, m.reset_btn, m.duplicate_btn,
                                                               m.remove_btn) if b.isVisible()]),
        Step("Models by step", rich("Each request a paper makes, and the model that answers it.", [
            ("Plans the rows", "Reads the whole paper first: the step the others depend on."),
            ("Extraction steps", "The data pack's steps. The rows under it follow it (<i>Same</i>) unless you give "
                                 "one a model or settings of its own."),
            ("Add a step by name…", "A step the list doesn't show (another data pack's), with settings of its "
                                    "own.")]),
            lambda: [m.steps_table, m.add_step_btn]),
    ]
    if server:
        steps.append(Step("Per-step settings", rich("On a model server, each step can be tuned:", [
            ("Reasoning", "How much the model thinks first. Less is faster and leaves more room for the answer."),
            ("Temperature", "0 gives repeatable answers; a model that repeats itself in one step does better "
                            "higher there."),
            ("Output cap", "The longest answer a step may write: a model that runs on stops in minutes, is asked "
                           "once more, then that step is left out.")]),
            lambda: [m.steps_table]))
    steps += [
        Step("Advanced", rich("Settings for every step of the profile.", [
            ("Output cap", "The longest answer any step may write."),
            ("Temperature", "Every step's, unless a step sets its own."),
            ("Steps at once", "How many requests are sent together.")]),
            lambda: [m.adv_box]),
        Step("More profiles and servers", rich("", [
            ("New profile", "On Claude or on one of your servers; Duplicate copies the one shown."),
            ("Add a server", "Ollama, any OpenAI-compatible server (LM Studio, vLLM), or a hosted service ready "
                             "to use: OpenAI, NVIDIA's free models, Google Gemini's free tier, OpenRouter.")],
            "Save keeps your changes; the main window's Model profile list then shows them."),
            lambda: [m.new_btn, m.add_server_btn]),
    ]
    return steps


def _server(m) -> List[Step]:
    conn = m._conn()
    if conn is None or conn.is_anthropic:
        return [
            Step("The Anthropic API", rich("Where the Claude profiles run: the models the app is validated with.", [
                ("API key", "Paste your Anthropic key (it starts <code>sk-ant-</code>). Save keeps it in the system "
                            "keychain, never in a file; it is sent only to Anthropic."),
                ("Test connection", "Asks Anthropic whether the key works (free).")]),
                lambda: [m.anthropic_info, m.server_box, m.test_btn]),
            Step("Its models", rich("The Claude models the app has prices for.", [], "Others can be typed into a "
                                    "profile, with their prices there."), lambda: [m.models_table])]
    steps = [
        Step("The connection", rich("Where the server is and how to talk to it.", [
            ("Address", "Ollama on this computer: http://localhost:11434. <b>Test connection</b> (top right) lists "
                        "its models."),
            ("Time limit", "How long a step may wait for the next part of an answer; one that gets nothing is "
                           "asked once more, then left out."),
            ("Requests at once", "Most local servers answer one at a time."),
            ("A minute", "A hosted service's limit on requests a minute (free tiers have one); the app's steps "
                         "wait for it. 0: no limit.")]),
            lambda: [m.server_box, m.test_btn]),
        Step("Its models", rich("Each model the server has, and how the app uses it.", [
            ("Context", "How much the model holds at once. Enter what fits in graphics memory, not the model's "
                        "maximum."),
            ("Images", "Whether it's sent the table and figure images."),
            ("Thinking", "The model's reasoning, unless a profile sets it per step."),
            ("Add by name… / Remove model", "A model the server didn't list, or one you no longer use.")]),
            lambda: [m.models_table, m.add_model_btn, m.remove_model_btn]),
    ]
    if conn.kind == "ollama":
        steps.append(Step("Download and check the fit", rich("", [
            ("Download a model…", "Ollama fetches it onto the server, with progress below."),
            ("Check fit", "Loads the selected model and sets its context to the longest that stays entirely on the "
                          "graphics card. The last column shows the result.")]),
            lambda: [m.download_btn, m.fit_btn]))
    return steps


def page_steps(m, page: str) -> List[Step]:
    return {"setup": _setup, "profile": _profile, "server": _server}[page](m)


def service_branch_steps(m) -> List[Step]:
    """The main tour's branch for an API model: Claude (Use Claude: the Anthropic API's page; its key; Save chooses
    Standard) or a hosted service (OpenAI, Gemini, NVIDIA: add it, its key, Test connection -- which makes a first
    profile with the service's suggested model --, Save)."""
    def save_button():
        box = m.findChild(QDialogButtonBox)
        return [box.button(QDialogButtonBox.StandardButton.Save)] if box is not None else []

    def service_page() -> bool:
        conn = m._conn()
        return m._page == "server" and conn is not None and (bool(conn.service) or conn.is_anthropic)

    def claude() -> bool:
        conn = m._conn()
        return conn is not None and conn.is_anthropic

    def use_claude() -> None:
        m.select_server(mp.ANTHROPIC)
        m.chosen_profile = "standard"                  # the main window chooses it after Save

    def made() -> str:
        if claude():
            return ("Key added: Save to read with Claude (the Standard profile)." if m.conn_key_edit.text().strip()
                    else "Paste the key first, or Skip this part.")
        p = m.store.profile(m.chosen_profile) if m.chosen_profile else None
        return (f"'{p.label}' is ready: Save to use it." if p is not None else
                "Test connection first (with the key), or Skip this part.")
    return [
        Step("Choose Claude or a service", rich("Claude is the recommended choice; <b>Add a server</b> lists other "
                                                "services ready to use:", [
            ("Claude (recommended)", "Anthropic's models, the ones the app is validated with: a few cents to a "
                                     "dollar a paper. <b>Use Claude</b> opens its page for your API key."),
            ("NVIDIA: free models", "A free key from build.nvidia.com; about 40 requests a minute, for trying the app "
                                    "(NVIDIA's terms: not for production)."),
            ("Google Gemini: free tier", "A free key from aistudio.google.com; a paper or two a day. Google may use "
                                         "free-tier requests; not allowed in the EU, UK and Switzerland."),
            ("Google Gemini (paid), OpenAI", "Billed by the service per token, often less than Claude, less "
                                             "accurate."),
            ("Not validated", "Only Claude's models are tested with the app's steps to the degree that it relies "
                              "on: check other services' values against the paper.")]),
            lambda: [m.add_server_btn], advance=service_page, hide_next=True,
            note=lambda: "Press Use Claude, or choose a service from the Add a server menu.",
            extra=("Use Claude", use_claude)),
        Step("Its key", rich("Paste the API key. It's kept in the system keychain, never in files.", [
            ("Where to get it", "The note under it says where; it's free for NVIDIA and Gemini's free tier."),
            ("The rest", "A service's address and limits are already set.")]),
            lambda: [m.conn_key_edit, m.service_note], ready=lambda: bool(m.conn_key_edit.text().strip()),
            waiting="Paste the key to continue."),
        Step("Test connection", rich("Asks the service for its models. A first profile is made with the model that "
                                     "read the app's test papers best, for every step.", [],
                                     "For Claude it only checks that the key works (free; you can go on without "
                                     "it)."),
            lambda: [m.test_btn, m.conn_status], ready=lambda: bool(m.chosen_profile),
            waiting="Press Test connection.", note=made),
        Step("Save", rich("Save keeps the service and its profile; the main window chooses it for your runs.", [],
                          "The profile's page in the sidebar changes its models, reasoning or limits."),
             save_button, note=made, next_label="Save and go on"),
    ]


def setup_branch_steps(m) -> List[Step]:
    """The main tour's branch: the setup page, then Save (the main tour goes on when the window closes)."""
    def save_button():
        box = m.findChild(QDialogButtonBox)
        return [box.button(QDialogButtonBox.StandardButton.Save)] if box is not None else []

    def made() -> str:
        p = m.store.profile(m.chosen_profile) if m.chosen_profile else None
        return f"'{p.label}' is ready." if p is not None else "Press the button in step 4 first, or Skip this part."
    return _setup(m) + [
        Step("Save", rich("Save keeps the new profile; the main window chooses it for your runs. No API key is "
                          "needed for a local model.", [],
                          "Every setting is on the profile's page in the sidebar, whenever you want to change it."),
             save_button, note=made, next_label="Save and go on", extra=None),
    ]
