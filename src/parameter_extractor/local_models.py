"""
Locally hosted models: the app's steps answered by a model running on the user's own machine or
network instead of the Anthropic API. Two kinds of server:

- "ollama"  -- Ollama's own API (POST /api/chat). The only way to set the context length per request (`num_ctx`);
               Ollama's default (a few thousand tokens) would silently cut a paper off.
- "openai"  -- any OpenAI-compatible server (POST /v1/chat/completions): LM Studio, llama.cpp's llama-server, vLLM,
               ... The context length is the server's own setting; ours is only used to refuse a paper that won't fit.

Both are asked for a JSON answer constrained to the step's schema (Ollama `format`, OpenAI `response_format`
json_schema), and the schema (with its field descriptions) is also in the system prompt -- a grammar alone doesn't tell
the model what a field means. The answer is validated by the step's pydantic model as usual; a broken answer is asked
again once by api_client.call_structured.

What differs from an API run (RunConfig.__post_init__ switches these off): no prompt caching, batch mode or shared
cached instructions -- every step sends its own request with the paper. Table / figure images go only to models marked
as reading images. Requests to one server wait for each other (`parallel`, default 1: most local servers answer one
request at a time), so parallel steps, passes, queues and focused searches all work unchanged. Cost is $0; tokens
come from the server's reply. Every local run gets a `local_model` flag: results from an unvalidated local model.

Hosted services (`service_of`, by address; `PRESETS` are the Models window's ready-made connections): OpenAI gets
strict answer formats (`strict_schema`: every field required, optional ones nullable; `prune_nulls` removes those nulls
before the answer is read), max_completion_tokens, no temperature for its reasoning models and a prompt_cache_key per
paper; NVIDIA's hosted models get images under its size limit; Gemini's own
models keep their temperature. A rate limit or brief outage (429 / 5xx) is waited out and asked again, a quota for the
day stops the run with a plain message (`_send_with_retries`), and `per_minute` paces requests to a service's limit.
Cached input tokens are priced at the model's cached price. Any other address is a plain OpenAI-compatible server,
asked exactly as before.

Settings live in <app data>/local_models.json (`LocalSettings`): the server, each model's context length and whether it
reads images, and the user's model PROFILES (like Standard / Balanced / Economy: which model plans the rows, which
does the extraction steps, which suggests figure settings). A run carries them in RunConfig.local (a plain dict).
Plain HTTP via urllib -- no extra dependency. Nothing here is used unless RunConfig.provider == "local".
"""
from __future__ import annotations
import base64
import copy
import hashlib
import io
import json
import queue
import re
import threading
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Dict, List, Optional
from urllib.parse import urlparse

from parameter_extractor import errors

KINDS = {"ollama": "Ollama", "openai": "OpenAI-compatible server (LM Studio, llama.cpp, vLLM, ...)"}
DEFAULT_URLS = {"ollama": "http://localhost:11434", "openai": "http://localhost:1234"}
DEFAULT_CONTEXT = 32768

# ---- hosted services --------------------------------------------------------------------------------------------
# Services that speak the OpenAI API with differences of their own, known by their address (`service_of`); any other
# address is a plain OpenAI-compatible server and its requests are as they always were.
SERVICE_HOSTS = {"api.openai.com": "openai", "integrate.api.nvidia.com": "nvidia",
                 "generativelanguage.googleapis.com": "gemini", "openrouter.ai": "openrouter"}
SERVICE_NAMES = {"openai": "OpenAI", "nvidia": "NVIDIA", "gemini": "Google Gemini", "openrouter": "OpenRouter"}
# services whose listed models are free to use (rate-limited instead); their models get a price of 0
FREE_SERVICES = frozenset({"nvidia"})


def service_of(url: str) -> str:
    """'openai' / 'nvidia' / 'gemini' / 'openrouter' for those services' addresses, else ''."""
    return SERVICE_HOSTS.get((urlparse(url or "").hostname or "").lower(), "")


# ready-made connections (Models > Add a server): the address, how many requests at once and a minute, and a note.
# The models come from the service (Test connection).
PRESETS = {
    "openai": {"name": "OpenAI", "url": "https://api.openai.com/v1", "parallel": 4, "per_minute": 0,
               "suggest": {"model": "gpt-5.4-mini", "reasoning": "medium"},
               "note": "A key from platform.openai.com (API keys). Billed by OpenAI per token; prices of the models "
                       "the app knows are filled in."},
    "nvidia": {"name": "NVIDIA (free)", "url": "https://integrate.api.nvidia.com/v1", "parallel": 2,
               "per_minute": 35, "free": True, "suggest": {"model": "qwen/qwen4-35b-a3b"},
               "note": "A free key from build.nvidia.com (sign in, then Get API Key). Free for trying models, about "
                       "40 requests a minute; NVIDIA's terms allow prototyping, not production use."},
    "gemini": {"name": "Google Gemini (free tier)", "url": "https://generativelanguage.googleapis.com/v1beta/openai",
               "parallel": 1, "per_minute": 5, "free": True, "suggest": {"model": "gemini-flash-latest"},
               "note": "A free key from aistudio.google.com (Get API key). The free tier allows a few requests a "
                       "minute and a small number a day: enough for a paper or two a day. Google may use free-tier "
                       "requests to improve its products, and in the EU, the UK and Switzerland only the paid tier "
                       "may be used."},
    "gemini_paid": {"name": "Google Gemini (paid)", "url": "https://generativelanguage.googleapis.com/v1beta/openai",
                    "parallel": 4, "per_minute": 150, "suggest": {"model": "gemini-3.8-flash"},
                    "note": "A key from aistudio.google.com on a project with billing set up. Billed by Google per "
                            "token; prices of the models the app knows are filled in. Paid-tier requests aren't used "
                            "to improve Google's products."},
    "openrouter": {"name": "OpenRouter", "url": "https://openrouter.ai/api/v1", "parallel": 2, "per_minute": 18,
                   "note": "A key from openrouter.ai (Keys). Models ending in ':free' cost nothing (20 requests a "
                           "minute, 50 a day; more after buying credits); the others are billed at the listed "
                           "prices."},
}
# "suggest": the model a first profile on the service uses (model_profiles.ModelStore.suggested_profile), chosen
# from live runs of the reference papers: the one that read them best for the least.
# prices the app knows for OpenAI's models ($ per million tokens: input, output, cached input), matched by name or a
# dated snapshot of it ('gpt-5.4-mini-2026-03-17'); others are entered in the Models table
OPENAI_PRICES = {"gpt-5.4": (2.50, 15.00, 0.25), "gpt-5.4-mini": (0.75, 4.50, 0.075)}
# Google's paid tier (a free-tier connection's models are priced 0: Connection.free); prompts up to 200K tokens
GEMINI_PRICES = {"gemini-3.8-flash": (0.75, 3.75, 0.075), "gemini-3.6-flash": (0.75, 3.75, 0.075),
                 "gemini-flash-latest": (0.75, 3.75, 0.075), "gemini-3.5-flash-lite": (0.30, 2.50, 0.03),
                 "gemini-3.1-flash-lite": (0.25, 1.50, 0.025), "gemini-3-flash-preview": (0.50, 3.00, 0.05),
                 "gemini-3.1-pro-preview": (2.00, 12.00, 0.20), "gemini-2.5-flash-lite": (0.10, 0.40, 0.01)}


# Google's free tier: the models it covers (a free-tier key pays nothing for them); the others are paid only
GEMINI_FREE_TIER = frozenset({"gemini-3.8-flash", "gemini-3.6-flash", "gemini-flash-latest", "gemini-flash-lite-latest",
                              "gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3-flash-preview",
                              "gemini-2.5-flash-lite", "gemini-helium"})
FREE_TIER_SERVICES = frozenset({"gemini"})        # a key may or may not be on a free tier (Models: 'Free tier')
# paid-only models asked to tell a free-tier key from one with billing (`gemini_billed`)
GEMINI_PAID_ONLY = ("gemini-3.1-pro-preview", "gemini-pro-latest")


