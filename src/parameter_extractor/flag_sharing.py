"""Sharing flag profiles (flag settings can differ a lot between data packs, so they should travel
like data packs do).

A flag profile travels as ONE file, `<name>.rummagedflags` (plain JSON, readable in any text editor):

    {"format": 1, "app": "RUMMAGED", "kind": "flag_profile", "app_version": ..., "exported": ...,
     "profile": {"name", "kinds", "conditions", "groups", "rules"}}

or inside a data pack file (pack_sharing.py: `flag_profile.json`, the same content), when the sender ticks it.

Importing checks the file before anything is written: its size, the format, every flag kind the app knows (a kind
this version doesn't know -- written by a newer app -- is left out and named), how each is shown, the profile's own
groups, conditions the app has (with values of their type), and the profile's own rules (flag_rules.normal; a rule
that can't be checked is kept, as the Flags window keeps it, and named). The profile is added under a free id; a
profile of the same name gets ' (imported)'. `replace` swaps one of the user's own profiles for it instead (the old
one kept in <app data>/flag_profile_backups/). The profile in use doesn't change unless asked (`use`).
A profile is data: its rules are read by flag_rules / formulas.py's whitelist, nothing in it runs as code.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

SUFFIX = ".rummagedflags"
FORMAT = 1
MAX_BYTES = 2 * 1024 * 1024
MAX_RULES = 500
PACKED_NAME = "flag_profile.json"            # its name inside a .rummagedpack


class FlagShareError(ValueError):
    """A plain message for the person: why the profile can't be exported or imported."""


@dataclass
class SharedProfile:
    """A profile read from a file, checked: what it holds and what was left out."""
    name: str
    kinds: dict
    conditions: dict
    groups: dict
    rules: List[dict]
    app_version: str = ""
    exported: str = ""
    left_out: List[str] = field(default_factory=list)      # what this version can't use, in words
    unusable_rules: List[str] = field(default_factory=list)

    def summary(self) -> str:
        """'4 flag kinds changed, 2 conditions, 1 group, 3 rules' ('no changes from Cautious')."""
        parts = [f"{n} {w}" for n, w in ((len(self.kinds), "flag kind(s) changed"),
                                         (len(self.conditions), "condition(s)"), (len(self.groups), "group(s)"),
                                         (len(self.rules), "rule(s) of its own")) if n]
        return ", ".join(parts) or "no changes from the built-in profile"


@dataclass
class Imported:
    id: str
    name: str
    replaced_backup: Optional[Path] = None
    left_out: List[str] = field(default_factory=list)
    unusable_rules: List[str] = field(default_factory=list)


# ---- export -------------------------------------------------------------------------------------------------

def package(profile_id: str) -> dict:
    """The file's content for one of the user's saved profiles."""
    from parameter_extractor import flag_settings
    profile = next((p for p in flag_settings.profiles() if p.id == profile_id), None)
    if profile is None:
        raise FlagShareError(f"There's no flag profile '{profile_id}'.")
    return package_of(profile)


def package_of(profile) -> dict:
    """The file's content for a profile as it is (the Flags window's, saved or not)."""
    from parameter_extractor import __version__
    if profile.built_in:
        raise FlagShareError("The built-in profile is the app's own: every copy of the app has it.")
    body = profile.to_dict()
    body.pop("id", None)
    return {"format": FORMAT, "app": "RUMMAGED", "kind": "flag_profile", "app_version": __version__,
            "exported": time.strftime("%Y-%m-%d %H:%M"), "profile": body}


def export_profile(profile, out_path: Path) -> Path:
    """Write the profile (an id, or a Profile as it is) to one file (`out_path`, given the .rummagedflags ending if
    it lacks it)."""
    data = package(profile) if isinstance(profile, str) else package_of(profile)
    out_path = Path(out_path)
    if out_path.suffix != SUFFIX:
        out_path = out_path.with_name(out_path.name + SUFFIX)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    partial = out_path.with_name(out_path.name + ".part")
    partial.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    partial.replace(out_path)
    return out_path


# ---- reading and checking -----------------------------------------------------------------------------------

def read_file(path: Path) -> SharedProfile:
    path = Path(path)
    try:
        if path.stat().st_size > MAX_BYTES:
            raise FlagShareError(f"{path.name} is far larger than a flag profile can be.")
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise FlagShareError(f"{path.name} can't be read ({e}).")
    try:
        data = json.loads(text)
    except ValueError:
        raise FlagShareError(f"{path.name} isn't a flag profile file (not JSON).")
    return check(data, path.name)


