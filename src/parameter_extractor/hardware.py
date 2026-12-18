"""What this computer can give a local model (Models window, Set up a local model).

A model runs fast only while all of it fits in the GPU's memory (local_model_notes.md issues 13, 16, 19): on a Mac
that is a share of the memory the CPU and GPU share (macOS's GPU limit: 19,069 MB of a 24 GB M2, ~78 %; raised with
`sudo sysctl iogpu.wired_limit_mb`), elsewhere an NVIDIA card's own memory. A best guess, never a promise: the fit
check (model_setup.check_fit) loads the model and measures. Nothing here raises; an unknown part is None.
"""
from __future__ import annotations

import platform
import shutil
import subprocess
from dataclasses import dataclass
from typing import Optional

# macOS's default GPU share of unified memory (recommendedMaxWorkingSetSize / memory, measured on a 24 GB M2)
MAC_GPU_SHARE = 19069 / 24576


@dataclass
class Hardware:
    system: str                       # "mac" | "windows" | "linux"
    chip: str = ""                    # "Apple M2", "NVIDIA GeForce RTX 3090", ...
    memory_gb: Optional[float] = None  # the computer's memory
    gpu_gb: Optional[float] = None    # what a model can use on the GPU (estimate)
    gpu_kind: str = ""                # "apple" (shared memory) | "nvidia" | "" (none found: the CPU, slow)
    raised_limit: bool = False        # macOS: the GPU limit was raised by hand (sysctl)

    def describe(self) -> str:
        """One line for the setup page."""
        if self.gpu_kind == "apple":
            mem = f"{self.memory_gb:.0f} GB memory" if self.memory_gb else "memory unknown"
            gpu = (f"about {self.gpu_gb:.0f} GB of it for models" + (" (limit raised)" if self.raised_limit else "")
                   if self.gpu_gb else "")
            return " · ".join(x for x in (self.chip or "Apple silicon", mem, gpu) if x)
        if self.gpu_kind == "nvidia":
            return f"{self.chip} · {self.gpu_gb:.0f} GB of graphics memory"
        return ((self.chip + " · ") if self.chip else "") + "no graphics card found: models would run on the CPU " \
            "(very slow)"


def _run(*cmd: str) -> str:
    try:
        # no console window flashing up on Windows (the app has none of its own)
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        return subprocess.run(cmd, capture_output=True, text=True, timeout=5, creationflags=flags).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _nvidia() -> Optional[tuple]:
    """(name, GB) of the largest NVIDIA card, or None."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    best = None
    for line in _run(exe, "--query-gpu=name,memory.total", "--format=csv,noheader,nounits").splitlines():
        try:
            name, mib = [x.strip() for x in line.rsplit(",", 1)]
            gb = float(mib) / 1024
        except ValueError:
            continue
        if best is None or gb > best[1]:
            best = (name, gb)
    return best


def detect() -> Hardware:
    system = {"Darwin": "mac", "Windows": "windows"}.get(platform.system(), "linux")
    if system == "mac" and platform.machine() == "arm64":
        try:
            memory = int(_run("sysctl", "-n", "hw.memsize")) / 2 ** 30
        except ValueError:
            memory = None
        chip = _run("sysctl", "-n", "machdep.cpu.brand_string")
        try:
            limit_mb = int(_run("sysctl", "-n", "iogpu.wired_limit_mb") or 0)
        except ValueError:
            limit_mb = 0
        gpu = limit_mb / 1024 if limit_mb else (memory * MAC_GPU_SHARE if memory else None)
        return Hardware("mac", chip, memory, gpu, "apple", raised_limit=bool(limit_mb))
    card = _nvidia()
    if card:
        return Hardware(system, card[0], None, card[1], "nvidia")
    return Hardware(system, platform.processor() or "", None, None, "")
