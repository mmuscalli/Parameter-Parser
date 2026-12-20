"""Walkthroughs of the Settings window (gui/settings_dialog.py), in the format of the other windows' tours.

- `page_steps(d, page)`: the button under the sidebar walks through the page shown; leaving the page or closing the
  window ends it.
- `branch_steps(d)`: the main tour's branch (its API key step's Settings… button): the key, then where results go.
"""
from __future__ import annotations

from typing import List

from parameter_extractor.gui.tour import Step, rich


def _sidebar(d) -> Step:
    return Step("The sidebar", rich("One page for each account, then the app's own settings:", [
        ("Accounts", "Each service's key or token, and what belongs to that account."),
        ("This app", "Where results are saved, online lookups, notifications and updates.")],
        "Everything here is saved when Settings closes. The button under the list walks through the page shown."),
        lambda: [d.nav])


def _key(d) -> Step:
    return Step("Your API key", rich("Paste your Anthropic API key: it starts <code>sk-ant-</code>.", [
        ("Show", "Shows the key as you type it, to check it was pasted whole."),
        ("Remember", "Keeps it in the system keychain for next time; never in a file.")],
        "It is sent only to Anthropic, with your requests."),
        lambda: [d.key_edit, d.show_key_box, d.remember_key_box], show=lambda: d.show_page("anthropic"))


def _results(d) -> Step:
    return Step("Where results go", rich("Every run is saved in its own folder here: the dataset (CSV), the "
                                         "model's answers and the checks.", [("Choose…", "Picks another folder.")]),
                lambda: [d.out_edit, d.out_btn], show=lambda: d.show_page("results"))


def _ads(d) -> List[Step]:
    return [Step("The ADS token", rich("Only for papers given by a journal ADS bibcode; arXiv IDs and DOIs work "
                                       "without it.", [
        ("Where to get one", "Free, from your ADS account: Account › Settings › API Token."),
        ("Remember", "Keeps it in the system keychain for next time.")]),
        lambda: [d.ads_edit, d.show_ads_box, d.remember_ads_box])]


def _zotero(d) -> List[Step]:
    return [
        Step("Where your Zotero library is", rich("The papers step's <b>From Zotero…</b> reads your library from "
                                                   "one of two places:", [
            ("On this computer", "Zotero 7 or later, open while you choose. Once, in Zotero: Settings › Advanced › "
                                 "Allow other applications on this computer to communicate with Zotero. No key."),
            ("zotero.org", "Your online library: with an API key, from any computer.")]),
            lambda: [d.zotero_mode_box]),
        Step("The zotero.org key", rich("Only for the online library.", [
            ("API key", "Made at zotero.org › Settings › Security; read-only access is enough."),
            ("Remember", "Keeps it in the system keychain for next time."),
            ("User ID", "Your library's number: Test the connection fills it in.")]),
            lambda: [d.zotero_web_box]),
        Step("Test the connection", rich("Asks Zotero for one paper and says what it found, or what to change.",
                                         [], "Testing changes nothing in your library."),
             lambda: [d.zotero_test_btn, d.zotero_status]),
        Step("Tags after a run", rich("Marks in Zotero which papers a run has read:", [
            ("Tag its papers", "<i>RUMMAGED: extracted</i> or <i>RUMMAGED: failed</i>, on papers added with From "
                               "Zotero…; their other tags are kept."),
            ("The data pack's name", "One more tag, to find the papers read with a data pack."),
            ("Allowing it", "On this computer Zotero asks first, in its own window: Always Allow keeps it.")]),
            lambda: [d.zotero_tag_box, d.zotero_pack_tag_box]),
        Step("Data files after a run", rich("Each paper's data, as a CSV in its Zotero entry:", [
            ("One paper", "The run's whole dataset."),
            ("Several papers", "Each paper gets its own rows, without the columns it has no value in; the combined "
                               "file stays in the results folder."),
            ("The name", "RUMMAGED_, the first author and year, then the data pack: a later run replaces it.")]),
            lambda: [d.zotero_attach_box]),
    ]


def _lookups(d) -> List[Step]:
    return [Step("Online lookups", rich("Two public databases help check a run's values:", [
        ("PubChem", "Recognises other names for the same compound."),
        ("Exoplanet Archive", "Compares exoplanet values with the archive's for the same paper.")],
        "Only compound or planet names are sent. Off: the checks that need them are skipped."),
        lambda: [d.pubchem_box])]


def _app(d) -> List[Step]:
    return [
        Step("When a run ends", rich("A run can take minutes. With this on, the Dock icon bounces and a "
                                     "notification says how it went, if the app is in the background.", [],
                                     "Also when a run waits for your review of figures or new variables."),
             lambda: [d.notify_box]),
        Step("New versions", rich("The app asks GitHub for its latest release when it opens, at most once a day.",
                                  [], "Help › Check for updates… asks at any time."),
             lambda: [d.update_box]),
    ]


def _developer(d) -> List[Step]:
    return [Step("Handoff", rich("The model requests are written to a folder and answered in a Claude Code "
                                 "session instead of the API.", [("Choose…", "The folder the requests go to.")],
                                 "Developer builds only."),
                 lambda: [d.handoff_box, d.handoff_edit, d.handoff_btn])]


def page_steps(d, page: str) -> List[Step]:
    pages = {"anthropic": lambda d: [_key(d)], "ads": _ads, "zotero": _zotero, "results": lambda d: [_results(d)],
             "lookups": _lookups, "app": _app, "developer": _developer}
    steps = pages[page](d)
    for step in steps:
        step.show = None                   # the page is already shown
    return [_sidebar(d)] + steps


def branch_steps(d) -> List[Step]:
    return [
        _key(d),
        _results(d),
        Step("That's it here",
             rich("The other pages (NASA ADS, lookups, notifications) can wait.", [],
                  "Close Settings to go on with the tour."),
             next_label="Close Settings", show=lambda: d.show_page("anthropic")),
    ]
