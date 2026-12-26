"""Snapshot records, fault grading and deltas.

The fault grading and the "first baseline / only re-alert on worsening"
idea are adapted from ttkl9559-cell/sashealth (MIT).  This module is pure
standard library so it can be shared by the monitor and tests.
"""
from __future__ import annotations

from typing import Any

SNAPSHOT_AUTO_PRESETS = (6, 12, 24, 72, 168)
SNAPSHOT_KEEP_DAYS = 180
SNAPSHOT_KEEP_MAX = 500

FAULT_LABELS = {
    "smart_failed": "SMART 判定失败",
    "uncorr": "不可纠正错误",
    "defects_growth": "缺陷列表增长",
    "pending": "待映射/不可映射扇区",
    "realloc_growth": "重分配扇区增长",
    "media_errors": "NVMe 介质错误",
}

COUNTER_KEYS = ("defects", "uncorrected", "rereads", "reallocated", "pending", "media_errors")
CHANGE_KEYS = COUNTER_KEYS + ("health",)
CHANGE_LABELS = {
    "defects": "缺陷数",
    "uncorrected": "不可纠正",
    "rereads": "重读/重写",
    "reallocated": "重分配扇区",
    "pending": "待映射扇区",
    "media_errors": "介质错误",
    "health": "健康度",
}


def _int(value: Any) -> int:
    if isinstance(value, bool) or value is None:
        return 0
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _number(value: Any) -> float | int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return value
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _attr_raw(disk: dict[str, Any], attr_id: int) -> int:
    for attr in disk.get("attributes") or []:
        if not isinstance(attr, dict) or _int(attr.get("id")) != attr_id:
            continue
        raw = attr.get("raw")
        if raw is None:
            raw = attr.get("raw_string")
        return _int(raw)
    return 0


def human_size(value: Any) -> str:
    try:
        n = float(value)
    except (TypeError, ValueError):
        return "?"
    if n <= 0:
        return "?"
    for unit in ("B", "KB", "MB", "GB", "TB", "PB"):
        if n < 1000:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1000.0
    return f"{n:.1f} EB"


def disk_metrics(disk: dict[str, Any]) -> dict[str, Any]:
    """Extract the fault counters used by sashealth-style snapshots."""
    protocol = str(disk.get("protocol") or "").upper()
    defects = 0
    uncorrected = 0
    rereads = 0
    reallocated = 0
    pending = 0
    media_errors = 0

    if protocol == "SCSI":
        scsi = disk.get("scsi") if isinstance(disk.get("scsi"), dict) else {}
        defects = _int(scsi.get("grown_defect_list"))
        counters = scsi.get("error_counter_log")
        if isinstance(counters, dict):
            for side in ("read", "write", "verify"):
                block = counters.get(side)
                if not isinstance(block, dict):
                    continue
                uncorrected += _int(block.get("total_uncorrected_errors"))
                rereads += _int(block.get("errors_corrected_by_rereads_rewrites"))
    elif protocol == "ATA":
        reallocated = _attr_raw(disk, 5)
        pending = _attr_raw(disk, 197) + _attr_raw(disk, 198)
    elif protocol == "NVME":
        nvme = disk.get("nvme") if isinstance(disk.get("nvme"), dict) else {}
        media_errors = _int(nvme.get("media_errors"))

    smart_ok = disk.get("smart_passed")
    if not isinstance(smart_ok, bool):
        smart_ok = None
    return {
        "defects": defects,
        "uncorrected": uncorrected,
        "rereads": rereads,
        "reallocated": reallocated,
        "pending": pending,
        "media_errors": media_errors,
        "smart_ok": smart_ok,
        "health": _number(disk.get("health")),
        "temperature": _number(disk.get("temperature")),
        "power_on_hours": _number(disk.get("power_on_hours")),
        "capacity": _number(disk.get("size")),
    }


def disk_key(disk: dict[str, Any]) -> str:
    return str(disk.get("id") or disk.get("serial") or disk.get("device") or disk.get("path") or "?")


def grade_fault(metrics: dict[str, Any], prev: dict[str, Any] | None = None) -> tuple[str, str, str, int]:
    """Return (grade, reason, fault_kind, severity).

    Grade is green/yellow/red.  Only red faults have a kind and are fed into
    the push state machine; yellow conditions are shown in snapshots but do
    not trigger a push.
    """
    if metrics.get("smart_ok") is False:
        return "r", "SMART 判定失败", "smart_failed", 0

    uncorrected = _int(metrics.get("uncorrected"))
    if uncorrected > 0:
        return "r", f"存在 {uncorrected} 个不可纠正错误", "uncorr", uncorrected

    defects = _int(metrics.get("defects"))
    if prev is not None:
        delta = defects - _int(prev.get("defects"))
        if delta > 0:
            return "r", f"缺陷列表增长 +{delta}", "defects_growth", delta

    pending = _int(metrics.get("pending"))
    if pending > 0:
        return "r", f"待映射/不可映射扇区 {pending}", "pending", pending

    if prev is not None:
        delta = _int(metrics.get("reallocated")) - _int(prev.get("reallocated"))
        if delta > 0:
            return "r", f"重分配扇区增长 +{delta}", "realloc_growth", delta

    media_errors = _int(metrics.get("media_errors"))
    if media_errors > 0:
        return "r", f"NVMe 介质错误 {media_errors} 次", "media_errors", media_errors

    if _int(metrics.get("rereads")) > 0:
        return "y", f"存在重读/重写 {_int(metrics.get('rereads'))} 次", "", 0
    if defects > 0:
        return "y", f"历史缺陷 {defects}", "", 0
    if _int(metrics.get("reallocated")) > 0:
        return "y", f"历史重分配扇区 {_int(metrics.get('reallocated'))}", "", 0
    return "g", "正常", "", 0


