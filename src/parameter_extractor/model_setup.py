"""Setting up a local model in a few clicks (Models window, Set up a local model; the user, 2026-12-13: "quick setup of a
local model based on recommendations for the user's hardware").

- ADVICE: the models measured with this app (docs/local_model_notes.md), each with the GPU memory it needs, what it
  did on the test paper (eder1994) and the settings that worked best; `recommend(gpu_gb)` orders them for a computer.
- `pull`: downloads a model through Ollama (/api/pull), reporting progress.
- `check_fit`: loads the model at a few context lengths and asks Ollama how much of it is on the GPU (/api/ps), as was
  done by hand on the laptop (issue 19): the longest context held entirely on the GPU wins.
- `make_profile`: the server connection (reused when one has the same address) and a profile with the advice's
  per-step settings.

Ollama only: OpenAI-compatible servers (LM Studio, vLLM, ...) have no download or memory report.
"""
from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

from parameter_extractor import errors, local_models
from parameter_extractor import model_profiles as mp

MIN_CONTEXT = 32768             # eder1994's chemistry request alone is ~22K tokens; less leaves no room for answers
CONTEXTS = (131072, 65536, MIN_CONTEXT)


@dataclass
class Advice:
    name: str                   # as Ollama names it
    size_gb: float              # the download (and roughly the memory of the model itself)
    min_gpu_gb: float           # GPU memory it needs at a useful context, measured
    vision: bool
    quality: str                # one line: how it did on the test paper
    note: str = ""              # the catch, if any
    thinking: str = "model"     # the model's own setting (ServerModel.thinking)
    reasoning: Dict[str, str] = field(default_factory=dict)        # per role / step (Profile.reasoning)
    output_caps: Dict[str, int] = field(default_factory=dict)
    temperatures: Dict[str, float] = field(default_factory=dict)


# best first (on the test paper); every number is from a measured run (local_model_notes.md, history 2026-12)
ADVICE: List[Advice] = [
    Advice("qwen3.8:27b", 17.7, 22, False,
           "99.5% of the test paper's values in 4.3 min (RTX 3090, 24 GB); an exoplanet paper read well too.",
           thinking="off"),
    Advice("gemma3:27b", 17.4, 22, True,   # 88% on the GPU at 21.5 GB (M2 laptop, limit raised)
           "88.9% of the test paper's values in about 18 min (RTX 3090); reads table and figure images.",
           note="Its paper details can repeat themselves at temperature 0: they get 1.0 here.",
           temperatures={"metadata": 1.0}),
    Advice("gpt-oss:20b", 13.8, 15, False,
           "54.5% of the test paper's values (M2 laptop, 24 GB): most conditions, no compound amounts.",
           note="Its chemistry step found nothing on the test paper: expect to fill those values by hand.",
           reasoning={"structure_planner": "low", "chemistry": "low", "*": "medium"},
           output_caps={"*": 20000}),
    Advice("gemma3:12b", 8.2, 10, True,
           "31 of 42 rows of the test paper, with yields under the wrong names (M2 laptop, 33 min).",
           note="A starting point on a small computer, not a replacement for review."),
]


def advice(name: str) -> Optional[Advice]:
    return next((a for a in ADVICE if a.name == name), None)


def verdict(a: Advice, gpu_gb: Optional[float], at_least: bool = False) -> str:
    """'fits' | 'tight' (the model fits, a long context may not: the fit check decides) | 'too large' | 'unknown'.
    `at_least`: gpu_gb is a lower bound (measured with a model that fit entirely): more may fit -> 'unknown'."""
    if not gpu_gb:
        return "unknown"
    if gpu_gb >= a.min_gpu_gb:
        return "fits"
    if at_least:
        return "unknown"
    return "tight" if gpu_gb >= a.size_gb + 1 else "too large"


def recommend(gpu_gb: Optional[float], at_least: bool = False) -> List[tuple]:
    """[(Advice, verdict)] best first; the first that fits is the recommendation."""
    return [(a, verdict(a, gpu_gb, at_least)) for a in ADVICE]


def recommended(gpu_gb: Optional[float], at_least: bool = False) -> Optional[Advice]:
    return next((a for a, v in recommend(gpu_gb, at_least) if v == "fits"), None)


# ---- talking to Ollama -------------------------------------------------------------------------------------------------

def _settings(url: str, kind: str = "ollama", timeout: int = 30) -> local_models.LocalSettings:
    return local_models.LocalSettings(kind=kind, url=url, timeout_sec=timeout)


def _post(url: str, path: str, body: dict, timeout: int = 600) -> dict:
    local = _settings(url)
    req = urllib.request.Request(local_models._endpoint(local, path), data=json.dumps(body).encode(),
                                 headers=local_models._headers(local))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        raise errors.PipelineError(f"Ollama answered {e.code}: {local_models._error_text(e)}") from None
    except (urllib.error.URLError, OSError) as e:
        raise local_models._unreachable(local, e) from None
    if data.get("error"):
        raise errors.PipelineError(f"Ollama: {data['error']}")
    return data


