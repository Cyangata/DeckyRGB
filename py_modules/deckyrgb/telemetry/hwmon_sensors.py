"""Zero-dependency Linux /sys/class/hwmon + pure-Python ctypes NVML CPU/GPU thermal sensor reader.

Supports:
- AMD CPUs/APUs/GPUs (`k10temp`, `zenpower`, `amdgpu`: RX 5000/6000/7000/9000, Steam Deck)
- Intel CPUs/GPUs (`coretemp`, `xe`, `i915`: Alchemist A-series, Battlemage B-series, iGPUs)
- NVIDIA GPUs (RTX 2000/3000/4000/5000) via zero-subprocess `libnvidia-ml.so.1` (NVML `ctypes`),
  with `nvidia-smi` fallback and RTD3/Optimus-safe lazy polling.
"""

from __future__ import annotations

import asyncio
import ctypes
import re
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

from deckyrgb.constants import THERMAL_EMA_ALPHA

CPU_DRIVER_PRIORITY = ("k10temp", "zenpower", "coretemp", "cpu_thermal", "acpitz")
GPU_DRIVER_PRIORITY = ("amdgpu", "xe", "i915", "nouveau")

_TEMP_INDEX_RE = re.compile(r"temp(\d+)_input$")

_PREFERRED_LABELS: dict[str, tuple[str, ...]] = {
    "k10temp": ("tctl", "tdie", "tccd1"),
    "zenpower": ("tctl", "tdie"),
    "coretemp": ("package id 0", "package"),
    "amdgpu": ("edge", "junction", "hotspot"),
    "xe": ("pkg", "package", "gpu", "gt", "edge"),
    "i915": ("pkg", "package", "gpu", "gt", "edge"),
    "nouveau": ("gpu core", "gpu", "edge"),
}

_IGNORED_SUBSENSOR_SUBSTRINGS = ("vram_ch_", "pcie", "mctrl", "ambient", "fan")

_NVML_LIB_CANDIDATES = (
    "libnvidia-ml.so.1",
    "/usr/lib64/libnvidia-ml.so.1",
    "/usr/lib/x86_64-linux-gnu/libnvidia-ml.so.1",
    "/usr/lib/libnvidia-ml.so.1",
)
_NVML_SUCCESS = 0
_NVML_TEMPERATURE_GPU = 0


def _natural_temp_sort_key(path: Path) -> tuple[int, str]:
    m = _TEMP_INDEX_RE.search(path.name)
    return (int(m.group(1)) if m else 9999, path.name)


class _NvmlReader:
    """In-process pure-Python ctypes wrapper for libnvidia-ml.so.1 (<0.05ms per sample, zero forks)."""

    def __init__(self) -> None:
        self._lib: ctypes.CDLL | None = None
        self._initialized: bool = False
        self._unavailable: bool = False

    def _ensure_init(self) -> bool:
        if self._initialized and self._lib is not None:
            return True
        if self._unavailable:
            return False

        lib: ctypes.CDLL | None = None
        for candidate in _NVML_LIB_CANDIDATES:
            try:
                lib = ctypes.CDLL(candidate)
                break
            except OSError:
                continue

        if lib is None:
            self._unavailable = True
            return False

        try:
            init_fn = getattr(lib, "nvmlInit_v2", None) or getattr(lib, "nvmlInit", None)
            if init_fn is None or init_fn() != _NVML_SUCCESS:
                self._unavailable = True
                return False
            self._lib = lib
            self._initialized = True
            return True
        except Exception:
            self._unavailable = True
            return False

    def read_all_gpu_temps(self) -> list[float]:
        if not self._ensure_init() or self._lib is None:
            return []
        try:
            get_count = getattr(self._lib, "nvmlDeviceGetCount_v2", None) or getattr(
                self._lib, "nvmlDeviceGetCount", None
            )
            get_handle = getattr(self._lib, "nvmlDeviceGetHandleByIndex_v2", None) or getattr(
                self._lib, "nvmlDeviceGetHandleByIndex", None
            )
            get_temp = getattr(self._lib, "nvmlDeviceGetTemperature", None)
            if not (get_count and get_handle and get_temp):
                return []

            count = ctypes.c_uint(0)
            if get_count(ctypes.byref(count)) != _NVML_SUCCESS or count.value == 0:
                return []

            temps: list[float] = []
            for idx in range(min(int(count.value), 4)):
                handle = ctypes.c_void_p()
                if get_handle(ctypes.c_uint(idx), ctypes.byref(handle)) != _NVML_SUCCESS:
                    continue
                temp_val = ctypes.c_uint(0)
                rc = get_temp(handle, ctypes.c_uint(_NVML_TEMPERATURE_GPU), ctypes.byref(temp_val))
                if rc == _NVML_SUCCESS and 0 < temp_val.value <= 150:
                    temps.append(float(temp_val.value))
            return temps
        except Exception:
            return []

    def read_max_gpu_temp(self) -> float | None:
        temps = self.read_all_gpu_temps()
        return max(temps) if temps else None

    def close(self) -> None:
        if self._initialized and self._lib is not None:
            try:
                shutdown_fn = getattr(self._lib, "nvmlShutdown", None)
                if shutdown_fn is not None:
                    shutdown_fn()
            except Exception:
                pass
        self._initialized = False
        self._lib = None