def check(data, where: str = "The file") -> SharedProfile:
    """The profile in a file's content, every part checked (FlagShareError when it isn't a flag profile at all)."""
    from parameter_extractor import __version__, flag_rules, flag_settings
    if not isinstance(data, dict) or data.get("kind") != "flag_profile" or not isinstance(data.get("profile"), dict):
        raise FlagShareError(f"{where} isn't a flag profile file.")
    try:
        fmt = int(data.get("format", 0))
    except (TypeError, ValueError):
        fmt = 0
    if fmt > FORMAT:
        raise FlagShareError(f"This flag profile was written by a newer version of the app "
                             f"({data.get('app_version')}; this one is {__version__}). Update the app to import it.")
    body = data["profile"]
    left_out: List[str] = []
    name = " ".join(str(body.get("name") or "").split())[:80] or "Imported flags"

    groups = {}
    for gid, title in (body.get("groups") or {}).items() if isinstance(body.get("groups"), dict) else []:
        if isinstance(gid, str) and gid and isinstance(title, str) and title.strip():
            groups[gid[:60]] = title.strip()[:80]
    app_groups = {gid for gid, _ in flag_settings.GROUPS}

    rules, unusable = [], []
    for r in (body.get("rules") or [])[:MAX_RULES] if isinstance(body.get("rules"), list) else []:
        if not isinstance(r, dict) or not r.get("id"):
            continue
        rule = flag_rules.normal(r)
        if rule["type"] not in dict(flag_rules.TYPES):
            left_out.append(f"the rule '{rule.get('name') or rule['id']}' (a kind of rule this version doesn't have)")
            continue
        problem = flag_rules.problem(rule)
        if problem:
            unusable.append(f"{rule.get('name') or rule['id']}: {problem}")
        rules.append(rule)
    rule_ids = {r["id"] for r in rules}

    kinds = {}
    for kid, setting in (flag_settings.renamed(body.get("kinds")).items()
                         if isinstance(body.get("kinds"), dict) else []):
        if not isinstance(setting, dict):
            continue
        known = kid in flag_settings.CATALOGUE or (kid.startswith("rule.") and kid[5:] in rule_ids)
        if not known:
            left_out.append(f"the settings of the flag '{kid}' (a flag this version doesn't raise)")
            continue
        clean = {}
        if setting.get("shown") in flag_settings.SHOWN:
            clean["shown"] = setting["shown"]
        if isinstance(setting.get("label"), str) and setting["label"].strip():
            clean["label"] = setting["label"].strip()[:120]
        if isinstance(setting.get("group"), str) and (setting["group"] in groups or setting["group"] in app_groups):
            clean["group"] = setting["group"]
        if clean:
            kinds[kid] = clean

    conditions = {}
    for key, value in (body.get("conditions") or {}).items() if isinstance(body.get("conditions"), dict) else []:
        c = flag_settings.CONDITIONS.get(key)
        if c is None:
            left_out.append(f"the condition '{key}' (one this version doesn't have)")
            continue
        if c.choices:
            if value in c.choices:
                conditions[key] = value
            continue
        try:
            if isinstance(c.default, bool) != isinstance(value, bool) or isinstance(value, (dict, list)):
                raise TypeError
            number = type(c.default)(value)
            if c.maximum > c.minimum and not c.minimum <= number <= c.maximum:
                left_out.append(f"the condition '{key}' (its value {value} is outside {c.minimum:g} to "
                                f"{c.maximum:g})")
                continue
            conditions[key] = number
        except (TypeError, ValueError):
            left_out.append(f"the condition '{key}' (its value '{value}' isn't a {type(c.default).__name__})")

    return SharedProfile(name=name, kinds=kinds, conditions=conditions, groups=groups, rules=rules,
                         app_version=str(data.get("app_version") or ""), exported=str(data.get("exported") or ""),
                         left_out=left_out, unusable_rules=unusable)


# ---- import -------------------------------------------------------------------------------------------------

def free_name(name: str) -> str:
    """`name`, or '<name> (imported)', '<name> (imported 2)', ... when one of the profiles has it."""
    from parameter_extractor import flag_settings
    taken = {p.name for p in flag_settings.profiles()}
    if name not in taken:
        return name
    out, n = f"{name} (imported)", 2
    while out in taken:
        out, n = f"{name} (imported {n})", n + 1
    return out


def install(shared: SharedProfile, name: Optional[str] = None, replace: str = "", use: bool = False) -> Imported:
    """Add the profile (under a free id), or put it in place of the user's own profile `replace`."""
    from parameter_extractor import flag_settings
    from parameter_extractor.flag_settings import Profile
    every = flag_settings.profiles()
    own = [p for p in every if not p.built_in]
    active = flag_settings.active_id()
    backup = None
    if replace:
        old = next((p for p in own if p.id == replace), None)
        if old is None:
            raise FlagShareError(f"There's no flag profile of yours with the id '{replace}' to replace.")
        backups = flag_settings._path().parent / "flag_profile_backups"
        backups.mkdir(parents=True, exist_ok=True)
        backup = backups / f"{old.id}_{time.strftime('%Y%m%d-%H%M%S')}.json"
        backup.write_text(json.dumps(old.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
        pid, chosen = old.id, (name or "").strip() or old.name
    else:
        chosen = (name or "").strip() or free_name(shared.name)
        pid = flag_settings.new_id(chosen, {p.id for p in every})
    profile = Profile(pid, chosen, dict(shared.kinds), dict(shared.conditions), dict(shared.groups),
                      [dict(r) for r in shared.rules])
    profiles = [profile if p.id == pid else p for p in own] if replace else own + [profile]
    flag_settings.save(profiles, pid if use else active)
    return Imported(pid, chosen, backup, list(shared.left_out), list(shared.unusable_rules))


def import_file(path: Path, name: Optional[str] = None, replace: str = "", use: bool = False) -> Imported:
    return install(read_file(path), name, replace, use)