def server_version(url: str) -> Optional[str]:
    """Ollama's version, or None when nothing answers there."""
    try:
        return local_models._get_json(_settings(url), "/api/version", timeout=4).get("version") or "?"
    except Exception:
        return None


def installed(url: str) -> List[str]:
    try:
        return [m["name"] for m in local_models.list_models(_settings(url))]
    except Exception:
        return []


def installed_sizes(url: str) -> Dict[str, float]:
    """name -> bytes of the models downloaded there (/api/tags); {} when nothing answers."""
    try:
        return {m.get("name") or m.get("model"): float(m.get("size") or 0)
                for m in local_models._get_json(_settings(url), "/api/tags").get("models", [])}
    except Exception:
        return {}


def pull(url: str, name: str, on_progress: Callable[[int, int, str], None] = lambda done, total, status: None,
         cancel: Optional[threading.Event] = None) -> None:
    """Downloads `name` through Ollama; on_progress(bytes done, bytes in all, status). A cancelled download stops
    (Ollama keeps what arrived: a new pull goes on from there)."""
    local = _settings(url)
    req = urllib.request.Request(local_models._endpoint(local, "/api/pull"),
                                 data=json.dumps({"model": name, "stream": True}).encode(),
                                 headers=local_models._headers(local))
    parts: Dict[str, tuple] = {}
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            for line in r:
                if cancel is not None and cancel.is_set():
                    raise errors.RunCancelledError()
                if not line.strip():
                    continue
                data = json.loads(line)
                if data.get("error"):
                    raise errors.PipelineError(f"Ollama couldn't download {name}: {data['error']}")
                if data.get("digest") and data.get("total"):
                    parts[data["digest"]] = (int(data.get("completed") or 0), int(data["total"]))
                on_progress(sum(d for d, _t in parts.values()), sum(t for _d, t in parts.values()),
                            data.get("status", ""))
    except urllib.error.HTTPError as e:
        raise errors.PipelineError(f"Ollama answered {e.code}: {local_models._error_text(e)}") from None
    except (urllib.error.URLError, OSError) as e:
        raise local_models._unreachable(local, e) from None


@dataclass
class Fit:
    model: str
    context: Optional[int]                   # the longest context held entirely on the GPU (None: not even the least)
    tried: Dict[int, float] = field(default_factory=dict)    # context -> share on the GPU (0..1)
    size_gb: Dict[int, float] = field(default_factory=dict)  # context -> memory the loaded model takes

    def describe(self) -> str:
        if self.context:
            return f"fits on the GPU with a {self.context // 1024}K context ({self.size_gb[self.context]:.1f} GB)"
        least = min(self.tried) if self.tried else MIN_CONTEXT
        share = self.tried.get(least)
        return (f"doesn't fit: {share:.0%} on the GPU even at {least // 1024}K (the rest on the CPU, several times "
                f"slower)" if share is not None else "couldn't be measured")


def check_fit(url: str, name: str, contexts=CONTEXTS, on_progress: Callable[[str], None] = lambda text: None,
              cancel: Optional[threading.Event] = None) -> Fit:
    """Loads `name` at each context (longest first) until all of it is on the GPU; unloads it afterwards."""
    fit = Fit(name, None)
    try:
        for context in sorted(contexts, reverse=True):
            if cancel is not None and cancel.is_set():
                raise errors.RunCancelledError()
            on_progress(f"Loading {name} with a {context // 1024}K context…")
            _post(url, "/api/generate", {"model": name, "prompt": "OK", "stream": False, "keep_alive": "2m",
                                         "options": {"num_ctx": context, "num_predict": 1}})
            loaded = [m for m in local_models._get_json(_settings(url), "/api/ps").get("models", [])
                      if m.get("name") == name or m.get("model") == name]
            if not loaded:
                continue
            size = float(loaded[0].get("size") or 0)
            share = 1.0 - local_models.spill_of(loaded[0])
            fit.tried[context], fit.size_gb[context] = share, size / 1e9
            if share >= 0.999:
                fit.context = context
                break
    finally:
        try:
            _post(url, "/api/generate", {"model": name, "keep_alive": 0}, timeout=60)
        except Exception:
            pass
    return fit


# ---- another computer's graphics memory (the user, 2026-12-13: "Check again" should find it for a newer user) ---------
# Ollama has no hardware report; /api/ps says how much of each loaded model is in GPU memory. A model that doesn't
# all fit fills the GPU, so what of it is there is about what the GPU can hold for models (the memory the advice's
# min_gpu_gb counts, already less Ollama's reserve); one that all fits says "at least this much".