@dataclass(frozen=True)
class ThermalSnapshot:
    cpu_c: float | None
    gpu_c: float | None
    average_c: float | None
    gpu_temps: tuple[float | None, ...] = ()

    @property
    def gpu_count(self) -> int:
        if self.gpu_temps:
            return len(self.gpu_temps)
        return 1 if self.gpu_c is not None else 0

    def get_source(self, source: str) -> float | None:
        if source == "cpu":
            return self.cpu_c
        if source in ("gpu", "gpu1"):
            if self.gpu_temps:
                return self.gpu_temps[0]
            return self.gpu_c
        if source in ("gpu2", "gpu3", "gpu4"):
            idx = int(source[3:]) - 1
            if 0 <= idx < len(self.gpu_temps):
                return self.gpu_temps[idx]
            return None
        return self.average_c

    def to_dict(self) -> dict[str, object]:
        temps_list = (
            [round(t, 1) if t is not None else None for t in self.gpu_temps]
            if self.gpu_temps
            else ([round(self.gpu_c, 1)] if self.gpu_c is not None else [])
        )
        return {
            "cpu_c": round(self.cpu_c, 1) if self.cpu_c is not None else None,
            "gpu_c": round(self.gpu_c, 1) if self.gpu_c is not None else None,
            "average_c": round(self.average_c, 1) if self.average_c is not None else None,
            "gpu_temps": temps_list,
            "gpu_count": len(temps_list),
        }


