"""Sharing data packs between people (the user, 2026-11-29: export and import as simply as we can make it).

A data pack travels as ONE file, `<name>.rummagedpack` (a zip archive):

    manifest.json        what it is: the pack's id, name and description, the app version that wrote it, the
                         modules it bundles and the app's own modules it needs
    pack/...             the pack's folder as it is (pack.json, columns, steps, prompts and rules)
    modules/<id>/...     the user's own modules the pack links (the app's own ship with every copy of the app)
    remembered.json      optional: what the sender's reviews remembered for this pack -- columns, names of
                         variables and compounds, category edits (registry.py) -- so the receiver's runs write
                         those columns without asking again
    must_answer.json     optional: the sender's "Must answer" columns for the pack (parameter_checks.py)
    flag_profile.json    optional: a flag profile to use with the pack (flag_sharing.py; the same content as a
                         .rummagedflags file), checked on import and added beside the receiver's own profiles

Importing checks the file before anything is written (only JSON, Markdown and text files, no paths outside the
archive, a size limit; a pack the app can read; the app's own modules it needs present), then installs the pack in
the user's packs folder -- under a new id when that id is taken, or replacing the user's own pack of that id (kept
in <app data>/pack_backups/ first). A bundled module whose id is taken by a different module is installed under a
new id and the pack's references follow. Remembered entries join the registry without changing the receiver's own
decisions. A pack is data: nothing in it runs as code (formulas are read by formulas.py's whitelist), but its
prompts and rules are sent with the receiver's papers, so the import says to look them over.
"""
from __future__ import annotations

import json
import shutil
import tempfile
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Dict, List, Optional

SUFFIX = ".rummagedpack"
FORMAT = 1                                   # the file format; a newer one is refused with a plain message
ALLOWED = {".json", ".md", ".txt", ".csv"}   # what a pack is made of
MAX_BYTES = 50 * 1024 * 1024                 # unpacked, all files together
MAX_FILES = 3000
SKIP = {"__pycache__", ".DS_Store"}


class PackShareError(ValueError):
    """A plain message for the person: why the file can't be exported or imported."""


@dataclass
class PackageInfo:
    pack_id: str
    label: str
    description: str
    app_version: str
    exported: str
    modules: List[dict]                       # bundled: [{id, label}]
    app_modules: List[str]                    # the app's own modules it links
    remembered: Dict[str, int]                # counts: columns, names, compounds, categories
    must_answer: List[str]
    path: Optional[Path] = None
    flag_profile: str = ""                    # the bundled flag profile's name ('' = none)


@dataclass
class ImportResult:
    pack_id: str
    label: str
    folder: Path
    replaced_backup: Optional[Path] = None
    modules_added: List[str] = field(default_factory=list)
    modules_renamed: Dict[str, str] = field(default_factory=dict)
    modules_reused: List[str] = field(default_factory=list)
    remembered_added: int = 0
    must_answer: int = 0
    problems: List[str] = field(default_factory=list)     # the pack check's errors and warnings
    flag_profile: Optional[object] = None                 # flag_sharing.Imported, when its profile was added


# ---- export -------------------------------------------------------------------------------------------------

def _files(folder: Path):
    for path in sorted(folder.rglob("*")):
        if path.is_file() and not any(part in SKIP or part.startswith(".") for part in path.relative_to(folder).parts):
            yield path