def preset_of(service: str, free: bool) -> str:
    """The ready-made settings a connection to `service` follows (its note, suggested model)."""
    if service == "gemini" and not free:
        return "gemini_paid"
    return service
SERVICE_CONTEXT = (("openai", r"gpt-5", 400_000), ("gemini", r"gemini", 1_048_576), ("nvidia", r"", 128_000))
SERVICE_VISION = (("openai", r"gpt-5|gpt-4\.1|gpt-4o"), ("gemini", r"gemini"))
# models a hosted service lists that don't answer chat requests
_NOT_CHAT = re.compile(r"embed|rerank|tts|whisper|transcri|dall-e|image|audio|realtime|moderation|speech|guard|"
                       r"reward|safety|retriev|clip|parse|ocr|sora|search|computer-use|babbage|davinci|aqa|"
                       r"lyria|genie|banana|robotics|live|translat|detector|pii|gliner|starcoder|calibration|"
                       r"codex|healthcare|customtools", re.I)
# OpenAI's pro models answer only through its Responses API, not chat completions
_NOT_CHAT_SERVICE = {"openai": re.compile(r"-pro(-\d{4}-\d\d-\d\d)?$")}
# profile keys: which model does what (RunConfig.model_for)
PROFILE_ROLES = [("structure_planner", "Plans the rows"), ("*", "Extraction steps"),
                 ("figure_planner", "Figure suggestions")]
# E1: the start every step of a paper shares (see send)
PAPER_FIRST_SYSTEM = ("You extract information from one scientific paper for a research dataset. The paper comes "
                      "first; the task, its instructions and the answer format follow in the next message. Report only "
                      "what the paper states.")
PAPER_HEADING = "THE PAPER (text, as extracted from its PDF):\n\n"
PAPER_IN_FIRST_MESSAGE = "[the paper: in the first message above]"
KEEP_ALIVE = "30m"           # Ollama keeps the model loaded between steps and papers (its default is 5 minutes)

FLAG_TEXT = ("Extracted with a locally hosted model ({models}). Local models aren't validated for this app the way the "
             "default Anthropic models are: check the values against the paper.")
HOSTED_FLAG_TEXT = ("Extracted with {models} on {server}. Models other than the default Anthropic ones aren't validated for "
                    "this app: check the values against the paper.")


def flag_text(config) -> str:
    """The paper flag of a run on a model server: local, or a hosted service (Models > Connections)."""
    local = config.local or {}
    models = ", ".join(models_used(config)) or "?"
    if local.get("name") and local.get("private") is False:
        return HOSTED_FLAG_TEXT.format(models=models, server=local["name"])
    return FLAG_TEXT.format(models=models)


# A broken-off or malformed answer is asked again (api_client); at temperature 0 the model writes the same answer
# again, so a repeating loop fails the step twice. The second attempt is sampled instead: gemma3:27b's paper details
# looped on 2 of 4 first attempts at 0.3-0.7 and on every attempt at 0; every sampled retry finished.
RETRY_TEMPERATURE = 0.7


def _temperature(ctx, stage: str = "") -> float:
    """The step's temperature (a profile's per role / step, temperature_for), else the profile's; 0 when it sets none
    (repeatable answers). A retry at 0 is sampled (RETRY_TEMPERATURE)."""
    from parameter_extractor.api_client import _streamed
    t = temperature_for((getattr(ctx.config, "local", None) or {}).get("temperatures"), stage)
    if t is None:
        t = getattr(ctx.config, "temperature", None)
    t = 0 if t is None else t
    return RETRY_TEMPERATURE if t == 0 and getattr(_streamed, "attempt", 1) > 1 else t


def server_cost(config, model: str, input_tokens: int, output_tokens: int, cached_tokens: int = 0):
    """$ for one request to a model server: the model's prices when set (Models > Connections); free on a private
    server; unknown (None) on a hosted one without prices. `input_tokens` excludes the `cached_tokens` the service
    read from its cache (charged at the cached price, else the input price)."""
    local = config.local or {}
    m = (local.get("models") or {}).get(model) or {}
    if m.get("price_input") is not None or m.get("price_output") is not None:
        cached_price = m.get("price_cached")
        cached_price = float(m.get("price_input") or 0) if cached_price is None else float(cached_price)
        return (input_tokens * float(m.get("price_input") or 0) + cached_tokens * cached_price
                + output_tokens * float(m.get("price_output") or 0)) / 1_000_000
    return None if local.get("private") is False else 0.0


@dataclass
class LocalModel:
    context: int = DEFAULT_CONTEXT          # tokens the model may hold (prompt + answer); Ollama's num_ctx
    vision: bool = False                     # reads images (table crops, figures)
    thinking: str = "model"                  # E2: "model" = as the model decides; "off" = Ollama's think: false;
    #                                          "low" / "medium" / "high": a reasoning level (gpt-oss ignores false)


REASONING_LEVELS = ("low", "medium", "high")


@dataclass
class LocalSettings:
    kind: str = "ollama"
    url: str = DEFAULT_URLS["ollama"]
    timeout_sec: int = 900                   # longest wait for the next piece of an answer (a long prompt is read first)
    parallel: int = 1                        # requests the server answers at once
    models: Dict[str, LocalModel] = field(default_factory=dict)
    profiles: Dict[str, Dict[str, str]] = field(default_factory=dict)   # name -> {role: model}
    reasoning: Dict[str, str] = field(default_factory=dict)  # the run's profile: role / step -> reasoning (reasoning_for)
    output_caps: Dict[str, int] = field(default_factory=dict)  # the run's profile: role / step -> output cap (output_cap_for)
    temperatures: Dict[str, float] = field(default_factory=dict)  # the run's profile: role / step -> temperature
    api_key: str = ""                        # OpenAI-compatible servers that want one (never saved to the file)
    per_minute: int = 0                      # requests a minute the service allows (0: no limit of the app's own)
    name: str = ""                           # the connection's name (messages)

    @property
    def service(self) -> str:
        return service_of(self.url) if self.kind == "openai" else ""

    @classmethod
    def from_dict(cls, d: Optional[dict]) -> "LocalSettings":
        d = dict(d or {})
        models = {name: LocalModel(**{k: v for k, v in (m or {}).items() if k in ("context", "vision", "thinking")})
                  for name, m in (d.pop("models", None) or {}).items()}
        known = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        return cls(models=models, **known)

    def to_dict(self, with_key: bool = True) -> dict:
        d = asdict(self)
        if not with_key:
            d.pop("api_key", None)
        return d

    def model(self, name: str) -> LocalModel:
        return self.models.get(name) or LocalModel()

    def profile_names(self) -> List[str]:
        return list(self.profiles)


def default_path() -> Path:
    from parameter_extractor.registry import default_registry_path
    return default_registry_path().with_name("local_models.json")


def load(path: Optional[Path] = None) -> LocalSettings:
    path = Path(path) if path else default_path()
    try:
        return LocalSettings.from_dict(json.loads(path.read_text()))
    except (OSError, ValueError, TypeError):
        return LocalSettings()


def save(local: LocalSettings, path: Optional[Path] = None) -> None:
    path = Path(path) if path else default_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(local.to_dict(with_key=False), indent=2))


# roles that aren't extraction steps: they don't take the extraction steps' ("*") reasoning
_OWN_ROLES = {"structure_planner", "metadata", "figure_planner", "equations", "triage"}


def for_step(settings: dict, stage: str):
    """A profile's per-step setting (reasoning, output cap) for a step: the step's own, else its role's
    (equations -> figure suggestions, an extraction step -> '*'); None when neither is set."""
    settings = settings or {}
    return settings.get(stage) or (settings.get("figure_planner") if stage == "equations" else None) \
        or (settings.get("*") if stage not in _OWN_ROLES else None) or None


