"""CPU/memory/disk/temperature monitor - feeds the top bar's SYS status LED (the
previously-unused 8th/"spare" indicator slot - see hmi/topbar.py and
hmi_qt/topbar.py, both of which read this module's `sysmetrics_monitor`
singleton the same way they read display_data for the other 7).

Deliberately not routed through display_data: these are HMI-only host
stats about the Pi running this process, not boat telemetry, so they don't
belong in the DisplayInfo[] table port - see display_data.py.

Tapping the SYS lamp on either HMI (or in the iPhone app) shows the detail
behind it - CPU / memory / disk usage and the Pi's own temperature. All
three read the same summary_rows() below, so the numbers, wording and
warn/crit coloring can't drift apart between displays.
"""
from __future__ import annotations

import asyncio
import os
import shutil
from dataclasses import dataclass
from typing import Optional

import psutil

from carpediem.config import config
from carpediem.logging_setup import log
from carpediem.publish_status import publish_status
from carpediem.ups_monitor import ups_status

Status = str  # "ok" | "warn" | "crit" 


@dataclass
class SysMetrics:
    cpu_percent: float
    mem_used_mb: float
    mem_total_mb: float
    mem_percent: float
    disk_free_gb: float
    disk_total_gb: float
    disk_used_percent: float
    status: Status
    cpu_temp_c: Optional[float] = None  # None where the platform has no sensor (e.g. Windows dev machine)
    # USB stick (config.sysmetrics.usb_path). usb_mounted None = not monitored
    # (off, or the path doesn't exist); False = the folder is there but nothing
    # is mounted on it, so the free space would really be the SD card's.
    usb_mounted: Optional[bool] = None
    usb_free_gb: Optional[float] = None
    usb_total_gb: Optional[float] = None
    usb_used_percent: Optional[float] = None


def _level(value: float, warn: float, crit: float) -> Status:
    if value >= crit:
        return "crit"
    if value >= warn:
        return "warn"
    return "ok"


def read_cpu_temp_c() -> Optional[float]:
    """The Pi's CPU temperature in Celsius, or None if it can't be read.
    Tries psutil's sensor API first (Linux), then the thermal zone file the
    Pi kernel exposes directly."""
    try:
        sensors = getattr(psutil, "sensors_temperatures", lambda: {})()
        for name in ("cpu_thermal", "cpu-thermal", "coretemp", "k10temp"):
            readings = sensors.get(name)
            if readings:
                return float(readings[0].current)
        for readings in sensors.values():
            if readings:
                return float(readings[0].current)
    except Exception:  # noqa: BLE001 - sensor APIs vary by platform; fall through to the file
        pass
    try:
        with open("/sys/class/thermal/thermal_zone0/temp") as f:
            return int(f.read().strip()) / 1000.0
    except (OSError, ValueError):
        return None


def read_usb(path: str) -> tuple[Optional[bool], Optional[float], Optional[float], Optional[float]]:
    """(mounted, free_gb, total_gb, used_percent) of the USB stick at `path`.
    (None, None, None, None) when it isn't monitored: turned off with an empty
    path, or the path doesn't exist (dev machine). (False, ...) when the folder
    exists but no drive is mounted on it - disk_usage() would then silently
    report the SD card, so that case is reported as "not mounted" instead."""
    if not path or not os.path.exists(path):
        return None, None, None, None
    if not os.path.ismount(path):
        return False, None, None, None
    try:
        usage = shutil.disk_usage(path)
    except OSError:  # a stick that is dropping off the bus can fail here
        return False, None, None, None
    used_percent = usage.used / usage.total * 100 if usage.total else 0.0
    return True, usage.free / (1024 ** 3), usage.total / (1024 ** 3), used_percent


_SEVERITY = {"ok": 0, "warn": 1, "crit": 2}


def _worst(*levels: Status) -> Status:
    return max(levels, key=lambda s: _SEVERITY[s])