def _remembered(pack_id: str, registry_path: Optional[Path]) -> dict:
    """What the registry remembers for this pack (not the entries every pack shares)."""
    if not registry_path or not Path(registry_path).is_file():
        return {}
    data = json.loads(Path(registry_path).read_text())
    aliases = {k: {"column": c, "label": data.get("alias_labels", {}).get(k, "")}
               for k, c in data.get("aliases", {}).items() if data.get("alias_areas", {}).get(k) == pack_id}
    names = {k.split(":", 1)[1].split(" ", 1)[-1].lower() for k in aliases if k.startswith("species:")}
    out = {"columns": {c: {k: v for k, v in info.items() if k != "pack"}
                       for c, info in data.get("columns", {}).items() if info.get("pack") == pack_id},
           "aliases": aliases,
           "compounds": data.get("compounds", {}).get(pack_id, {}),
           "categories": data.get("categories", {}).get(pack_id, {}),
           "species_ids": {cid: n for cid, n in data.get("species_ids", {}).items() if str(n).lower() in names}}
    return {k: v for k, v in out.items() if v}


def counts(remembered: dict) -> Dict[str, int]:
    cats = remembered.get("categories", {})
    return {"columns": len(remembered.get("columns", {})), "names": len(remembered.get("aliases", {})),
            "compounds": len(remembered.get("compounds", {})),
            "categories": len(cats.get("added", [])) + len(cats.get("changed", {}))}


def export_pack(pack_id: str, out_path: Path, remembered: bool = True, must_answer: bool = True,
                registry_path: Optional[Path] = None, flag_profile: str = "") -> Path:
    """Write the data pack `pack_id` to one file (`out_path`, given the .rummagedpack ending if it lacks it), with
    the user's flag profile `flag_profile` when one is given."""
    from parameter_extractor import __version__, modules, packs, parameter_checks
    pack = packs.available(include_template=True).get(pack_id)
    if pack is None:
        raise PackShareError(f"There's no data pack '{pack_id}'.")
    out_path = Path(out_path)
    if out_path.suffix != SUFFIX:
        out_path = out_path.with_name(out_path.name + SUFFIX)
    linked = modules.resolve(list(pack.own_manifest.modules))
    own = [m for m in linked if m.folder.parent == modules.user_modules_dir()]
    from parameter_extractor.registry import default_registry_path
    kept = _remembered(pack.id, registry_path or default_registry_path()) if remembered else {}
    marked = sorted(parameter_checks._load_markings().get(pack.id, [])) if must_answer else []
    flags = None
    if flag_profile:
        from parameter_extractor import flag_sharing
        try:
            flags = flag_sharing.package(flag_profile)
        except flag_sharing.FlagShareError as e:
            raise PackShareError(str(e))
    manifest = {"format": FORMAT, "app": "RUMMAGED", "app_version": __version__,
                "exported": time.strftime("%Y-%m-%d %H:%M"),
                "pack": {"id": pack.id, "label": pack.label, "description": pack.manifest.description},
                "modules": [{"id": m.id, "label": m.label} for m in own],
                "app_modules": [m.id for m in linked if m not in own],
                "remembered": counts(kept), "must_answer": marked}
    if flags:
        manifest["flag_profile"] = {"name": flags["profile"]["name"]}
    out_path.parent.mkdir(parents=True, exist_ok=True)
    partial = out_path.with_name(out_path.name + ".part")
    with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False))
        for path in _files(pack.folder):
            z.write(path, f"pack/{path.relative_to(pack.folder).as_posix()}")
        for m in own:
            for path in _files(m.folder):
                z.write(path, f"modules/{m.id}/{path.relative_to(m.folder).as_posix()}")
        if kept:
            z.writestr("remembered.json", json.dumps(kept, indent=2, ensure_ascii=False))
        if marked:
            z.writestr("must_answer.json", json.dumps(marked, indent=2))
        if flags:
            z.writestr("flag_profile.json", json.dumps(flags, indent=2, ensure_ascii=False))
    partial.replace(out_path)
    return out_path


# ---- reading and checking a file ------------------------------------------------------------------------------

