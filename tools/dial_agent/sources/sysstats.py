"""CPU / RAM / GPU load and temperatures.

    {"cpu":42,"ct":58,"ram":68,"rb":"8.2/16GB","gpu":15,"gt":61,
     "gn":"NVIDIA GeForce RTX 4070","ok":true}

-1 means "not available" for ct / gpu / gt; gn is "" when there is no GPU
the agent can read. GPU numbers come from NVML (NVIDIA) or, on macOS, from
IOKit's accelerator statistics; macOS temperatures come from the SoC's
HID thermal sensors (see mac_sensors.py).
"""
from __future__ import annotations

import logging
import re
import subprocess
import sys
import warnings

import psutil

from . import Source

log = logging.getLogger("dial-agent")

GIB = 1_073_741_824


class SysStats(Source):
    name = "sysstats"

    def __init__(self, interval: float = 2.0):
        self.interval = interval
        self._nvml = None
        self._gpu_handle = None
        self._gpu_name = ""
        self._wmi = None
        self._mac_temps = None

    # ---- setup ---------------------------------------------------------

    def start(self) -> None:
        psutil.cpu_percent(interval=None)   # prime the delta counter
        self._init_nvidia()
        if sys.platform == "darwin":
            if self._gpu_handle is None:
                self._init_mac_gpu_name()
            try:
                from .mac_sensors import MacTemps
                self._mac_temps = MacTemps()
            except Exception as e:  # noqa: BLE001
                log.info("sysstats: no Apple silicon temperature sensors (%s)", e)
        if sys.platform == "win32":
            self._init_wmi()

    def _init_nvidia(self) -> None:
        try:
            warnings.filterwarnings("ignore", category=FutureWarning, message=".*pynvml.*")
            import pynvml
            pynvml.nvmlInit()
            self._nvml = pynvml
            self._gpu_handle = pynvml.nvmlDeviceGetHandleByIndex(0)
            name = pynvml.nvmlDeviceGetName(self._gpu_handle)
            self._gpu_name = name.decode() if isinstance(name, bytes) else name
            log.info("sysstats: NVIDIA GPU %s", self._gpu_name)
        except Exception:  # noqa: BLE001 - no NVIDIA driver / library
            self._nvml = None

    def _init_mac_gpu_name(self) -> None:
        try:
            out = subprocess.check_output(
                ["system_profiler", "SPDisplaysDataType"],
                text=True, stderr=subprocess.DEVNULL, timeout=8,
            )
            m = re.search(r"Chipset Model:\s*(.+)", out)
            if m:
                self._gpu_name = m.group(1).strip()
        except Exception:  # noqa: BLE001
            pass

    def _init_wmi(self) -> None:
        """CPU temperature on Windows needs LibreHardwareMonitor (or
        OpenHardwareMonitor) running with its WMI provider enabled."""
        try:
            warnings.filterwarnings("ignore", category=SyntaxWarning, module="wmi")
            import wmi
        except ImportError:
            return
        for ns in (r"root\LibreHardwareMonitor", r"root\OpenHardwareMonitor"):
            try:
                c = wmi.WMI(namespace=ns)
                list(c.Hardware())
                self._wmi = c
                log.info("sysstats: hardware monitor WMI at %s", ns)
                return
            except Exception:  # noqa: BLE001
                continue
        log.info("sysstats: no hardware monitor WMI; CPU temperature unavailable")

    # ---- readings ------------------------------------------------------

    def cpu_temp(self) -> int:
        if self._mac_temps is not None:
            try:
                return self._mac_temps.read()[0]
            except Exception:  # noqa: BLE001
                return -1
        if self._wmi is not None:
            try:
                for s in self._wmi.Sensor():
                    if s.SensorType == "Temperature" and "CPU" in s.Name:
                        return round(float(s.Value))
            except Exception:  # noqa: BLE001
                pass
        try:
            temps = psutil.sensors_temperatures()
        except (AttributeError, OSError):
            return -1
        for key in ("coretemp", "k10temp", "cpu_thermal", "acpitz", "zenpower"):
            if temps.get(key):
                return round(temps[key][0].current)
        return -1

    def gpu_stats(self) -> tuple[int, int]:
        if self._gpu_handle is not None:
            try:
                nv = self._nvml
                util = nv.nvmlDeviceGetUtilizationRates(self._gpu_handle)
                temp = nv.nvmlDeviceGetTemperature(self._gpu_handle, nv.NVML_TEMPERATURE_GPU)
                return int(util.gpu), int(temp)
            except Exception:  # noqa: BLE001
                return -1, -1
        if sys.platform == "darwin":
            temp = -1
            if self._mac_temps is not None:
                try:
                    temp = self._mac_temps.read()[1]
                except Exception:  # noqa: BLE001
                    temp = -1
            try:
                out = subprocess.check_output(
                    ["ioreg", "-r", "-d", "1", "-w", "0", "-c", "IOAccelerator"],
                    text=True, stderr=subprocess.DEVNULL, timeout=3,
                )
                m = re.search(r'"Device Utilization %"\s*=\s*(\d+)', out)
                return (int(m.group(1)), temp) if m else (-1, temp)
            except Exception:  # noqa: BLE001
                return -1, temp
        return -1, -1

    def ram_used(self, vm) -> int:
        if sys.platform == "darwin":
            # psutil's "available" undercounts on macOS; count free +
            # file-backed pages as reclaimable, like Activity Monitor.
            try:
                out = subprocess.check_output(["vm_stat"], text=True, timeout=3)
                m = re.search(r"page size of (\d+)", out)
                page = int(m.group(1)) if m else 4096

                def pages(key: str) -> int:
                    m2 = re.search(rf"{re.escape(key)}:\s+(\d+)", out)
                    return int(m2.group(1)) if m2 else 0

                return vm.total - (pages("Pages free") + pages("File-backed pages")) * page
            except Exception:  # noqa: BLE001
                pass
        return vm.total - vm.available

    def collect(self) -> dict:
        vm = psutil.virtual_memory()
        used = self.ram_used(vm)
        gpu_pct, gpu_temp = self.gpu_stats()
        return {
            "cpu": round(psutil.cpu_percent(interval=None)),
            "ct": self.cpu_temp(),
            "ram": round(used / vm.total * 100),
            "rb": f"{used / GIB:.1f}/{vm.total / GIB:.1f}GB",
            "gpu": gpu_pct,
            "gt": gpu_temp,
            "gn": self._gpu_name,
            "ok": True,
        }