class SysMetricsMonitor:
    def __init__(self) -> None:
        self._latest: Optional[SysMetrics] = None
        # cpu_percent(interval=None) measures the delta since its *last*
        # call - if that gap is too short (e.g. this priming call and the
        # first real sample() landing milliseconds apart at startup), the
        # reading is noisy/meaningless, occasionally spiking to a false
        # "crit". A one-time blocking 0.1s call here establishes a clean,
        # accurate baseline so every later interval=None call (including
        # the very first real sample()) measures a real window instead.
        psutil.cpu_percent(interval=0.1)

    @property
    def latest(self) -> Optional[SysMetrics]:
        return self._latest

    def sample(self) -> SysMetrics:
        cfg = config.sysmetrics
        cpu_percent = psutil.cpu_percent(interval=None)
        vm = psutil.virtual_memory()
        disk = shutil.disk_usage(cfg.disk_path)
        disk_used_percent = disk.used / disk.total * 100 if disk.total else 0.0

        cpu_temp_c = read_cpu_temp_c()
        usb_mounted, usb_free_gb, usb_total_gb, usb_used_percent = read_usb(cfg.usb_path)
        levels = [
            _level(cpu_percent, cfg.cpu_warn_percent, cfg.cpu_crit_percent),
            _level(vm.percent, cfg.mem_warn_percent, cfg.mem_crit_percent),
            _level(disk_used_percent, cfg.disk_warn_percent, cfg.disk_crit_percent),
        ]
        if usb_mounted is False:
            levels.append("crit")  # logs, tracks and the repo have nowhere to go
        elif usb_used_percent is not None:
            levels.append(_level(usb_used_percent, cfg.usb_warn_percent, cfg.usb_crit_percent))
        # A hot Pi turns the LED too. No sensor (None) simply doesn't
        # count - a missing reading must never look like a fault.
        if cpu_temp_c is not None:
            levels.append(_level(cpu_temp_c, cfg.cpu_temp_warn_c, cfg.cpu_temp_crit_c))
        status = _worst(*levels)

        metrics = SysMetrics(
            cpu_percent=cpu_percent,
            mem_used_mb=vm.used / (1024 ** 2),
            mem_total_mb=vm.total / (1024 ** 2),
            mem_percent=vm.percent,
            disk_free_gb=disk.free / (1024 ** 3),
            disk_total_gb=disk.total / (1024 ** 3),
            disk_used_percent=disk_used_percent,
            status=status,
            cpu_temp_c=cpu_temp_c,
            usb_mounted=usb_mounted,
            usb_free_gb=usb_free_gb,
            usb_total_gb=usb_total_gb,
            usb_used_percent=usb_used_percent,
        )
        self._latest = metrics
        return metrics

    async def run_forever(self) -> None:
        while True:
            try:
                m = self.sample()
                if m.status != "ok":
                    log(1, f"SysMetrics: status={m.status} | "
                           f"CPU {m.cpu_percent:.1f}% | "
                           f"MEM {m.mem_percent:.1f}% | "
                           f"DISK {m.disk_used_percent:.1f}% used | "
                           f"TEMP {('%.1f' % m.cpu_temp_c) if m.cpu_temp_c is not None else 'n/a'}C")
                else:
                    log(10, f"SysMetrics: CPU {m.cpu_percent:.1f}% | "
                            f"MEM {m.mem_used_mb:.0f}/{m.mem_total_mb:.0f} MB ({m.mem_percent:.1f}%) | "
                            f"DISK {m.disk_free_gb:.1f}/{m.disk_total_gb:.1f} GB free "
                            f"({m.disk_used_percent:.1f}% used) | "
                            f"TEMP {('%.1f' % m.cpu_temp_c) if m.cpu_temp_c is not None else 'n/a'}C | status={m.status}")
            except Exception as exc:  # noqa: BLE001 - keep the poll loop alive
                log(1, f"SysMetrics: sample failed, will retry: {exc}")
            await asyncio.sleep(config.sysmetrics.poll_interval_seconds)