def _safe_members(z: zipfile.ZipFile) -> List[zipfile.ZipInfo]:
    members, total = [], 0
    for info in z.infolist():
        if info.is_dir():
            continue
        name = PurePosixPath(info.filename)
        if info.filename.startswith(("/", "\\")) or "\\" in info.filename or ".." in name.parts \
                or (name.parts and ":" in name.parts[0]):
            raise PackShareError(f"The file holds a path that isn't allowed ({info.filename}).")
        top = name.parts[0]
        if len(name.parts) == 1 and top not in ("manifest.json", "remembered.json", "must_answer.json",
                                                        "flag_profile.json"):
            raise PackShareError(f"The file holds something a data pack doesn't have ({info.filename}).")
        if len(name.parts) > 1 and top not in ("pack", "modules"):
            raise PackShareError(f"The file holds something a data pack doesn't have ({info.filename}).")
        if name.suffix.lower() not in ALLOWED:
            raise PackShareError(f"The file holds a {name.suffix or 'nameless'} file ({info.filename}); a data "
                                 f"pack is only JSON, Markdown and text files.")
        total += info.file_size
        members.append(info)
    if len(members) > MAX_FILES or total > MAX_BYTES:
        raise PackShareError("The file is far larger than a data pack can be.")
    return members


def _open(path: Path) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as e:
        raise PackShareError(f"{Path(path).name} isn't a data pack file ({e}).")


def read_package(path: Path) -> PackageInfo:
    """What a .rummagedpack file holds, checked; PackShareError with a plain message if it can't be imported."""
    from parameter_extractor import __version__
    with _open(path) as z:
        _safe_members(z)
        try:
            m = json.loads(z.read("manifest.json"))
        except (KeyError, ValueError):
            raise PackShareError(f"{Path(path).name} isn't a data pack file (no manifest).")
        if "pack/pack.json" not in z.namelist():
            raise PackShareError(f"{Path(path).name} has no data pack in it (no pack.json).")
    if int(m.get("format", 0)) > FORMAT:
        raise PackShareError(f"This data pack was written by a newer version of the app ({m.get('app_version')}; "
                             f"this one is {__version__}). Update the app to import it.")
    p = m.get("pack", {})
    return PackageInfo(pack_id=p.get("id", ""), label=p.get("label", ""), description=p.get("description", ""),
                       app_version=m.get("app_version", ""), exported=m.get("exported", ""),
                       modules=m.get("modules", []), app_modules=m.get("app_modules", []),
                       remembered=m.get("remembered", {}), must_answer=m.get("must_answer", []), path=Path(path),
                       flag_profile=str((m.get("flag_profile") or {}).get("name") or ""))


def missing_app_modules(info: PackageInfo) -> List[str]:
    from parameter_extractor import modules
    known = set(modules.available()) | set(modules.core())
    return [m for m in info.app_modules if modules.canonical_id(m) not in known]


def free_id(pack_id: str) -> str:
    """`pack_id`, or `<id>_2`, `<id>_3`, ... when it's taken."""
    from parameter_extractor import packs
    taken = set(packs.available(include_template=True))
    if pack_id not in taken and not (packs.user_packs_dir() / pack_id).exists():
        return pack_id
    stem = pack_id[:36]
    n = 2
    while f"{stem}_{n}" in taken or (packs.user_packs_dir() / f"{stem}_{n}").exists():
        n += 1
    return f"{stem}_{n}"


def is_users_pack(pack_id: str) -> bool:
    from parameter_extractor import packs
    pack = packs.available(include_template=True).get(pack_id)
    return pack is not None and pack.folder.parent == packs.user_packs_dir()


# ---- import -------------------------------------------------------------------------------------------------

def _same_folder(a: Path, b: Path) -> bool:
    files_a = {p.relative_to(a).as_posix(): p.read_bytes() for p in _files(a)}
    files_b = {p.relative_to(b).as_posix(): p.read_bytes() for p in _files(b)}
    return files_a == files_b


def _free_module_id(mid: str) -> str:
    from parameter_extractor import modules
    taken = set(modules.available()) | set(modules.core())
    n = 2
    while f"{mid}_{n}" in taken or (modules.user_modules_dir() / f"{mid}_{n}").exists():
        n += 1
    return f"{mid}_{n}"