def build_disk_record(disk: dict[str, Any], prev: dict[str, Any] | None = None) -> dict[str, Any]:
    metrics = disk_metrics(disk)
    grade, reason, kind, sev = grade_fault(metrics, prev)
    key = disk_key(disk)
    return {
        "key": key,
        "id": str(disk.get("id") or ""),
        "device": str(disk.get("device") or disk.get("path") or ""),
        "path": str(disk.get("path") or ""),
        "model": str(disk.get("model") or ""),
        "serial": str(disk.get("serial") or ""),
        "kind": str(disk.get("kind") or ""),
        "protocol": str(disk.get("protocol") or ""),
        "capacity": metrics["capacity"],
        "capacity_h": human_size(metrics["capacity"]),
        "health": metrics["health"],
        "temperature": metrics["temperature"],
        "power_on_hours": metrics["power_on_hours"],
        "status": str(disk.get("status") or "unknown"),
        "smart_ok": metrics["smart_ok"],
        "grade": grade,
        "reason": reason,
        "fault_kind": kind,
        "fault_sev": sev,
        "defects": metrics["defects"],
        "uncorrected": metrics["uncorrected"],
        "rereads": metrics["rereads"],
        "reallocated": metrics["reallocated"],
        "pending": metrics["pending"],
        "media_errors": metrics["media_errors"],
    }


def build_disks(disks: list[dict[str, Any]], prev_full: dict[str, Any] | None) -> list[dict[str, Any]]:
    prev_by: dict[str, dict[str, Any]] = {}
    if prev_full:
        for rec in prev_full.get("disks") or []:
            if isinstance(rec, dict) and rec.get("key"):
                prev_by[str(rec["key"])] = rec
    return [build_disk_record(disk, prev_by.get(disk_key(disk))) for disk in disks]


def _smart_label(value: Any) -> str:
    if value is True:
        return "PASSED"
    if value is False:
        return "FAILED"
    return "未知"


def compute_deltas(disks_rec: list[dict[str, Any]], prev_full: dict[str, Any] | None) -> dict[str, list[str]]:
    prev: dict[str, dict[str, Any]] = {}
    if prev_full:
        for rec in prev_full.get("disks") or []:
            if isinstance(rec, dict) and rec.get("key"):
                prev[str(rec["key"])] = rec
    out: dict[str, list[str]] = {}
    for rec in disks_rec:
        key = str(rec.get("key") or "")
        if not key:
            continue
        old = prev.get(key)
        changes: list[str] = []
        if old is None:
            changes.append("新盘加入（无历史基线）")
        else:
            for field in COUNTER_KEYS:
                before = _int(old.get(field))
                after = _int(rec.get(field))
                if after > before:
                    changes.append(
                        f"{CHANGE_LABELS[field]} {before} → {after}（+{after - before}）"
                    )
            old_health = old.get("health")
            new_health = rec.get("health")
            if old_health != new_health:
                changes.append(
                    f"健康度 {old_health if old_health is not None else '--'} → "
                    f"{new_health if new_health is not None else '--'}"
                )
            if bool(old.get("smart_ok")) != bool(rec.get("smart_ok")) or (
                old.get("smart_ok") is None
            ) != (rec.get("smart_ok") is None):
                changes.append(
                    f"健康判定 {_smart_label(old.get('smart_ok'))} → {_smart_label(rec.get('smart_ok'))}"
                )
        if changes:
            out[key] = changes
    return out


def snapshots_differ(disks_rec: list[dict[str, Any]], prev_full: dict[str, Any] | None) -> bool:
    if not prev_full:
        return True
    old = {
        str(rec.get("key")): rec
        for rec in (prev_full.get("disks") or [])
        if isinstance(rec, dict) and rec.get("key")
    }
    new = {str(rec.get("key")): rec for rec in disks_rec if rec.get("key")}
    if set(old) != set(new):
        return True
    for key in new:
        a, b = old[key], new[key]
        for field in CHANGE_KEYS:
            if field == "health":
                if a.get(field) != b.get(field):
                    return True
            elif _int(a.get(field)) != _int(b.get(field)):
                return True
        if a.get("smart_ok") != b.get("smart_ok"):
            return True
    return False


def summary(disks_rec: list[dict[str, Any]]) -> dict[str, int]:
    counts = {"total": len(disks_rec), "green": 0, "yellow": 0, "red": 0}
    for rec in disks_rec:
        grade = str(rec.get("grade") or "g")
        if grade == "r":
            counts["red"] += 1
        elif grade == "y":
            counts["yellow"] += 1
        else:
            counts["green"] += 1
    return counts