def temperature_for(temperatures: Optional[Dict[str, float]], stage: str) -> Optional[float]:
    """A profile's temperature for a step on a server, as for_step resolves it -- but 0 counts as set (for_step treats
    a 0 as nothing); None: the profile's own temperature."""
    temperatures = temperatures or {}
    for key in (stage, "figure_planner" if stage == "equations" else None, "*" if stage not in _OWN_ROLES else None):
        if key is not None and temperatures.get(key) is not None:
            return float(temperatures[key])
    return None


def reasoning_for(reasoning: Dict[str, str], stage: str, model_setting: str = "model") -> str:
    """How a step reasons: the profile's level for the step or its role (for_step), else the model's own setting
    (LocalModel.thinking). "model" sends nothing, "off" Ollama's think: false, a level think / reasoning_effort."""
    return for_step(reasoning, stage) or model_setting or "model"


# Steps with a short answer get a cap on a server even when the profile sets none: the paper details wrote at most
# 878 tokens (reasoning included) in 23 local runs, and gemma3:27b at temperature 0 once wrote 471,000 characters of
# a repeating list into its `source` field (30 minutes) while the row plan waited behind it.
DEFAULT_OUTPUT_CAPS = {"metadata": 4096}


def output_cap_for(caps: Dict[str, int], stage: str) -> Optional[int]:
    """The longest answer the profile lets a step write on a server (for_step; else DEFAULT_OUTPUT_CAPS), or None
    (the profile's output cap and the step's own budget only). A thinking model's reasoning counts: a runaway answer
    (gpt-oss's chemistry step at medium, 64,000 tokens in 84 minutes on a laptop) then stops at the cap."""
    cap = for_step(caps, stage) or DEFAULT_OUTPUT_CAPS.get(stage)
    return int(cap) if cap else None


def model_for(local: dict, profile: str, stage: str) -> str:
    """The model a local profile gives a step: its own role, figure steps -> 'figure_planner', else '*'."""
    profiles = (local or {}).get("profiles") or {}
    chosen = profiles.get(profile) or (next(iter(profiles.values())) if profiles else {})
    if stage in chosen:
        return chosen[stage]
    if stage == "equations" and chosen.get("figure_planner"):
        return chosen["figure_planner"]
    if chosen.get("*"):
        return chosen["*"]
    raise errors.PipelineError(f"The local model profile '{profile}' names no model for the '{stage}' step. Choose "
                               f"models in Models > Model profiles….")


# ---- talking to the server ---------------------------------------------------------------------------------------

def _endpoint(local: LocalSettings, path: str) -> str:
    base = local.url.rstrip("/")
    if local.kind == "openai" and not re.search(r"/(v\d+[a-z0-9]*|openai)$", base):
        base += "/v1"
    return base + path


def _headers(local: LocalSettings, stage: str = "") -> dict:
    h = {"Content-Type": "application/json"}
    if local.api_key:
        h["Authorization"] = f"Bearer {local.api_key}"
    if stage:
        h["X-Parameter-Extractor-Step"] = stage       # shows in server logs; used by the tests' fake server
    return h


def _server_name(local: LocalSettings) -> str:
    if local.kind == "ollama":
        return "Ollama"
    if local.service:
        return local.name or SERVICE_NAMES.get(local.service, local.service)
    return "the local model server"


def _unreachable(local: LocalSettings, e) -> errors.PipelineError:
    name = _server_name(local)
    if local.service:
        return errors.PipelineError(f"Couldn't reach {name} at {local.url} ({getattr(e, 'reason', e)}). Check the "
                                    f"internet connection.")
    return errors.PipelineError(f"Couldn't reach {name} at {local.url} ({getattr(e, 'reason', e)}). Is it running? "
                                f"(Ollama: open the app, or run 'ollama serve'.) The address is in Models > "
                                f"Connections.")