@dataclass
class SysRow:
    label: str
    value: str  # already formatted, e.g. "47%  1.8 / 3.8 GB"
    level: Status  # "ok" | "warn" | "crit" - drives the row's color
    fraction: Optional[float]  # 0..1 for a bar, or None for no bar


def summary_rows(m: SysMetrics) -> list[SysRow]:
    """The lines of the SYS popup (CPU, MEMORY, DISK, USB when monitored, TEMP). Each row's level uses the same
    thresholds that drive the SYS LED (see sample()), so the popup always
    shows which line is responsible for a non-green lamp."""
    cfg = config.sysmetrics
    rows = [
        SysRow("CPU", f"{m.cpu_percent:.0f}%", _level(m.cpu_percent, cfg.cpu_warn_percent, cfg.cpu_crit_percent),
               min(1.0, m.cpu_percent / 100)),
        SysRow("MEMORY", f"{m.mem_percent:.0f}%   {m.mem_used_mb / 1024:.1f} / {m.mem_total_mb / 1024:.1f} GB",
               _level(m.mem_percent, cfg.mem_warn_percent, cfg.mem_crit_percent), min(1.0, m.mem_percent / 100)),
        SysRow("DISK", f"{m.disk_used_percent:.0f}%   {m.disk_free_gb:.1f} GB free",
               _level(m.disk_used_percent, cfg.disk_warn_percent, cfg.disk_crit_percent),
               min(1.0, m.disk_used_percent / 100)),
    ]
    if m.usb_mounted is False:
        rows.append(SysRow("USB", "NOT MOUNTED", "crit", None))
    elif m.usb_used_percent is not None and m.usb_free_gb is not None:
        rows.append(SysRow("USB", f"{m.usb_used_percent:.0f}%   {m.usb_free_gb:.1f} GB free",
                           _level(m.usb_used_percent, cfg.usb_warn_percent, cfg.usb_crit_percent),
                           min(1.0, m.usb_used_percent / 100)))
    if m.cpu_temp_c is None:
        rows.append(SysRow("TEMP", "n/a", "ok", None))
    else:
        rows.append(SysRow("TEMP", f"{m.cpu_temp_c:.1f} °C",
                           _level(m.cpu_temp_c, cfg.cpu_temp_warn_c, cfg.cpu_temp_crit_c),
                           max(0.0, min(1.0, m.cpu_temp_c / 100))))
    return rows


# Module-level singleton, same pattern as display_data.py - both HMI
# engines' top bars import this directly rather than threading it through
# every page/widget constructor.
sysmetrics_monitor = SysMetricsMonitor()


def sys_lamp_state() -> Optional[str]:
    """What the top bar's SYS lamp shows, for both HMI engines: "ok" / "warn" /
    "crit" from the Pi's own health, None (hollow grey) before the first
    sample - or "publish" (purple) when the Pi can't push its data to the
    remote data store the phone app reads (publish_status.py).

    Purple ranks above green and orange but below red: a critical CPU/memory/
    disk/temperature reading is about the Pi itself and must never be hidden
    behind a network problem, so red wins when both are true. The popup then
    still lists the DATA STORE row, so nothing is lost."""
    metrics = sysmetrics_monitor.latest
    status = metrics.status if metrics is not None else None
    if publish_status.failing and status != "crit":
        return "publish"
    return status


def popup_rows(m: SysMetrics) -> list[SysRow]:
    """summary_rows() plus a DATA STORE line while publishing is on, and a UPS
    line while the PLD shutdown monitor is on. Only the Pi's own popups use
    this: the phone's copy of the rows (system_payload) comes from
    summary_rows(), since a phone that can read them by definition has a
    working push, and UPS/GPIO state is local Pi hardware the phone can't
    observe anyway."""
    rows = summary_rows(m)
    store = publish_status.popup_row()
    if store is not None:
        level, text = store
        rows.append(SysRow("DATA STORE", text, level, None))
    ups = ups_status.popup_row()
    if ups is not None:
        level, text = ups
        rows.append(SysRow("UPS", text, level, None))
    return rows