GIB = 2 ** 30
PROBE_CONTEXTS = (131072, 65536)       # long enough that most models outgrow a GPU; the shorter if the longer fails


@dataclass
class GpuReading:
    gb: Optional[float]                # None: not found
    at_least: bool = False             # a lower bound (everything loaded fit)
    how: str = ""                      # one line for the setup page

    def describe(self) -> str:
        if not self.gb:
            return self.how
        return (f"At least {self.gb:.0f} GB" if self.at_least else f"About {self.gb:.0f} GB") + f" ({self.how})."


def _ps(url: str) -> List[dict]:
    return local_models._get_json(_settings(url), "/api/ps", timeout=10).get("models", []) or []


def _from_loaded(models: List[dict]) -> Optional[GpuReading]:
    """What the loaded models say: one spilling -> the GPU's capacity (all loaded models share it); else a floor."""
    if not models:
        return None
    vram = sum(float(m.get("size_vram") or 0) for m in models) / GIB
    names = ", ".join(m.get("name") or m.get("model") or "?" for m in models)
    if any(local_models.spill_of(m) > 0.01 for m in models):
        return GpuReading(vram, False, f"measured: {names} loaded there, part of it on the CPU")
    return GpuReading(vram, True, f"{names} loaded there, all of it on the GPU")


def read_gpu(url: str, sizes: Dict[str, float], probe: bool = True,
             on_progress: Callable[[str], None] = lambda text: None,
             cancel: Optional[threading.Event] = None) -> GpuReading:
    """The GPU memory a model can use on the Ollama server at `url`. First what is loaded there now (nothing is
    unloaded: someone may be using it); with nothing loaded and `probe`, the largest installed model (`sizes`: name
    -> bytes, from /api/tags) is loaded for a moment at a long context and unloaded again."""
    try:
        now = _from_loaded(_ps(url))
    except Exception:
        return GpuReading(None, how="Ollama there didn't say how much graphics memory it has.")
    if now is not None:                   # loading another model could evict this one: what it says will do
        return now
    if not probe or not sizes:
        return GpuReading(None, how="Unknown until a model is downloaded there: enter it, or download a model and "
                                    "press Check again.")
    name = max(sizes, key=lambda n: sizes[n])
    reading = None
    try:
        for context in PROBE_CONTEXTS:
            if cancel is not None and cancel.is_set():
                raise errors.RunCancelledError()
            on_progress(f"Measuring its graphics memory: loading {name} for a moment…")
            try:
                _post(url, "/api/generate", {"model": name, "prompt": "OK", "stream": False, "keep_alive": "1m",
                                             "options": {"num_ctx": context, "num_predict": 1}}, timeout=300)
            except errors.PipelineError:
                continue                  # too large for its memory at this context: the shorter one
            loaded = [m for m in _ps(url) if (m.get("name") or m.get("model")) == name]
            if loaded:
                r = _from_loaded(loaded)
                reading = GpuReading(r.gb, r.at_least,
                                     f"measured with {name}" + (", all of it on the GPU" if r.at_least else ""))
                break
    except errors.RunCancelledError:
        raise
    except Exception:
        reading = None
    finally:
        try:
            _post(url, "/api/generate", {"model": name, "keep_alive": 0}, timeout=60)
        except Exception:
            pass
    return reading or GpuReading(None, how=f"Couldn't measure it with {name}: enter it.")


# ---- the profile ----------------------------------------------------------------------------------------------------------

def server_for(store: mp.ModelStore, url: str, name: str = "") -> mp.Connection:
    """The store's Ollama connection at `url`, or a new one."""
    want = url.rstrip("/").lower()
    for conn in store.connections.values():
        if conn.kind == "ollama" and conn.url.rstrip("/").lower() == want:
            return conn
    return store.add_connection(name or "Ollama", "ollama", url)


def make_profile(store: mp.ModelStore, url: str, model: str, context: int, vision: Optional[bool] = None,
                 label: str = "", server_name: str = "") -> mp.Profile:
    """A profile running every step on `model` at `url`, with the advice's settings for it (none for a model the app
    has no advice for)."""
    a = advice(model)
    conn = server_for(store, url, server_name)
    conn.models[model] = mp.ServerModel(context=int(context), vision=bool(a.vision if vision is None and a else vision),
                                        thinking=a.thinking if a else "model")
    p = store.add_profile(label or f"{model} on {conn.name}", conn.id)
    p.roles = {role: model for role, _label in mp.ROLES}
    if a is not None:
        p.reasoning, p.output_caps, p.temperatures = dict(a.reasoning), dict(a.output_caps), dict(a.temperatures)
    p.description = "Set up from the app's recommendations" + (f": {a.quality}" if a else ".")
    store.update(p)
    return p