def _get_json(local: LocalSettings, path: str, body: Optional[dict] = None, timeout: float = 15) -> dict:
    req = urllib.request.Request(_endpoint(local, path), headers=_headers(local),
                                 data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        name = _server_name(local) if local.service else "The local model server"
        raise errors.ApiRequestError(f"{name} answered {e.code}: {_error_text(e)}") from None
    except (urllib.error.URLError, OSError) as e:
        raise _unreachable(local, e) from None


def _error_text(e: urllib.error.HTTPError) -> str:
    return _error_parts(e)[0]


def _error_parts(e: urllib.error.HTTPError) -> tuple:
    """(the error's message, the response body as text)."""
    try:
        raw = e.read() or b"{}"
    except Exception:
        raw = b""
    text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
    try:
        body = json.loads(raw or b"{}")
        if isinstance(body, list) and body:            # Google's errors can come as a list
            body = body[0]
        err = body.get("error")
        return (err.get("message") if isinstance(err, dict) else err) or json.dumps(body)[:300], text
    except Exception:
        return str(e.reason), text


def list_models(local: LocalSettings) -> List[dict]:
    """The server's models: [{name, vision (True/False/None = unknown), max_context (or None)}]."""
    if local.kind == "ollama":
        out = []
        for m in _get_json(local, "/api/tags").get("models", []):
            name = m.get("name") or m.get("model")
            info = {"name": name, "vision": None, "max_context": None}
            try:
                shown = _get_json(local, "/api/show", {"model": name})
                caps = shown.get("capabilities")
                if caps is not None:
                    info["vision"] = "vision" in caps
                ctx = [v for k, v in (shown.get("model_info") or {}).items() if k.endswith(".context_length")]
                info["max_context"] = int(ctx[0]) if ctx else None
            except errors.PipelineError:
                pass
            out.append(info)
        return out
    service = local.service
    out = []
    for m in _get_json(local, "/models").get("data", []):
        name = m.get("id") or ""
        if service == "gemini" and name.startswith("models/"):
            name = name[len("models/"):]
        if not name or (service and (_NOT_CHAT.search(name) or (service in _NOT_CHAT_SERVICE and
                                                                 _NOT_CHAT_SERVICE[service].search(name)))):
            continue
        info = {"name": name, "vision": None, "max_context": None}
        if service:
            info.update(_known_model(service, name))
        if service == "openrouter":
            modalities = (m.get("architecture") or {}).get("input_modalities")
            if isinstance(modalities, list):
                info["vision"] = "image" in modalities
            info["max_context"] = m.get("context_length") or None
            pricing = m.get("pricing") or {}
            try:
                info["price_input"] = round(float(pricing["prompt"]) * 1e6, 4)
                info["price_output"] = round(float(pricing["completion"]) * 1e6, 4)
            except (KeyError, TypeError, ValueError):
                pass
        out.append(info)
    if service:                                        # free models first on OpenRouter, then by name
        out.sort(key=lambda i: (not i["name"].endswith(":free"), i["name"]))
    return out


def _known_model(service: str, name: str) -> dict:
    """What the app knows about a hosted service's model: context, images, prices (when known)."""
    info = {}
    for svc, pattern, context in SERVICE_CONTEXT:
        if svc == service and re.match(pattern, name):
            info["max_context"] = context
            break
    for svc, pattern in SERVICE_VISION:
        if svc == service and re.match(pattern, name):
            info["vision"] = True
    if service == "openai":
        base = max((k for k in OPENAI_PRICES if name == k or re.match(re.escape(k) + r"-\d{4}-\d\d-\d\d$", name)),
                   key=len, default=None)
        if base:
            info["price_input"], info["price_output"], info["price_cached"] = OPENAI_PRICES[base]
    if service == "gemini" and name in GEMINI_PRICES:
        info["price_input"], info["price_output"], info["price_cached"] = GEMINI_PRICES[name]
    if service in FREE_SERVICES:
        info["price_input"] = info["price_output"] = 0.0
    return info


def tier_prices(service: str, name: str, free: bool) -> tuple:
    """(input, output, cached) $ per million tokens for a model on a connection whose key is a free tier (`free`)
    or billed; (None, None, None) when unknown. A free tier pays nothing for the models it covers."""
    if service in FREE_SERVICES or (free and (service != "gemini" or name in GEMINI_FREE_TIER)):
        return 0.0, 0.0, 0.0
    info = _known_model(service, name) if service else {}
    return info.get("price_input"), info.get("price_output"), info.get("price_cached")


def price_group(private: bool, price_input, price_output) -> str:
    """'free', 'paid' or 'unset' (a hosted model without prices): how the Models window groups a model."""
    if private:
        return "free"
    prices = [p for p in (price_input, price_output) if p is not None]
    if not prices:
        return "unset"
    return "paid" if any(p > 0 for p in prices) else "free"


# ---- is a model we call free still free? ------------------------------------------------------------------------
class NotFreeError(errors.PipelineError):
    """A model listed as free would be charged for (the key has billing, or the service reported a cost)."""


_free_checks: Dict[tuple, tuple] = {}             # (url, key digest) -> (time, billed: True / False / None)
_free_lock = threading.Lock()
FREE_CHECK_EVERY = 1800                          # s: a key's tier is asked again after this


def claimed_free(local_dict: dict, model: str) -> bool:
    """Is `model` listed as free on a hosted service (both prices 0)?"""
    if local_dict.get("private") is not False:
        return False
    m = (local_dict.get("models") or {}).get(model) or {}
    return m.get("price_input") == 0 and m.get("price_output") == 0


def gemini_billed(local: "LocalSettings") -> Optional[bool]:
    """Does this Gemini key have billing (the paid tier)? Asks a paid-only model for a one-word answer: a free-tier
    key is refused (its quota for the model is 0), a billed one is answered (a fraction of a cent). None: couldn't
    tell (the model gone, the service busy)."""
    for model in GEMINI_PAID_ONLY:
        body = {"model": model, "max_tokens": 16, "messages": [{"role": "user", "content": "Reply OK."}]}
        req = urllib.request.Request(_endpoint(local, "/chat/completions"), data=json.dumps(body).encode(),
                                     headers=_headers(local, "free-check"))
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                r.read()
            return True
        except urllib.error.HTTPError as e:
            detail, text = _error_parts(e)
            words = (detail + " " + text).lower()
            if e.code == 429 and ("limit: 0" in words or "free_tier" in words):
                return False
            if e.code in (400, 404) and ("not found" in words or "not supported" in words):
                continue
            return None
        except (urllib.error.URLError, OSError):
            return None
    return None


def ensure_free(ctx, local: "LocalSettings", model: str) -> None:
    """Before a hosted model listed as free is asked: is it still free? Gemini: the key's tier (`gemini_billed`, once
    per key every half hour); billed -> NotFreeError before anything is read. Other services: their own checks
    (OpenRouter reports each answer's cost, checked in send); NVIDIA's free models have no billing.
    Only ever called from `send`, as a step's request is about to go out: no timer, nothing between runs; a run told to
    stop asks nothing (a step still starting in a cancelled run ends here)."""
    if local.service != "gemini" or not claimed_free(ctx.config.local or {}, model):
        return
    cancel = getattr(ctx, "cancel_event", None)
    if cancel is not None and cancel.is_set():
        raise errors.RunCancelledError()
    digest = hashlib.sha256(local.api_key.encode()).hexdigest()[:16]
    key = (local.url.rstrip("/"), digest)
    with _free_lock:
        seen = _free_checks.get(key)
        if seen is None or time.time() - seen[0] > FREE_CHECK_EVERY:
            seen = (time.time(), gemini_billed(local))
            _free_checks[key] = seen
            if hasattr(ctx, "note"):
                ctx.note("free-check", {True: f"{_server_name(local)}: this key has billing set up",
                                        False: f"{_server_name(local)}: checked, the key is on Google's free tier",
                                        None: f"{_server_name(local)}: couldn't confirm the key's free tier"}[seen[1]])
    if seen[1]:
        price = GEMINI_PRICES.get(model)
        raise NotFreeError(
            f"{_server_name(local)} would charge for {model}, listed as free: this key's Google project has billing "
            f"set up, so Google bills it" + (f" (${price[0]:g} / ${price[1]:g} per million tokens in / out)"
                                             if price else "") +
            f". Nothing was sent. To run with it anyway, untick 'This key is on the service's free tier' in Models > "
            f"{_server_name(local)} (its prices are then shown); or use a key from a project without billing.")


# requests someone is waiting for at the screen go first: figure suggestions (the digitizer waits on them) were
# behind every queued step on a one-at-a-time server, minutes on a slow model
URGENT_STAGES = frozenset({"figure_planner"})


class _Gate:
    """`slots` requests at a time; waiting ones go in order, urgent ones (URGENT_STAGES) before the rest. Only the
    order changes, never a request."""

    def __init__(self, slots: int, per_minute: int = 0):
        self.free = slots
        self.per_minute = max(0, int(per_minute or 0))
        self._starts: List[float] = []
        self._cond = threading.Condition()
        self._waiting: List[tuple] = []
        self._seq = 0

    def pace(self, cancel=None, on_wait=None) -> None:
        """Waits until one more request fits in the service's requests a minute (`per_minute`; 0: at once)."""
        if not self.per_minute:
            return
        told = False
        with self._cond:
            while True:
                now = time.monotonic()
                self._starts = [t for t in self._starts if now - t < 60]
                if len(self._starts) < self.per_minute:
                    self._starts.append(now)
                    return
                if cancel is not None and cancel.is_set():
                    raise errors.RunCancelledError()
                if on_wait is not None and not told:
                    on_wait()
                    told = True
                self._cond.wait(min(0.5, max(0.05, 60 - (now - self._starts[0]))))

    def acquire(self, urgent: bool = False, cancel=None) -> None:
        with self._cond:
            self._seq += 1
            me = (0 if urgent else 1, self._seq)
            self._waiting.append(me)
            try:
                while not (self.free > 0 and min(self._waiting) == me):
                    if cancel is not None and cancel.is_set():
                        raise errors.RunCancelledError()
                    self._cond.wait(0.5)
                self.free -= 1
            finally:
                self._waiting.remove(me)
                self._cond.notify_all()

    def release(self) -> None:
        with self._cond:
            self.free += 1
            self._cond.notify_all()


_gates: Dict[tuple, _Gate] = {}
_gates_lock = threading.Lock()


def _gate(local: LocalSettings) -> _Gate:
    """Requests to one server wait for each other (local servers answer `parallel` at a time)."""
    key = (local.url.rstrip("/"), max(1, int(local.parallel or 1)), max(0, int(local.per_minute or 0)))
    with _gates_lock:
        return _gates.setdefault(key, _Gate(key[1], key[2]))


def _text_and_images(content) -> tuple:
    """Anthropic-style content (a string, or text / image blocks) -> [('text', s) | ('image', (media, b64))]."""
    if isinstance(content, str):
        return [("text", content)]
    parts = []
    for block in content:
        if block.get("type") == "text":
            parts.append(("text", block["text"]))
        elif block.get("type") == "image":
            src = block["source"]
            parts.append(("image", (src.get("media_type", "image/png"), src["data"])))
    return parts


def _system_text(system_prompt) -> str:
    if isinstance(system_prompt, str):
        return system_prompt
    return "\n\n".join(b.get("text", "") for b in system_prompt or [])


# fields optional in the compact answer formats (left out to save Claude tokens) that a local model must still give.
# Local runs are free, so the grammar makes them required; Claude's requests are unchanged. Each rule: (field, the
# property an object must also have for the rule to apply).
# - `txt` in configurable steps' values (objects with `col`, each parameter declared text or number): qwen3.8:27b named
#   experiment_type / solution_type but left the text out (eder1994, 2026-11-10; 84 values).
# - `v` / `hi` / `u` / `txt` in the analysis step's settings (objects with `par`): with none required qwen left all
#   four out on Riggi2023 (every setting 0). `txt` alone required made it write numbers as
#   text ('200', '0.35'), which analysis_columns._NUMBER_AS_TEXT now reads; all four required, it has a place for each.
# - `sample` wherever an answer names a set and a sample: qwen3.8:27b left it out of every planet row (teng2023,
#   2026-11-10), so each value counted for the whole system -- planet c got planet b's numbers, joint-fit rows the
#   RV fit's (168 archive differences).
# - `mode` / `meth` in configurable steps' values: qwen gave teng2023 Table 4's prograde / retrograde inclinations as
#   plain second values (no `mode`), so they read as conflicts instead of posterior modes.
LOCAL_REQUIRED = (("txt", "col"), ("sample", "set"), ("mode", "col"), ("meth", "col"),
                  # an analysis setting's value (schemas/analysis.py requires only par / q / src / c, Claude fills
                  # the rest): qwen3.8:27b left all four out and every setting came back 0 -- Riggi2023 Table 2's
                  # 1000 shots per set written as 0
                  ("v", "par"), ("hi", "par"), ("u", "par"), ("txt", "par"))


def _require_local_fields(node):
    if isinstance(node, dict):
        props = node.get("properties")
        if isinstance(props, dict):
            wanted = [field for field, alongside in LOCAL_REQUIRED if field in props and alongside in props]
            if wanted:
                node["required"] = list(dict.fromkeys(list(node.get("required") or []) + wanted))
        for v in node.values():
            _require_local_fields(v)
    elif isinstance(node, list):
        for v in node:
            _require_local_fields(v)
    return node


def answer_schema(response_model) -> dict:
    """The schema the model must follow -- the same transformation the API's structured outputs use, minus titles,
    with LOCAL_REQUIRED fields required."""
    from anthropic.lib._parse._transform import transform_schema
    from parameter_extractor.api_client import model_facing_schema
    return _require_local_fields(model_facing_schema(transform_schema(response_model)))


# ---- strict answer formats (OpenAI) -----------------------------------------------------------------------------
# OpenAI's structured outputs want every property of every object required. The fields the answer formats leave
# optional become required and nullable in the request; the nulls the model writes for them are removed again
# (`prune_nulls`, guided by the original format) before the answer is read, so it reads as if they were left out.

def _nullable(prop: dict) -> dict:
    """`prop` or null, written as anyOf (OpenAI refused large formats with many type lists: ["string", "null"])."""
    if "anyOf" in prop:
        if any(b.get("type") == "null" for b in prop["anyOf"] if isinstance(b, dict)):
            return prop
        return dict(prop, anyOf=prop["anyOf"] + [{"type": "null"}])
    if prop.get("type") == "null":
        return prop
    inner = {k: v for k, v in prop.items() if k != "description"}
    t = inner.get("type")
    if isinstance(t, list):                    # already a type list: one branch per type
        rest = {k: v for k, v in inner.items() if k != "type"}
        branches = [dict(rest, type=x) for x in t if x != "null"] + [{"type": "null"}]
    else:
        branches = [inner, {"type": "null"}]
    out = {"anyOf": branches}
    if "description" in prop:
        out["description"] = prop["description"]
    return out


def _no_type_list(prop: dict) -> dict:
    """A required field typed ["string", "null"] written as anyOf too."""
    t = prop.get("type") if isinstance(prop, dict) else None
    return _nullable(prop) if isinstance(t, list) and "null" in t else prop


def strict_schema(schema: dict) -> dict:
    """`schema` with every property required; those that weren't can be null."""
    def walk(node):
        if isinstance(node, dict):
            node = {k: walk(v) for k, v in node.items()}
            props = node.get("properties")
            if isinstance(props, dict):
                required = set(node.get("required") or [])
                node["properties"] = {k: (_no_type_list(v) if k in required else _nullable(v))
                                      for k, v in props.items()}
                node["required"] = list(props)
            return node
        if isinstance(node, list):
            return [walk(v) for v in node]
        return node
    return walk(copy.deepcopy(schema))


def prune_nulls(answer, schema: dict):
    """The nulls a strict answer gave for fields the original `schema` doesn't require, removed."""
    defs = schema.get("$defs") or {}

    def resolve(node):
        seen = 0
        while isinstance(node, dict) and "$ref" in node and seen < 20:
            node = defs.get(node["$ref"].rsplit("/", 1)[-1], {})
            seen += 1
        return node if isinstance(node, dict) else {}

    def branches(node):
        node = resolve(node)
        return [resolve(b) for b in node["anyOf"]] if "anyOf" in node else [node]

    def walk(value, node):
        if isinstance(value, dict):
            obj = next((b for b in branches(node) if isinstance(b.get("properties"), dict)
                        and set(value) <= set(b["properties"])), None)
            if obj is None:
                return value
            required = set(obj.get("required") or [])
            return {k: walk(v, obj["properties"][k]) for k, v in value.items() if v is not None or k in required}
        if isinstance(value, list):
            items = next((b["items"] for b in branches(node) if "items" in b), None)
            return [walk(v, items) for v in value] if items is not None else value
        return value
    return walk(answer, schema)


# OpenAI's reasoning models (GPT-5, o-series) take no temperature; Gemini 3 and later are meant to keep their own
_FIXED_TEMPERATURE = {"openai": r"(gpt-5|o\d)", "openrouter": r"openai/(gpt-5|o\d)",
                      "gemini": r"(models/)?gemini-([3-9]|\d\d|.*latest)"}
NIM_IMAGE_LIMIT = 180_000          # NVIDIA's hosted models take an image in the request up to about this (base64)


def _dialect(local: "LocalSettings", model: str) -> dict:
    """How a request to this service differs from a plain OpenAI-compatible one."""
    service = local.service
    fixed = _FIXED_TEMPERATURE.get(service)
    return {"strict": service == "openai" or (service == "openrouter" and model.startswith("openai/")),
            "completion_tokens": service == "openai",
            "temperature": not (fixed and re.match(fixed, model.lower())),
            "guided_json": False,      # NVIDIA's hosted service refuses nvext.guided_json; response_format works
            "image_limit": NIM_IMAGE_LIMIT if service == "nvidia" else 0,
            "cache_key": service == "openai",
            "report_cost": service == "openrouter"}


def _shrink_image(media: str, data: str, limit: int):
    """(media, base64) under `limit` characters: a smaller JPEG; None when it can't be made small enough."""
    if len(data) <= limit:
        return media, data
    try:
        from PIL import Image
        img = Image.open(io.BytesIO(base64.b64decode(data)))
        img = img.convert("RGB")
    except Exception:
        return None
    scale = 1.0
    for _ in range(12):
        size = (max(1, int(img.width * scale)), max(1, int(img.height * scale)))
        buf = io.BytesIO()
        (img if scale == 1.0 else img.resize(size, Image.LANCZOS)).save(buf, "JPEG", quality=85)
        out = base64.b64encode(buf.getvalue()).decode()
        if len(out) <= limit:
            return "image/jpeg", out
        scale *= 0.8
    return None


def estimate_tokens(text: str, images: int = 0) -> int:
    """A rough count (no tokenizer for an arbitrary local model): ~3.5 characters a token, ~600 per image."""
    return int(len(text) / 3.5) + 600 * images


# ---- E3: the real context, and the room left in it ---------------------------------------------------
_run_lock = threading.Lock()


def _calibration(ctx, model: str) -> float:
    """How many real tokens the server counted per estimated one, for this run and model (1.0 until it has said)."""
    return (getattr(ctx, "token_ratio", None) or {}).get(model, 1.0)


def _calibrate(ctx, model: str, estimated: int, reported: int) -> None:
    """Learn the ratio from a request the server read in full. With the paper first (E1) a later request may report
    only the newly read part, so counts well below the estimate are not used; the ratio only ever grows (the check
    before sending must not underestimate), within 0.5-2."""
    if not reported or not estimated:
        return
    base = estimated / _calibration(ctx, model)
    ratio = reported / base
    if ratio < 0.5 or not hasattr(ctx, "config"):
        return
    with _run_lock:
        ratios = dict(getattr(ctx, "token_ratio", None) or {})
        ratios[model] = round(min(2.0, max(ratios.get(model, 0.5), ratio)), 3)
        ctx.token_ratio = ratios


def spill_of(entry: dict) -> float:
    """The share of a loaded model NOT in GPU memory (Ollama /api/ps: size, size_vram), 0..1."""
    size, vram = entry.get("size") or 0, entry.get("size_vram")
    if not size or vram is None:
        return 0.0
    return max(0.0, 1.0 - vram / size)


def _check_spill(ctx, local: "LocalSettings", model: str) -> None:
    """Once per model and run, after its first answer: is all of it in the GPU's memory? A context length too large
    for the GPU moves part of the model to the CPU -- several times slower (qwen3.8:27b at 262,144: ~30 -> 6.5 tokens
    a second). Noted and flagged; never stops the run."""
    with _run_lock:
        checked = set(getattr(ctx, "spill_checked", None) or ())
        if model in checked:
            return
        ctx.spill_checked = checked | {model}
    try:
        loaded = _get_json(local, "/api/ps", timeout=5).get("models") or []
    except Exception:
        return
    entry = next((m for m in loaded if m.get("name") == model or m.get("model") == model), None)
    share = spill_of(entry) if entry else 0.0
    if share < 0.02:
        return
    spec = local.model(model)
    message = (f"{model} didn't fit in the server's GPU memory: {share:.0%} of it ran on the CPU, which makes it several "
               f"times slower. Its context length ({spec.context:,} tokens) is probably larger than the GPU can hold: "
               f"lower it in Models > Connections (the model's reported maximum is not what fits).")
    with _run_lock:
        ctx.server_flags = list(getattr(ctx, "server_flags", None) or []) + [message]
    if hasattr(ctx, "note"):
        ctx.note("local", message)


# ---- E1: priming ---------------------------------------------------------------------------------------
# Measured on qwen3.8:27b (Ollama 0.40.16, a hybrid model with recurrent layers): the server reuses what it read only
# back to a checkpoint, and checkpoints sit near the end of each request -- after a long step, the next step could
# not go back to "just after the paper" and read the whole paper again (eder1994: 27-44 s of reading per step, no
# reuse). A tiny request with only the opening (system line + paper, a 1-token answer) leaves a checkpoint right after
# the paper; the step that follows reads only its own part (conditions 34.9 -> 16.3 s, chemistry 42.0 -> 23.5 s,
# kinetics 31.6 -> 12.9 s), and repeating the priming when the checkpoint is there costs ~0.1 s. Sent before every
# step that starts with the paper, inside the server's one-request slot. Only on private servers: on a hosted service
# each priming request would be paid for as a full read of the paper.
def _primes(local: "LocalSettings") -> bool:
    from parameter_extractor.model_profiles import Connection
    return not local.service and Connection(id="x", name="x", kind=local.kind, url=local.url).is_private


def _prime(local: "LocalSettings", path: str, body: dict, stage: str, model: str, cancel) -> float:
    """The opening of `body` alone, with a 1-token answer; returns the server's reading time (s), or -1 when the
    server reported none. Failures are ignored: the step's own request follows anyway."""
    prime = {k: v for k, v in body.items() if k not in ("format", "response_format", "messages", "stream_options")}
    prime["messages"] = body["messages"][:2]
    if local.kind == "ollama":
        prime["options"] = dict(body.get("options") or {}, num_predict=1)
    else:
        prime["max_tokens"] = 1
    try:
        _raw, _stop, _usage, timing = _stream(local, path, prime, f"{stage}-priming", model, cancel)
    except errors.RunCancelledError:
        raise
    except Exception:
        return -1.0
    return timing.get("prompt_eval", -1.0) if timing else -1.0


def send(ctx, stage: str, model: str, *, system_prompt, content, response_model):
    """One step's request to the local server; returns an object shaped like the Anthropic SDK's message
    (id, stop_reason, parsed_output, content, usage) so call_structured treats it like any other answer."""
    from parameter_extractor.api_client import _streamed
    local = LocalSettings.from_dict(ctx.config.local)
    spec = local.model(model)
    original = answer_schema(response_model)
    dialect = _dialect(local, model) if local.kind == "openai" else {}
    schema = strict_schema(original) if dialect.get("strict") else original
    system = (_system_text(system_prompt) + "\n\nAnswer with ONE JSON object that follows this JSON Schema -- the "
              "field descriptions say what each field holds. Output the JSON only.\n" + json.dumps(schema))
    parts = _text_and_images(content)
    images = [p for kind, p in parts if kind == "image"]
    if images and not spec.vision:
        if hasattr(ctx, "note"):
            ctx.note(stage, f"{model} isn't marked as reading images: {len(images)} table/figure image(s) left out")
        parts, images = [p for p in parts if p[0] == "text"], []
    if images and dialect.get("image_limit"):
        shrunk = [(kind, _shrink_image(p[0], p[1], dialect["image_limit"]) if kind == "image" else p)
                  for kind, p in parts]
        lost = sum(1 for kind, p in shrunk if kind == "image" and p is None)
        if lost and hasattr(ctx, "note"):
            ctx.note(stage, f"{lost} table/figure image(s) too large for {local.name or 'the service'} left out")
        parts = [(kind, p) for kind, p in shrunk if p is not None]
        images = [p for kind, p in parts if kind == "image"]
    text = "\n\n".join(p for kind, p in parts if kind == "text")
    # the estimate, scaled by what the server reported for earlier requests of this run (E3)
    prompt_tokens = int(estimate_tokens(system + text, len(images)) * _calibration(ctx, model))
    # E1: every step of a paper starts the same way -- a fixed system line, then the paper alone -- so
    # the server can reuse what it already read (Ollama / llama.cpp keep the previous prompt and reuse the part that is
    # the same from the start). The step's own instructions, images and answer format come after. Before, the step's
    # system prompt and schema came first and the paper sat inside each step's prompt: read again for every step.
    paper = getattr(_streamed, "paper_text", None)
    paper_first = bool(paper) and paper in text
    room = spec.context - prompt_tokens
    if room < 1024:
        raise errors.PipelineError(
            f"The '{stage}' step needs about {prompt_tokens:,} tokens of context, but '{model}' is set to "
            f"{spec.context:,}. Raise its context length in Models > Connections (the model and your memory "
            f"must allow it), or use a model with a longer context.")
    max_tokens = getattr(_streamed, "max_tokens", None) or ctx.config.max_tokens
    cap = output_cap_for(local.output_caps, stage)
    if cap:                                   # api_client's second attempt gets twice the room, as with step budgets
        max_tokens = min(max_tokens, cap if getattr(_streamed, "attempt", 1) == 1 else 2 * cap)
    out_tokens = max(1024, min(max_tokens, room))

    if paper_first:
        task = (_system_text(system_prompt) + "\n\n" + text.replace(paper, PAPER_IN_FIRST_MESSAGE)
                + "\n\nAnswer with ONE JSON object that follows this JSON Schema -- the field descriptions say what "
                  "each field holds. Output the JSON only.\n" + json.dumps(schema))
        messages = [{"role": "system", "content": PAPER_FIRST_SYSTEM},
                    {"role": "user", "content": PAPER_HEADING + paper}]
    if local.kind == "ollama":
        if paper_first:
            message = {"role": "user", "content": task}
            if images:
                message["images"] = [data for _, data in images]
            messages = messages + [message]
        else:
            message = {"role": "user", "content": text}
            if images:
                message["images"] = [data for _, data in images]
            messages = [{"role": "system", "content": system}, message]
        body = {"model": model, "stream": True, "format": schema, "messages": messages, "keep_alive": KEEP_ALIVE,
                "options": {"num_ctx": spec.context, "num_predict": out_tokens, "temperature": _temperature(ctx, stage)}}
        thinking = reasoning_for(local.reasoning, stage, getattr(spec, "thinking", "model"))
        if thinking == "off":                                # E2: no reasoning before the answer
            body["think"] = False
        elif thinking in REASONING_LEVELS:                   # gpt-oss: think false is ignored, a level isn't
            body["think"] = thinking
        path = "/api/chat"
    else:
        image_parts = [{"type": "image_url", "image_url": {"url": f"data:{p[0]};base64,{p[1]}"}}
                       for kind, p in parts if kind == "image"]
        if paper_first:
            user = image_parts + [{"type": "text", "text": task}]
        else:
            user = [{"type": "text", "text": p} if kind == "text" else
                    {"type": "image_url", "image_url": {"url": f"data:{p[0]};base64,{p[1]}"}} for kind, p in parts]
        body = {"model": model, "stream": True, "temperature": _temperature(ctx, stage), "max_tokens": out_tokens,
                "stream_options": {"include_usage": True},
                "response_format": {"type": "json_schema",
                                    "json_schema": {"name": stage, "schema": schema, "strict": True}},
                "messages": (messages + [{"role": "user", "content": user}]) if paper_first else
                [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        thinking = reasoning_for(local.reasoning, stage, getattr(spec, "thinking", "model"))
        if thinking in REASONING_LEVELS:                                 # OpenAI's reasoning_effort
            body["reasoning_effort"] = thinking
        if dialect:
            _apply_dialect(body, dialect, stage, schema, paper if paper_first else None)
        path = "/chat/completions"

    from parameter_extractor.run_context import report_activity
    if local.service and hasattr(ctx, "config"):
        ensure_free(ctx, local, model)              # a model listed as free: still free? (before anything is sent)
    gate = _gate(local)
    cancel = getattr(ctx, "cancel_event", None)
    report_activity(ctx, stage, "queued")             # progress display only: waiting for the server's other requests
    gate.acquire(urgent=stage in URGENT_STAGES, cancel=cancel)
    try:
        report_activity(ctx, stage, "reading")        # the server reads the prompt: nothing comes back until it has
        primed = _prime(local, path, body, stage, model, cancel) if paper_first and _primes(local) else None
        raw, stop, usage, timing = _send_with_retries(
            ctx, local, gate, path, body, stage, model, cancel,
            on_piece=lambda state, n: report_activity(ctx, stage, state, n))
    finally:
        gate.release()
    if primed is not None and timing:
        timing = dict(timing, priming=primed)
    _streamed.text = raw
    _calibrate(ctx, model, prompt_tokens, usage[0])
    if local.kind == "ollama":
        _check_spill(ctx, local, model)
    answer = raw
    if dialect.get("strict") and stop != "max_tokens":
        try:
            answer = json.dumps(prune_nulls(json.loads(raw), original))
        except ValueError:                             # not JSON: the validation below says so
            pass
    parsed = response_model.model_validate_json(answer) if stop != "max_tokens" else None
    cached = min(usage[2], usage[0]) if len(usage) > 2 else 0
    if len(usage) > 3 and usage[3] > 0 and hasattr(ctx, "config") and claimed_free(ctx.config.local or {}, model):
        raise NotFreeError(f"{_server_name(local)} charged ${usage[3]:.4f} for the '{stage}' step on {model}, a "
                           f"model listed as free. The run stopped. Check the model's prices in Models > "
                           f"{_server_name(local)} (Test connection fills them in).")
    return SimpleNamespace(
        id=f"local-{int(time.time() * 1000)}", stop_reason=stop, parsed_output=parsed,
        content=[SimpleNamespace(type="text", text=raw)],
        usage=SimpleNamespace(input_tokens=(usage[0] - cached) if usage[0] else prompt_tokens,
                              output_tokens=usage[1] or 0,
                              cache_creation_input_tokens=0, cache_read_input_tokens=cached),
        server_timing=dict(timing, estimated_prompt_tokens=prompt_tokens) if timing else None)


def _apply_dialect(body: dict, dialect: dict, stage: str, schema: dict, paper: Optional[str]) -> None:
    """A plain OpenAI-compatible request body changed for the service (`_dialect`)."""
    name = re.sub(r"[^A-Za-z0-9_-]", "_", stage)[:64] or "answer"
    body["response_format"]["json_schema"]["name"] = name
    if dialect["completion_tokens"]:               # GPT-5 and the o-series refuse max_tokens
        body["max_completion_tokens"] = body.pop("max_tokens")
    if not dialect["temperature"]:
        body.pop("temperature", None)
    if dialect["guided_json"]:                     # NVIDIA's hosted models: guided decoding (nvext)
        body.pop("response_format", None)
        body["nvext"] = {"guided_json": schema}
    if dialect.get("report_cost"):                 # OpenRouter: each answer's cost in its usage
        body["usage"] = {"include": True}
    if dialect["cache_key"] and paper:             # the steps of one paper share a start: routed to the same cache
        body["prompt_cache_key"] = "paper-" + hashlib.sha256(paper.encode("utf-8", "replace")).hexdigest()[:24]


class _Busy(errors.ApiRequestError):
    """The service is rate-limiting or briefly unavailable (429 / 5xx): asked again after `wait` seconds."""

    def __init__(self, message: str, code: int, wait: Optional[float], detail: str):
        super().__init__(message)
        self.code, self.wait, self.detail = code, wait, detail


class ServerQuotaError(errors.PipelineError):
    """A service's quota for the day (or the account's credit) is used up: every further request would fail."""


BUSY_CODES = frozenset({429, 500, 502, 503, 504})
BUSY_TRIES = {429: 6}                  # attempts in all; 5xx: 3
BUSY_LONGEST_WAIT = 120                # s; a service asking for longer is out of quota for now
# a quota that won't come back within minutes: named per day, or out of credit. Google words its per-minute limits
# the same way ("You exceeded your current quota") and names the limit in the error (quotaId ...PerMinute...)
_DAILY = re.compile(r"per.?day|daily|free-models-per-day|insufficient_quota|credits?\b.*(?:insufficient|exhausted)",
                    re.I)
_QUOTA = re.compile(r"exceeded your current quota", re.I)
_PER_MINUTE = re.compile(r"per.?minute", re.I)


def _out_for_the_day(detail: str) -> bool:
    if _DAILY.search(detail):
        return True
    return bool(_QUOTA.search(detail)) and not _PER_MINUTE.search(detail)


# a hosted service's 5xx ("high demand", a screening service down) usually passes within minutes: waited out longer
HOSTED_BUSY_TRIES, HOSTED_BUSY_FIRST_WAIT = 6, 10.0


# NVIDIA's hosted models screen images before answering; when that screening is down the request fails with a 503
# for many minutes, while the same request without images is answered (2026-12: nemotron-3.5-super-vl)
_SCREENING = re.compile(r"content safety|safety screening", re.I)


def _without_images(body: dict) -> int:
    """Removes the images from an OpenAI-style request body; returns how many there were."""
    n = 0
    for message in body.get("messages") or []:
        content = message.get("content")
        if isinstance(content, list):
            kept = [part for part in content if part.get("type") != "image_url"]
            n += len(content) - len(kept)
            message["content"] = kept
    return n


def _wait_for(e: "_Busy", attempt: int, hosted: bool = False) -> float:
    first = HOSTED_BUSY_FIRST_WAIT if hosted and e.code != 429 else 4.0
    return e.wait if e.wait is not None else min(60.0, first * 2 ** (attempt - 1))


def _send_with_retries(ctx, local: "LocalSettings", gate: "_Gate", path: str, body: dict, stage: str, model: str,
                       cancel, on_piece=None) -> tuple:
    """`_stream`, paced to the service's requests a minute; a rate limit or a brief outage (429 / 5xx) is waited out
    and asked again (the service's Retry-After, else 4, 8, 16 ... s); a quota for the day stops the run with a
    plain message."""
    from parameter_extractor.run_context import report_activity
    server = local.name or SERVICE_NAMES.get(local.service) or "the model server"
    attempt = 0
    while True:
        attempt += 1
        gate.pace(cancel, on_wait=lambda: report_activity(ctx, stage, "paced"))
        try:
            return _stream(local, path, body, stage, model, cancel, on_piece=on_piece)
        except _Busy as e:
            if e.code == 429 and _out_for_the_day(e.detail):
                raise ServerQuotaError(
                    f"{server} says the quota for {model} is used up ({e.detail[:200]}). Free tiers start again the "
                    f"next day (Google's at midnight Pacific time): run the rest then, or choose another model or "
                    f"connection in Models.") from None
            if e.code == 503 and _SCREENING.search(e.detail) and attempt >= 2:
                dropped = _without_images(body)
                if dropped:
                    if hasattr(ctx, "note"):
                        ctx.note(stage, f"{server}'s image screening is unavailable: asking without the "
                                        f"{dropped} table/figure image(s)")
                    attempt = 0
                    continue
            wait = _wait_for(e, attempt, hosted=bool(local.service))
            tries = BUSY_TRIES.get(e.code, HOSTED_BUSY_TRIES if local.service else 3)
            if attempt >= tries or wait > BUSY_LONGEST_WAIT:
                if e.code == 429:
                    raise ServerQuotaError(
                        f"{server} kept refusing the '{stage}' step for its rate limit ({e.detail[:200]}). Wait a "
                        f"few minutes and run the paper again, or lower Requests at once / a minute in Models > "
                        f"Connections.") from None
                raise errors.ApiRequestError(f"{server} was unavailable for the '{stage}' step ({e.code}: "
                                             f"{e.detail[:200]}), {attempt} times in a row.") from None
            report_activity(ctx, stage, "paced")
            if hasattr(ctx, "note"):
                ctx.note(stage, f"{server} answered {e.code} (rate limit or busy): asking again in {wait:.0f} s")
            end = time.monotonic() + wait
            while time.monotonic() < end:
                if cancel is not None and cancel.is_set():
                    raise errors.RunCancelledError()
                time.sleep(min(0.5, max(0.0, end - time.monotonic())))


def _retry_after(e: urllib.error.HTTPError, body: str) -> Optional[float]:
    """Seconds the service asks to wait: the Retry-After header, else Google's retryDelay in the error."""
    try:
        header = e.headers.get("Retry-After") if e.headers is not None else None
        if header:
            return max(0.0, float(header))
    except (TypeError, ValueError):
        pass
    m = re.search(r'"retryDelay"\s*:\s*"(\d+(?:\.\d+)?)s"', body or "")
    return float(m.group(1)) if m else None


def _stream(local: LocalSettings, path: str, body: dict, stage: str, model: str, cancel,
            on_piece=None) -> tuple:
    """POST a streamed request on a helper thread (so Cancel works while the server reads a long prompt);
    returns (answer text, stop reason, (input tokens, output tokens), the server's timings in seconds -- Ollama:
    load, read (prompt evaluation), write (generation), total; {} when the server reports none). `on_piece(state,
    tokens)`: each streamed piece, "thinking" or "writing", with the pieces so far (about a token each)."""
    req = urllib.request.Request(_endpoint(local, path), data=json.dumps(body).encode(),
                                 headers=_headers(local, stage))
    pieces: "queue.Queue" = queue.Queue()
    holder = {}

    def worker():
        try:
            with urllib.request.urlopen(req, timeout=local.timeout_sec) as r:
                holder["response"] = r
                for line in r:
                    pieces.put(("line", line))
            pieces.put(("end", None))
        except BaseException as e:                 # handed to the waiting thread
            pieces.put(("error", e))

    threading.Thread(target=worker, daemon=True, name=f"local-{stage}").start()
    chunks, stop, usage, timing = [], "end_turn", [0, 0, 0, 0.0], {}
    pieces_seen = 0
    while True:
        try:
            kind, item = pieces.get(timeout=0.5)
        except queue.Empty:
            if cancel is not None and cancel.is_set():
                r = holder.get("response")
                if r is not None:
                    try:
                        r.close()                  # the server stops generating when the connection goes
                    except Exception:
                        pass
                raise errors.RunCancelledError()
            continue
        if kind == "end":
            break
        if kind == "error":
            e = item
            if isinstance(e, urllib.error.HTTPError):
                detail, text = _error_parts(e)
                if e.code in BUSY_CODES:
                    raise _Busy(f"The model server answered {e.code} during the '{stage}' step: {detail}", e.code,
                                _retry_after(e, text), detail + " " + text[:2000]) from None
                if local.service and (e.code == 404 or "not found" in detail.lower()):
                    raise errors.PipelineError(f"{_server_name(local)} has no model '{model}' ({detail}). Choose "
                                               f"another in the profile (Test connection in Models > Connections "
                                               f"lists them).") from None
                if local.service:
                    raise errors.ApiRequestError(f"{_server_name(local)} returned an error during the '{stage}' "
                                                 f"step ({e.code}): {detail}") from None
                if e.code == 404 or "not found" in detail.lower():
                    raise errors.PipelineError(f"The local model '{model}' isn't installed on the server ({detail}). "
                                               f"Ollama: 'ollama pull {model}'; or choose another model in "
                                               f"Models > Connections.") from None
                raise errors.ApiRequestError(f"The local model server returned an error during the '{stage}' step "
                                             f"({e.code}): {detail}") from None
            if (isinstance(e, TimeoutError) or "timed out" in str(e).lower()) and local.service:
                raise errors.ServerTimeoutError(f"{_server_name(local)} sent nothing for the '{stage}' step for "
                                                f"{local.timeout_sec} s.") from None
            if isinstance(e, (TimeoutError, )) or "timed out" in str(e).lower():
                raise errors.ServerTimeoutError(f"The local model didn't answer the '{stage}' step within "
                                             f"{local.timeout_sec} s. A long paper can take minutes to read on a "
                                             f"local machine: raise the time limit in Models > Connections.") \
                    from None
            if isinstance(e, (urllib.error.URLError, OSError)):
                raise _unreachable(local, e) from None
            raise e
        line = item.decode("utf-8", "replace").strip()
        if not line:
            continue
        if local.kind == "ollama":
            data = json.loads(line)
            if data.get("error"):
                raise errors.ApiRequestError(f"Ollama returned an error during the '{stage}' step: {data['error']}")
            message = data.get("message") or {}
            chunks.append(message.get("content") or "")
            if on_piece is not None and (message.get("content") or message.get("thinking")):
                pieces_seen += 1
                on_piece("writing" if message.get("content") else "thinking", pieces_seen)
            if data.get("done"):
                stop = "max_tokens" if data.get("done_reason") == "length" else "end_turn"
                usage = [data.get("prompt_eval_count") or 0, data.get("eval_count") or 0, 0, 0.0]
                timing = {k: round((data.get(f"{k}_duration") or 0) / 1e9, 2)
                          for k in ("load", "prompt_eval", "eval", "total")}
        else:
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                break
            data = json.loads(payload)
            if data.get("error"):
                raise errors.ApiRequestError(f"{_server_name(local) if local.service else 'The local model server'} "
                                             f"returned an error during the '{stage}' step: {data['error']}")
            for choice in data.get("choices") or []:
                delta = choice.get("delta") or {}
                chunks.append(delta.get("content") or "")
                if on_piece is not None and (delta.get("content") or delta.get("reasoning_content")
                                             or delta.get("reasoning")):
                    pieces_seen += 1
                    on_piece("writing" if delta.get("content") else "thinking", pieces_seen)
                if choice.get("finish_reason") == "length":
                    stop = "max_tokens"
            if data.get("usage"):
                details = data["usage"].get("prompt_tokens_details") or {}
                usage = [data["usage"].get("prompt_tokens") or 0, data["usage"].get("completion_tokens") or 0,
                         (details.get("cached_tokens") or 0) if isinstance(details, dict) else 0,
                         float(data["usage"].get("cost") or 0)]
    return "".join(chunks), stop, tuple(usage), timing


def models_used(config) -> List[str]:
    """The local models a run's profile names (for the flag and the summary)."""
    profiles = (config.local or {}).get("profiles") or {}
    chosen = profiles.get(config.model_profile) or {}
    return list(dict.fromkeys(m for m in chosen.values() if m))