class HwmonThermalMonitor:
    """Reads CPU/GPU temperatures from sysfs hwmon + NVML with EMA smoothing and 0°C fault detection."""

    def __init__(
        self,
        hwmon_root: Path = Path("/sys/class/hwmon"),
        nvml_reader: _NvmlReader | None = None,
    ) -> None:
        self._root = hwmon_root
        self._nvml = nvml_reader if nvml_reader is not None else _NvmlReader()
        self._ema_cpu: float | None = None
        self._ema_gpu: float | None = None
        self._ema_gpus: list[float | None] = []
        self._driver_cache: dict[tuple[str, ...], tuple[float, dict[str, list[Path]]]] = {}

    def close(self) -> None:
        self._nvml.close()

    def _read_millidegrees(self, path: Path) -> float | None:
        try:
            raw = path.read_text(encoding="utf-8").strip()
            val = int(raw) / 1000.0
            if val <= 0.0 or val > 150.0:
                return None
            return val
        except Exception:
            return None

    def _discover_by_driver(self, drivers: tuple[str, ...]) -> dict[str, list[Path]]:
        now = time.monotonic()
        cached = self._driver_cache.get(drivers)
        if cached is not None and (now - cached[0]) < 30.0:
            return cached[1]

        discovered: dict[str, list[Path]] = {}
        if not self._root.is_dir():
            return discovered
        try:
            entries = sorted(self._root.iterdir())
        except OSError:
            return discovered

        for hwmon_dir in entries:
            name_file = hwmon_dir / "name"
            if not name_file.is_file():
                continue
            try:
                driver = name_file.read_text(encoding="utf-8").strip().lower()
            except OSError:
                continue
            if driver in drivers:
                discovered.setdefault(driver, []).append(hwmon_dir)
        self._driver_cache[drivers] = (now, discovered)
        return discovered

    def _read_best_sensor_in_dir(self, hwmon_dir: Path, driver: str) -> float | None:
        inputs = sorted(hwmon_dir.glob("temp*_input"), key=_natural_temp_sort_key)
        if not inputs:
            return None

        preferred = _PREFERRED_LABELS.get(driver, ())
        labeled: list[tuple[str, Path]] = []
        for inp in inputs:
            label_path = hwmon_dir / inp.name.replace("_input", "_label")
            label = ""
            if label_path.is_file():
                try:
                    label = label_path.read_text(encoding="utf-8").strip().lower()
                except OSError:
                    label = ""
            labeled.append((label, inp))

        # 1. Exact priority match against preferred die/package labels
        for pref in preferred:
            pref_low = pref.lower()
            for label, inp in labeled:
                if label == pref_low or (label and pref_low in label):
                    val = self._read_millidegrees(inp)
                    if val is not None:
                        return val

        # 2. Fallback: hottest primary sensor excluding known cold auxiliary channels
        candidates: list[float] = []
        for label, inp in labeled:
            if label and any(bad in label for bad in _IGNORED_SUBSENSOR_SUBSTRINGS):
                continue
            val = self._read_millidegrees(inp)
            if val is not None:
                candidates.append(val)

        if candidates:
            return max(candidates)

        # 3. Last resort: first readable input in natural numeric order
        for _, inp in labeled:
            val = self._read_millidegrees(inp)
            if val is not None:
                return val
        return None

    def _read_cpu_temp(self) -> float | None:
        discovered = self._discover_by_driver(CPU_DRIVER_PRIORITY)
        for driver in CPU_DRIVER_PRIORITY:
            readings: list[float] = []
            for hwmon_dir in discovered.get(driver, []):
                val = self._read_best_sensor_in_dir(hwmon_dir, driver)
                if val is not None:
                    readings.append(val)
            if readings:
                return max(readings)
        return None

    async def _read_all_gpu_temps(self, include_nvidia: bool = True) -> list[float]:
        """Read all detected GPUs (sysfs amdgpu/xe/i915/nouveau + NVML/nvidia-smi), up to 4 GPUs."""
        discovered = self._discover_by_driver(GPU_DRIVER_PRIORITY)
        gpu_readings: list[float] = []
        for driver in GPU_DRIVER_PRIORITY:
            for hwmon_dir in discovered.get(driver, []):
                val = self._read_best_sensor_in_dir(hwmon_dir, driver)
                if val is not None:
                    gpu_readings.append(val)

        if include_nvidia:
            nv_list: list[float] = []
            if hasattr(self._nvml, "read_all_gpu_temps"):
                nv_list = self._nvml.read_all_gpu_temps()
            else:
                single = self._nvml.read_max_gpu_temp()
                if single is not None:
                    nv_list = [single]
            if not nv_list:
                smi_list = await self._read_nvidia_smi_temps()
                nv_list = smi_list
            gpu_readings.extend(nv_list)

        return gpu_readings[:4]

    async def _read_nvidia_smi_temps(self) -> list[float]:
        nvidia_smi = shutil.which("nvidia-smi")
        if not nvidia_smi:
            return []
        try:
            proc = await asyncio.create_subprocess_exec(
                nvidia_smi,
                "--query-gpu=temperature.gpu",
                "--format=csv,noheader,nounits",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=2.0)
            if proc.returncode != 0:
                return []
            vals: list[float] = []
            for line in stdout.decode("utf-8", errors="ignore").strip().splitlines():
                val = float(line.strip())
                if 0.0 < val <= 150.0:
                    vals.append(val)
            return vals[:4]
        except Exception:
            return []

    def _apply_ema(self, previous: float | None, current: float | None) -> float | None:
        if current is None:
            return None
        if previous is None:
            return current
        return (THERMAL_EMA_ALPHA * current) + ((1.0 - THERMAL_EMA_ALPHA) * previous)

    async def sample(self, include_nvidia: bool = True) -> ThermalSnapshot:
        raw_cpu = self._read_cpu_temp()
        raw_gpus = await self._read_all_gpu_temps(include_nvidia=include_nvidia)

        self._ema_cpu = self._apply_ema(self._ema_cpu, raw_cpu)

        new_ema_gpus: list[float | None] = []
        for idx, g_val in enumerate(raw_gpus):
            prev_g = self._ema_gpus[idx] if idx < len(self._ema_gpus) else None
            new_ema_gpus.append(self._apply_ema(prev_g, g_val))
        self._ema_gpus = new_ema_gpus

        valid_gpus = [g for g in self._ema_gpus if g is not None]
        self._ema_gpu = max(valid_gpus) if valid_gpus else None

        avg_terms: list[float] = []
        if self._ema_cpu is not None:
            avg_terms.append(self._ema_cpu)
        avg_terms.extend(valid_gpus)
        avg: float | None = (sum(avg_terms) / len(avg_terms)) if avg_terms else None

        return ThermalSnapshot(
            cpu_c=self._ema_cpu,
            gpu_c=self._ema_gpu,
            average_c=avg,
            gpu_temps=tuple(self._ema_gpus),
        )