def _install_modules(unpacked: Path, result: ImportResult) -> None:
    """The bundled modules: new ones installed, identical ones reused, a different module of the same id installed
    under a new id (result.modules_renamed; the pack's references are rewritten by the caller)."""
    from parameter_extractor import modules
    bundled = sorted(p for p in (unpacked / "modules").glob("*") if p.is_dir()) if (unpacked / "modules").is_dir() else []
    have = {**modules.available(), **modules.core()}
    for folder in bundled:
        mid = folder.name
        if mid in have and have[mid].folder.parent == modules.user_modules_dir() and _same_folder(folder, have[mid].folder):
            result.modules_reused.append(mid)
        elif mid in have or (modules.user_modules_dir() / mid).exists():
            result.modules_renamed[mid] = _free_module_id(mid)
    for folder in bundled:
        mid = folder.name
        if mid in result.modules_reused:
            continue
        new = result.modules_renamed.get(mid, mid)
        manifest = json.loads((folder / "module.json").read_text())
        needs = [result.modules_renamed.get(n, n) for n in manifest.get("needs", [])]
        if new != mid or needs != manifest.get("needs", []):     # as sent otherwise (a later import finds it the same)
            manifest.update(id=new, needs=needs)
            (folder / "module.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
        target = modules.user_modules_dir() / new
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(folder, target)
        result.modules_added.append(new)
    modules.clear_cache()                             # the new modules found from now on


def _merge_remembered(kept: dict, pack_id: str, registry_path: Path) -> int:
    """The sender's remembered entries for the pack, added where the receiver has none of their own."""
    from parameter_extractor.registry import STANDARD, VariableRegistry
    reg = VariableRegistry(registry_path, pack_id)
    store, n = reg._store, 0
    for column, info in kept.get("columns", {}).items():
        if column in store.columns:
            if not reg.in_scope(reg.column_area(column)):     # another pack's: now both use it (as add_column does)
                store.columns[column]["pack"] = STANDARD
                n += 1
        elif not reg.is_known_column(column):
            store.columns[column] = {**info, "pack": pack_id}
            n += 1
    for key, entry in kept.get("aliases", {}).items():
        if key not in store.aliases:
            store.aliases[key] = entry["column"]
            store.alias_areas[key] = pack_id
            if entry.get("label"):
                store.alias_labels.setdefault(key, entry["label"])
            n += 1
        elif store.aliases[key] == entry["column"] and not reg.in_scope(reg.alias_area(key)):
            store.alias_areas[key] = STANDARD
            n += 1
    compounds = store.compounds.setdefault(pack_id, {})
    for name, info in kept.get("compounds", {}).items():
        if name not in compounds:
            compounds[name] = info
            n += 1
    if not compounds:
        store.compounds.pop(pack_id, None)
    if kept.get("categories") and not store.categories.get(pack_id):
        store.categories[pack_id] = kept["categories"]
        n += 1
    for cid, name in kept.get("species_ids", {}).items():
        store.species_ids.setdefault(cid, name)
    reg._changed = True
    reg.save()
    return n


def import_pack(path: Path, new_id: Optional[str] = None, label: Optional[str] = None, replace: bool = False,
                remembered: bool = True, must_answer: bool = True,
                registry_path: Optional[Path] = None, flag_profile: bool = True,
                use_flag_profile: bool = False) -> ImportResult:
    """Install the data pack in a .rummagedpack file. `new_id` (default: the pack's own) must be free, unless
    `replace` and it is one of the user's packs (kept in pack_backups first). A bundled flag profile is added beside
    the user's own (`flag_profile`), and made the one in use with `use_flag_profile`. PackShareError when it can't."""
    from parameter_extractor import packs, parameter_checks
    from parameter_extractor.pack_editing import PackDraft, check
    from parameter_extractor.registry import default_registry_path
    info = read_package(path)
    missing = missing_app_modules(info)
    if missing:
        raise PackShareError(f"The data pack links modules this version of the app doesn't have "
                             f"({', '.join(missing)}); it was written by version {info.app_version}. Update the app "
                             f"to import it.")
    pack_id = new_id or info.pack_id
    if not packs.PACK_ID.fullmatch(pack_id or ""):
        raise PackShareError(f"'{pack_id}' isn't a usable id: lower-case letters, digits and '_', starting with a "
                             f"letter.")
    taken = pack_id in packs.available(include_template=True) or (packs.user_packs_dir() / pack_id).exists()
    if taken and not (replace and is_users_pack(pack_id)):
        raise PackShareError(f"A data pack with the id '{pack_id}' already exists"
                             + ("" if is_users_pack(pack_id) else " (one of the app's own)") + ".")
    with tempfile.TemporaryDirectory() as tmp:
        unpacked = Path(tmp)
        with _open(path) as z:
            for member in _safe_members(z):
                z.extract(member, unpacked)
        manifest_path = unpacked / "pack" / "pack.json"
        manifest = json.loads(manifest_path.read_text())
        try:
            packs.PackManifest.model_validate(manifest)
        except Exception as e:
            raise PackShareError(f"The data pack in the file can't be read by this version of the app ({e}).")
        shared = None                                 # the flag profile checked before anything is written
        if flag_profile and (unpacked / "flag_profile.json").is_file():
            from parameter_extractor import flag_sharing
            try:
                shared = flag_sharing.check(json.loads((unpacked / "flag_profile.json").read_text()),
                                            "The data pack's flag profile")
            except (ValueError, flag_sharing.FlagShareError) as e:
                raise PackShareError(str(e) if isinstance(e, flag_sharing.FlagShareError)
                                     else "The data pack's flag profile can't be read.")
        result = ImportResult(pack_id=pack_id, label=(label or manifest.get("label") or pack_id).strip(),
                              folder=packs.user_packs_dir() / pack_id)
        _install_modules(unpacked, result)
        renamed = result.modules_renamed
        manifest.update(id=pack_id, label=result.label, is_template=False,
                        modules=[renamed.get(m, m) for m in manifest.get("modules", [])])
        if manifest.get("module_settings"):
            manifest["module_settings"] = {renamed.get(k, k): v for k, v in manifest["module_settings"].items()}
        manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
        if taken:                                     # replacing the user's own pack: kept first
            backups = packs.user_packs_dir().parent / "pack_backups"
            backups.mkdir(parents=True, exist_ok=True)
            result.replaced_backup = backups / f"{pack_id}_{time.strftime('%Y%m%d-%H%M%S')}"
            shutil.move(str(result.folder), str(result.replaced_backup))
        result.folder.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(unpacked / "pack", result.folder)
        registry = Path(registry_path or default_registry_path())
        kept = json.loads((unpacked / "remembered.json").read_text()) if (unpacked / "remembered.json").is_file() \
            else {}
        if remembered and kept:
            result.remembered_added = _merge_remembered(kept, pack_id, registry)
        if must_answer and info.must_answer:
            mine = parameter_checks._load_markings().get(pack_id, [])
            parameter_checks.set_marked(pack_id, list(mine) + list(info.must_answer))
            result.must_answer = len(info.must_answer)
        if shared is not None:
            from parameter_extractor import flag_sharing
            result.flag_profile = flag_sharing.install(shared, use=use_flag_profile)
    try:
        result.problems = [f"{p.level}: {p.where}: {p.message}" for p in check(PackDraft.load(result.folder))
                           if p.level in ("error", "warning")]
    except Exception as e:                            # the check is advice; the pack is installed
        result.problems = [f"error: the pack's check couldn't run ({type(e).__name__}: {e})"]
    return result
