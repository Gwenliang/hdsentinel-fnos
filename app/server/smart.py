"""SMART discovery, smartctl invocation and health evaluation.

This module deliberately uses only the Python standard library and the host
smartctl binary.  It is shared by the HTTP service, the CLI and the tests.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
from typing import Any, Iterable

AUTO_TYPES = {"ata", "scsi", "sat", "nvme"}
DISK_NAME_RE = re.compile(
    r"^(sd[a-z]+|vd[a-z]+|xvd[a-z]+|hd[a-z]+|nvme\d+n\d+|mmcblk\d+|sg\d+)$"
)
SCAN_LINE_RE = re.compile(r"^(/dev/\S+)(?:\s+-d\s+(\S+))?")


class SmartError(RuntimeError):
    """Raised when smartctl could not return usable data."""


# ---------------------------------------------------------------------------
# settings / thresholds
# ---------------------------------------------------------------------------

def default_thresholds() -> dict[str, Any]:
    return {
        "temp_warn": {"hdd": 50, "ssd": 60, "nvme": 65},
        "temp_crit": {"hdd": 60, "ssd": 70, "nvme": 75},
        "health_warn": 60,
        "health_crit": 30,
    }


def thresholds_for(settings: dict[str, Any] | None, kind: str) -> tuple[float, float, float, float]:
    """Return (warn_temp, crit_temp, warn_health, crit_health)."""
    s = settings or {}
    defaults = default_thresholds()
    kind = kind if kind in ("hdd", "ssd", "nvme") else "hdd"
    tw = (s.get("temp_warn") or {}).get(kind, defaults["temp_warn"][kind])
    tc = (s.get("temp_crit") or {}).get(kind, defaults["temp_crit"][kind])
    hw = s.get("health_warn", defaults["health_warn"])
    hc = s.get("health_crit", defaults["health_crit"])
    try:
        tw, tc, hw, hc = float(tw), float(tc), float(hw), float(hc)
    except (TypeError, ValueError):
        tw, tc = defaults["temp_warn"][kind], defaults["temp_crit"][kind]
        hw, hc = defaults["health_warn"], defaults["health_crit"]
    if tc <= tw:
        tc = tw + 10
    if hc >= hw:
        hc = max(0, hw - 30)
    return tw, tc, hw, hc


# ---------------------------------------------------------------------------
# primitive helpers
# ---------------------------------------------------------------------------

def _run(cmd: list[str], timeout: int = 20) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            check=False,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        return proc.returncode, proc.stdout or "", proc.stderr or ""
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout or ""
        err = exc.stderr or ""
        if isinstance(out, bytes):
            out = out.decode("utf-8", "replace")
        if isinstance(err, bytes):
            err = err.decode("utf-8", "replace")
        return 124, out, (err or "smartctl 执行超时").strip()
    except OSError as exc:
        return 127, "", f"无法执行 smartctl：{exc}"


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(float(value)) else None
    if isinstance(value, str):
        m = re.match(r"^\s*([+-]?\d+(?:\.\d+)?)", value)
        if m:
            try:
                return float(m.group(1))
            except ValueError:
                return None
    return None


def _int(value: Any) -> int | None:
    n = _num(value)
    return int(n) if n is not None else None


def _as_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        s = value.strip().lower()
        if s in ("1", "true", "yes", "y"):
            return True
        if s in ("0", "false", "no", "n", ""):
            return False
    return None


def _text(value: Any) -> str:
    if isinstance(value, dict):
        for key in ("name", "string", "value"):
            v = value.get(key)
            if v is not None:
                return str(v)
        return ""
    return "" if value is None else str(value)


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _public_raw(j: dict[str, Any]) -> dict[str, Any]:
    """Remove our private transport fields from a smartctl JSON object."""
    return {
        str(k): v for k, v in (j or {}).items()
        if not str(k).startswith("_")
    }


def _iter_attrs(j: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        a for a in _list(_dict(j.get("ata_smart_attributes")).get("table"))
        if isinstance(a, dict)
    ]


# ---------------------------------------------------------------------------
# smartctl discovery
# ---------------------------------------------------------------------------

def find_hdsentinel(app_dir: str | os.PathLike[str] | None = None) -> str | None:
    """Locate the official Hard Disk Sentinel Linux console binary.

    The console only runs on Linux; on a Windows development host return None.
    """
    if os.name != "posix":
        return None
    candidates: list[str] = []
    env = os.environ.get("HDS_HDSENTINEL")
    if env:
        candidates.append(env)
    candidates += ["/usr/local/bin/HDSentinel", "/usr/bin/HDSentinel"]
    if app_dir:
        candidates.append(str(os.path.join(str(app_dir), "bin", "HDSentinel")))
    found = shutil.which("HDSentinel")
    if found:
        candidates.append(found)
    seen: set[str] = set()
    for candidate in candidates:
        if not candidate or candidate in seen:
            continue
        seen.add(candidate)
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def hdsentinel_version(binary: str) -> str:
    if not binary:
        return ""
    rc, out, _ = _run([binary, "-h"], timeout=10)
    for line in out.splitlines():
        if "Hard Disk Sentinel for LINUX" in line:
            return line.strip()
    return ""


def parse_hdsentinel_solid(text: str) -> dict[str, dict[str, Any]]:
    """Parse the output of HDSentinel -solid (device temp health poh ...)."""
    result: dict[str, dict[str, Any]] = {}
    for line in (text or "").splitlines():
        line = line.strip()
        if not line.startswith("/dev/"):
            continue
        parts = line.split()
        if len(parts) < 3:
            continue
        device = parts[0]
        health = _int(parts[2])
        if health is None:
            continue
        result[device] = {
            "health": health,
            "temperature": _num(parts[1]),
        }
    return result


def read_hdsentinel_health(binary: str, timeout: int = 25) -> dict[str, dict[str, Any]]:
    """Run the official Linux console once and return health by device path."""
    if not binary:
        return {}
    rc, out, err = _run([binary, "-solid"], timeout=timeout)
    if rc != 0 and not out.strip():
        return {}
    return parse_hdsentinel_solid(out)


def find_smartctl(app_dir: str | os.PathLike[str] | None = None) -> str | None:
    candidates: list[str] = []
    env = os.environ.get("HDS_SMARTCTL")
    if env:
        candidates.append(env)
    candidates += ["/usr/sbin/smartctl", "/usr/local/sbin/smartctl"]
    if app_dir:
        candidates.append(str(os.path.join(str(app_dir), "bin", "smartctl")))
    found = shutil.which("smartctl")
    if found:
        candidates.append(found)
    seen: set[str] = set()
    for candidate in candidates:
        if not candidate or candidate in seen:
            continue
        seen.add(candidate)
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def discover_devices(smartctl: str | None) -> list[dict[str, Any]]:
    """Return a list of physical block devices.

    lsblk supplies stable metadata.  smartctl --scan is merged in for RAID
    controller members (megaraid, 3ware, ...) that lsblk cannot see.
    """
    devices: list[dict[str, Any]] = []
    lsblk_paths: set[str] = set()

    rc, out, _ = _run(
        ["lsblk", "-J", "-b", "-d", "-o",
         "NAME,SIZE,TYPE,ROTA,MODEL,SERIAL,TRAN,REV,VENDOR,WWN"],
        timeout=12,
    )
    if rc == 0 and out.strip().startswith("{"):
        try:
            data = json.loads(out)
        except json.JSONDecodeError:
            data = {}
        for block in _list(data.get("blockdevices")):
            if not isinstance(block, dict):
                continue
            name = str(block.get("name") or "").strip()
            if block.get("type") != "disk" or not DISK_NAME_RE.match(name):
                continue
            path = "/dev/" + name
            lsblk_paths.add(path)
            devices.append({
                "name": name,
                "path": path,
                "size": _int(block.get("size")),
                "model": str(block.get("model") or "").strip() or None,
                "serial": str(block.get("serial") or "").strip() or None,
                "tran": str(block.get("tran") or "").strip() or None,
                "rota": _as_bool(block.get("rota")),
                "rev": str(block.get("rev") or "").strip() or None,
                "vendor": str(block.get("vendor") or "").strip() or None,
                "wwn": str(block.get("wwn") or "").strip() or None,
                "type": None,
            })

    if smartctl:
        rc, out, _ = _run([smartctl, "--scan"], timeout=15)
        if rc == 0:
            for line in out.splitlines():
                line = line.split("#", 1)[0].strip()
                if not line.startswith("/dev/"):
                    continue
                m = SCAN_LINE_RE.match(line)
                if not m:
                    continue
                path, dtype = m.group(1), m.group(2)
                # The controller node itself is not a disk.
                if re.match(r"^/dev/nvme\d+$", path):
                    continue
                if not DISK_NAME_RE.match(os.path.basename(path)) and not re.match(
                    r"^/dev/(sg\d+|nvd[a-z]+|xvd[a-z]+|vd[a-z]+)$", path
                ):
                    # RAID controller virtual nodes can have another name;
                    # only accept them when smartctl gave an explicit type.
                    if not dtype or dtype in AUTO_TYPES:
                        continue
                if dtype in AUTO_TYPES:
                    # lsblk already gave us this disk and smartctl can
                    # auto-detect its type.
                    continue
                if not dtype:
                    if path in lsblk_paths:
                        continue
                devices.append({
                    "name": os.path.basename(path),
                    "path": path,
                    "size": None,
                    "model": None,
                    "serial": None,
                    "tran": None,
                    "rota": None,
                    "rev": None,
                    "vendor": None,
                    "wwn": None,
                    "type": dtype,
                })

    # de-duplicate by path + explicit controller type
    deduped: list[dict[str, Any]] = []
    seen: set[tuple[str, str | None]] = set()
    for d in devices:
        key = (str(d.get("path")), d.get("type"))
        if key in seen:
            continue
        seen.add(key)
        deduped.append(d)
    deduped.sort(key=lambda d: (str(d.get("path")), str(d.get("type") or "")))
    return deduped


def device_display(device: dict[str, Any]) -> str:
    target = str(device.get("type") or "").strip()
    return target and f"{device.get('path')} ({target})" or str(device.get("path"))


def make_disk_id(device: dict[str, Any], smart: dict[str, Any] | None = None) -> str:
    smart = smart or {}
    serial = str(smart.get("serial_number") or device.get("serial") or "").strip()
    dtype = str(device.get("type") or "").strip()
    size = _int(device.get("size")) or _int(_dict(smart.get("user_capacity")).get("bytes"))
    if serial:
        base = f"serial:{serial}|type:{dtype}|size:{size or ''}"
    else:
        model = str(
            smart.get("model_name")
            or smart.get("scsi_model_name")
            or device.get("model")
            or ""
        ).strip()
        base = f"path:{device.get('path')}|type:{dtype}|model:{model}"
    return hashlib.sha1(base.encode("utf-8", "replace")).hexdigest()[:16]


# ---------------------------------------------------------------------------
# smartctl invocation
# ---------------------------------------------------------------------------

def read_smart(
    smartctl: str,
    device: dict[str, Any],
    avoid_spinup: bool = True,
    timeout: int = 25,
) -> dict[str, Any]:
    """Run smartctl -a -j for one device.

    Returns the parsed JSON object.  A device in standby produces
    {"_standby": True}.  Raises SmartError when smartctl failed or returned
    something that is not JSON.
    """
    cmd = [smartctl, "-a", "-j"]
    if avoid_spinup:
        cmd += ["-n", "standby"]
    dtype = str(device.get("type") or "").strip()
    if dtype:
        cmd += ["-d", dtype]
    cmd.append(str(device.get("path")))
    rc, out, err = _run(cmd, timeout=timeout)
    raw = out.strip()
    combined = (out + "\n" + err).lower()

    if not raw.startswith("{"):
        if "standby" in combined or "sleep mode" in combined or "sleeping" in combined:
            return {"_standby": True, "_exit_status": rc, "_stderr": err}
        detail = (err.strip() or out.strip() or f"smartctl 返回码 {rc}")[:400]
        raise SmartError(detail)

    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        # Some firmware writes a warning before the JSON object.
        start, end = raw.find("{"), raw.rfind("}")
        if start >= 0 and end > start:
            try:
                data = json.loads(raw[start:end + 1])
            except json.JSONDecodeError:
                raise SmartError("smartctl 返回了无法解析的 JSON") from None
        else:
            raise SmartError("smartctl 返回了无法解析的输出") from None
    if not isinstance(data, dict):
        raise SmartError("smartctl 返回的 JSON 不是对象")
    data["_exit_status"] = rc
    if err.strip():
        data["_stderr"] = err.strip()[:1000]

    messages = _list(_dict(data.get("smartctl")).get("messages"))
    message_text = " ".join(str(m.get("string", "")) for m in messages if isinstance(m, dict)).lower()
    if "standby" in message_text or "sleep mode" in message_text:
        return {"_standby": True, "_exit_status": rc, "_stderr": err}
    pm = str(data.get("power_mode") or "").lower()
    if "standby" in pm or "sleep" in pm:
        return {"_standby": True, "_exit_status": rc, "_stderr": err}
    return data


# ---------------------------------------------------------------------------
# parsing
# ---------------------------------------------------------------------------

def _normalize_attrs(j: dict[str, Any]) -> list[dict[str, Any]]:
    attrs: list[dict[str, Any]] = []
    for a in _iter_attrs(j):
        raw = _dict(a.get("raw"))
        flags = _dict(a.get("flags"))
        raw_value = raw.get("value")
        if isinstance(raw_value, (int, float)):
            raw_num: int | float | None = raw_value
        else:
            raw_num = _num(raw_value) if isinstance(raw_value, str) else None
        attrs.append({
            "id": _int(a.get("id")),
            "name": str(a.get("name") or "").strip(),
            "value": _int(a.get("value")),
            "worst": _int(a.get("worst")),
            "threshold": _int(a.get("thresh")),
            "raw": raw_num,
            "raw_string": str(raw.get("string") or raw_value or "").strip(),
            "when_failed": str(a.get("when_failed") or "").strip(),
            "prefailure": _as_bool(flags.get("prefailure")),
            "flags": str(flags.get("string") or "").strip(),
        })
    attrs.sort(key=lambda a: (a["id"] is None, a["id"] or 0))
    return attrs


def _selftest_entries(j: dict[str, Any]) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []

    # ATA / SATA
    standard = _dict(_dict(j.get("ata_smart_self_test_log")).get("standard"))
    for e in _list(standard.get("table")):
        if not isinstance(e, dict):
            continue
        status = e.get("status")
        passed = status.get("passed") if isinstance(status, dict) else None
        entries.append({
            "type": _text(e.get("type")),
            "status": _text(status) or _text(e.get("status")),
            "passed": _as_bool(passed),
            "hours": _int(_dict(e.get("lifetime_hours")).get("hours"))
            if isinstance(e.get("lifetime_hours"), dict)
            else _int(e.get("lifetime_hours")),
            "lba": e.get("lba"),
            "in_progress": "progress" in (_text(status) or "").lower(),
        })

    # SCSI / SAS
    scsi_entries: list[tuple[int, dict[str, Any]]] = []
    for key, value in j.items():
        m = re.match(r"^scsi_self_test_(\d+)$", key)
        if not m or not isinstance(value, dict):
            continue
        result = value.get("result")
        in_progress = bool(value.get("self_test_in_progress")) or (
            "progress" in (_text(result) or "").lower()
        )
        scsi_entries.append((int(m.group(1)), {
            "type": _text(value.get("code")),
            "status": _text(result),
            "passed": False if in_progress else None,
            "hours": _int(_dict(value.get("power_on_time")).get("hours"))
            if isinstance(value.get("power_on_time"), dict)
            else _int(value.get("power_on_time")),
            "lba": value.get("lba"),
            "in_progress": in_progress,
        }))
    for _, e in sorted(scsi_entries, key=lambda x: x[0]):
        entries.append(e)

    # NVMe
    nv = _dict(j.get("nvme_self_test_log"))
    for e in _list(nv.get("table")):
        if not isinstance(e, dict):
            continue
        result = e.get("result")
        entries.append({
            "type": _text(e.get("self_test_code")),
            "status": _text(result),
            "passed": None,
            "hours": _int(e.get("power_on_hours")),
            "lba": None,
            "in_progress": False,
        })
    return entries


def _selftest_state(j: dict[str, Any], entries: list[dict[str, Any]], protocol: str) -> dict[str, Any]:
    in_progress = any(e.get("in_progress") for e in entries)
    stype = next((e.get("type") for e in entries if e.get("in_progress")), None)
    status = next((e.get("status") for e in entries if e.get("in_progress")), "")
    remaining: int | None = None
    estimated: int | None = None

    ata_data = _dict(j.get("ata_smart_data"))
    ata_status = _dict(_dict(ata_data.get("self_test")).get("status"))
    ata_status_text = _text(ata_status)
    if ata_status_text:
        # Even when the test is no longer running, the ATA self-test status
        # word carries the latest result (completed / aborted / failed).
        status = ata_status_text
        if "progress" in ata_status_text.lower():
            in_progress = True
        rem = ata_status.get("remaining_percent")
        if rem is not None:
            remaining = _int(rem)
    polling = _dict(_dict(ata_data.get("self_test")).get("polling_minutes"))
    if in_progress and protocol == "ATA":
        if stype and "long" in stype.lower() and polling.get("extended") is not None:
            estimated = _int(polling.get("extended")) * 60 if _int(polling.get("extended")) else None
        elif polling.get("short") is not None:
            estimated = _int(polling.get("short")) * 60 if _int(polling.get("short")) else None

    nv = _dict(j.get("nvme_self_test_log"))
    current_op = nv.get("current_operation")
    if current_op is not None:
        op_text = _text(current_op)
        op_val = current_op.get("value") if isinstance(current_op, dict) else None
        if op_val not in (None, 0) or (op_text and "no self-test" not in op_text.lower()):
            in_progress = True
            stype = stype or op_text
            status = status or op_text
        pct = nv.get("current_completion_percent")
        if pct is not None:
            remaining = max(0, 100 - int(_num(pct) or 0))
    if in_progress and protocol == "SCSI":
        secs = _int(j.get("scsi_extended_self_test_seconds"))
        if secs and stype and "long" in stype.lower():
            estimated = secs

    return {
        "in_progress": bool(in_progress),
        "type": stype or None,
        "status": status or ("进行中" if in_progress else ""),
        "remaining_percent": remaining,
        "estimated_seconds": estimated,
    }


# ---------------------------------------------------------------------------
# health
# ---------------------------------------------------------------------------

def _count_penalty(count: float, cap: float, base: float = 0.0) -> float:
    if count <= 0:
        return 0.0
    return min(cap, base + 5.0 * math.ceil(math.log2(count + 1)))


def _raw_of(attrs: dict[int, dict[str, Any]], attr_id: int) -> float | None:
    a = attrs.get(attr_id)
    if not a:
        return None
    if a.get("raw") is not None:
        return float(a["raw"])
    return _num(a.get("raw_string"))


def compute_health(
    j: dict[str, Any],
    protocol: str,
    kind: str,
    attrs: list[dict[str, Any]],
    smart_available: bool | None,
    passed: bool | None,
) -> tuple[int | None, list[str]]:
    if smart_available is False:
        return None, ["设备不支持或未启用 SMART"]
    score = 100.0
    notes: list[str] = []
    by_id = {a["id"]: a for a in attrs if a.get("id") is not None}

    if passed is False:
        score -= 50
        notes.append("SMART 综合健康状态未通过")

    if protocol == "NVME":
        log = _dict(j.get("nvme_smart_health_information_log"))
        used = _num(log.get("percentage_used"))
        if used is not None:
            score -= min(50.0, max(0.0, used) * 0.5)
        crit = _int(log.get("critical_warning")) or 0
        if crit:
            bits = crit.bit_count()
            score -= min(60.0, 12.0 * bits)
            if crit & 0x04:  # degraded reliability
                score -= 20
            if crit & 0x08:  # read-only mode
                score -= 25
        media = _int(log.get("media_errors")) or 0
        if media > 0:
            score -= min(40.0, 10.0 + _count_penalty(media, 30.0))
        spare = _num(log.get("available_spare"))
        spare_threshold = _num(log.get("available_spare_threshold"))
        if spare is not None and spare_threshold is not None and spare < spare_threshold:
            score -= min(40.0, (spare_threshold - spare) * 10.0)

    elif protocol == "SCSI":
        scsi = _dict(j.get("scsi_error_counter_log"))
        grown = _int(j.get("scsi_grown_defect_list")) or 0
        if grown > 0:
            score -= min(40.0, 10.0 * math.ceil(math.log2(grown + 1)))
            notes.append(f"已增长缺陷 {grown} 项")
        for section in ("read", "write", "verify"):
            sec = _dict(scsi.get(section))
            uncorrected = _int(sec.get("total_uncorrected_errors")) or 0
            if uncorrected > 0:
                penalty = 25.0 if uncorrected >= 10 else 15.0
                score -= penalty
                label = {"read": "读", "write": "写", "verify": "校验"}[section]
                notes.append(f"{label}未校正错误 {uncorrected} 次")

    else:
        realloc = _raw_of(by_id, 5) or 0
        pending = _raw_of(by_id, 197) or 0
        offline = _raw_of(by_id, 198) or 0
        reported = _raw_of(by_id, 187) or 0
        crc = _raw_of(by_id, 199) or 0
        timeouts = _raw_of(by_id, 188) or 0

        if realloc > 0:
            score -= _count_penalty(realloc, 25.0)
            notes.append(f"重映射扇区 {int(realloc)} 个")
        if pending > 0:
            score -= _count_penalty(pending, 35.0, base=5.0)
            notes.append(f"待映射扇区 {int(pending)} 个")
        if offline > 0:
            score -= _count_penalty(offline, 35.0, base=5.0)
            notes.append(f"离线不可校正扇区 {int(offline)} 个")
        if reported > 0:
            score -= _count_penalty(reported, 20.0)
            notes.append(f"已报告不可校正错误 {int(reported)} 次")
        if crc > 0:
            score -= min(10.0, _count_penalty(crc, 10.0, base=1.0))
            notes.append(f"CRC 校验错误 {int(crc)} 次")
        if timeouts > 0:
            score -= min(10.0, 2.0 + _count_penalty(timeouts, 10.0))

        # Common SSD wear indicators.  The normalised value is usually the
        # remaining-life percentage on drives that expose these attributes.
        if kind == "ssd":
            for aid in (177, 202, 231, 233):
                a = by_id.get(aid)
                if not a:
                    continue
                val = _num(a.get("value"))
                if val is not None and 0 < val <= 100:
                    score = min(score, val)

        for a in attrs:
            wf = str(a.get("when_failed") or "").lower()
            if wf:
                score -= 15.0 if "now" in wf or "fail" in wf else 5.0
                notes.append(f"属性 {a.get('name') or a.get('id')} 曾触发阈值")

    score = max(0.0, min(100.0, score))
    if smart_available is None and passed is None and not attrs and not notes:
        # No SMART evidence at all: don't pretend it is 100%.
        if protocol == "SCSI" and _dict(j.get("smart_status")) == {}:
            return None, ["未读取到 SMART 数据"]
    return int(round(score)), notes


def _warnings(
    j: dict[str, Any],
    protocol: str,
    kind: str,
    attrs: list[dict[str, Any]],
    passed: bool | None,
    temp: float | None,
    health: int | None,
    settings: dict[str, Any] | None,
    selftests: list[dict[str, Any]],
) -> tuple[list[str], bool, bool]:
    warn_temp, crit_temp, warn_health, crit_health = thresholds_for(settings, kind)
    by_id = {a["id"]: a for a in attrs if a.get("id") is not None}
    warnings: list[str] = []
    hard_warn = False
    hard_crit = False

    if passed is False:
        warnings.append("SMART 综合健康状态未通过")
        hard_crit = True

    if protocol == "NVME":
        log = _dict(j.get("nvme_smart_health_information_log"))
        media = _int(log.get("media_errors")) or 0
        if media > 0:
            warnings.append(f"NVMe 介质错误 {media} 次")
            hard_warn = True
        crit = _int(log.get("critical_warning")) or 0
        if crit:
            warnings.append(f"NVMe 严重警告位 0x{crit:02x}")
            hard_crit = True
        spare = _num(log.get("available_spare"))
        spare_threshold = _num(log.get("available_spare_threshold"))
        if spare is not None and spare_threshold is not None and spare < spare_threshold:
            warnings.append(f"NVMe 可用备用空间 {spare:.0f}%（阈值 {spare_threshold:.0f}%）")
            hard_crit = True
        used = _num(log.get("percentage_used"))
        if used is not None and used >= 90:
            warnings.append(f"NVMe 寿命已使用 {used:.0f}%")
            hard_warn = True

    elif protocol == "SCSI":
        grown = _int(j.get("scsi_grown_defect_list")) or 0
        if grown > 0:
            warnings.append(f"已增长缺陷列表 {grown} 项")
            hard_warn = True
        scsi = _dict(j.get("scsi_error_counter_log"))
        for section, label in (("read", "读"), ("write", "写"), ("verify", "校验")):
            sec = _dict(scsi.get(section))
            uncorrected = _int(sec.get("total_uncorrected_errors")) or 0
            if uncorrected > 0:
                warnings.append(f"{label}未校正错误 {uncorrected} 次")
                hard_warn = True
                if uncorrected >= 10:
                    hard_crit = True

    else:
        realloc = _raw_of(by_id, 5) or 0
        pending = _raw_of(by_id, 197) or 0
        offline = _raw_of(by_id, 198) or 0
        reported = _raw_of(by_id, 187) or 0
        crc = _raw_of(by_id, 199) or 0
        timeouts = _raw_of(by_id, 188) or 0
        if realloc > 0:
            warnings.append(f"重映射扇区 {int(realloc)} 个")
            hard_warn = True
        if pending > 0:
            warnings.append(f"待映射扇区 {int(pending)} 个")
            hard_warn = True
            if pending >= 8:
                hard_crit = True
        if offline > 0:
            warnings.append(f"离线不可校正扇区 {int(offline)} 个")
            hard_warn = True
        if reported > 0:
            warnings.append(f"已报告不可校正错误 {int(reported)} 次")
            hard_warn = True
        if crc > 0:
            warnings.append(f"CRC 校验错误 {int(crc)} 次（检查数据线/接口）")
            hard_warn = True
        if timeouts > 0:
            warnings.append(f"命令超时 {int(timeouts)} 次")
            hard_warn = True
        if kind == "ssd":
            for aid in (177, 202, 231, 233):
                val = _num((by_id.get(aid) or {}).get("value"))
                if val is not None:
                    if val <= crit_health:
                        warnings.append(f"SSD 剩余寿命 {val:.0f}%")
                        hard_crit = True
                    elif val <= warn_health:
                        warnings.append(f"SSD 剩余寿命 {val:.0f}%")
                        hard_warn = True

    if temp is not None:
        if temp >= crit_temp:
            warnings.append(f"温度 {temp:.0f}°C 超过危险阈值 {crit_temp:.0f}°C")
            hard_crit = True
        elif temp >= warn_temp:
            warnings.append(f"温度 {temp:.0f}°C 超过预警阈值 {warn_temp:.0f}°C")
            hard_warn = True

    if health is not None:
        if health <= crit_health:
            hard_crit = True
            warnings.append(f"健康度估算 {health}% 低于危险阈值 {crit_health:.0f}%")
        elif health <= warn_health:
            hard_warn = True
            warnings.append(f"健康度估算 {health}% 低于预警阈值 {warn_health:.0f}%")

    for e in selftests[:1]:
        st = str(e.get("status") or "")
        if st and ("fail" in st.lower() or "error" in st.lower()) and "without error" not in st.lower():
            warnings.append(f"最近一次自检：{st}")

    out: list[str] = []
    for w in warnings:
        if w not in out:
            out.append(w)
    return out, hard_warn, hard_crit


def _status_from(
    warnings: list[str],
    health: int | None,
    temp: float | None,
    kind: str,
    settings: dict[str, Any] | None,
    hard_warn: bool = False,
    hard_crit: bool = False,
) -> str:
    warn_temp, crit_temp, warn_health, crit_health = thresholds_for(settings, kind)
    if hard_crit:
        return "crit"
    if temp is not None and temp >= crit_temp:
        return "crit"
    if health is not None and health <= crit_health:
        return "crit"
    if hard_warn or (health is not None and health <= warn_health) or warnings:
        return "warn"
    return "ok"


# ---------------------------------------------------------------------------
# top-level disk parsing
# ---------------------------------------------------------------------------

def parse_disk(
    device: dict[str, Any],
    j: dict[str, Any],
    settings: dict[str, Any] | None = None,
    now: float | None = None,
) -> dict[str, Any]:
    import time as _time

    device = device or {}
    j = j or {}
    now = float(now if now is not None else _time.time())
    devj = _dict(j.get("device"))
    protocol = str(devj.get("protocol") or "").upper()
    if not protocol:
        if "nvme_smart_health_information_log" in j or "nvme_total_capacity" in j:
            protocol = "NVME"
        elif "ata_smart_attributes" in j or "ata_smart_data" in j:
            protocol = "ATA"
        elif any(k.startswith("scsi_") for k in j):
            protocol = "SCSI"

    model = str(
        j.get("model_name")
        or j.get("scsi_model_name")
        or j.get("scsi_product")
        or device.get("model")
        or "未知硬盘"
    ).strip()
    serial = str(j.get("serial_number") or device.get("serial") or "").strip()
    capacity = (
        _int(_dict(j.get("user_capacity")).get("bytes"))
        or _int(j.get("nvme_total_capacity"))
        or _int(device.get("size"))
    )
    rotation = _int(j.get("rotation_rate"))
    tran = str(device.get("tran") or "").strip().lower() or None
    if protocol == "NVME" or tran == "nvme":
        kind = "nvme"
    elif rotation == 0 or device.get("rota") is False:
        kind = "ssd"
    else:
        kind = "hdd"

    if protocol == "NVME":
        nvme_ver = _text(j.get("nvme_version")) or ""
        interface = ("NVMe " + nvme_ver).strip()
    elif j.get("sata_version"):
        interface = _text(j.get("sata_version"))
        if interface and not interface.upper().startswith("SATA"):
            interface = "SATA " + interface
    elif j.get("scsi_transport_protocol"):
        interface = _text(j.get("scsi_transport_protocol"))
    else:
        interface = (protocol or _text(devj.get("type")) or "未知接口").upper()

    smart_support = _dict(j.get("smart_support"))
    smart_available = _as_bool(smart_support.get("available")) if smart_support else None
    passed = _as_bool(_dict(j.get("smart_status")).get("passed"))
    attrs = _normalize_attrs(j) if protocol == "ATA" else []

    temperature = _num(_dict(j.get("temperature")).get("current"))
    if temperature is None:
        temperature = _num(_dict(j.get("nvme_smart_health_information_log")).get("temperature"))
    if temperature is None and protocol == "ATA":
        temperature = _raw_of({a["id"]: a for a in attrs if a.get("id") is not None}, 194)
    temp_trip = _num(_dict(j.get("temperature")).get("drive_trip"))

    pot = _dict(j.get("power_on_time"))
    power_on_hours = _num(pot.get("hours"))
    if power_on_hours is not None and pot.get("minutes") is not None:
        power_on_hours += (_num(pot.get("minutes")) or 0) / 60.0
    if power_on_hours is None and attrs:
        power_on_hours = _raw_of({a["id"]: a for a in attrs if a.get("id") is not None}, 9)
    if power_on_hours is None:
        power_on_hours = _num(_dict(j.get("nvme_smart_health_information_log")).get("power_on_hours"))

    power_cycles = _int(j.get("power_cycle_count"))
    if power_cycles is None:
        power_cycles = _int(_dict(j.get("nvme_smart_health_information_log")).get("power_cycles"))
    if power_cycles is None and attrs:
        power_cycles = _int(_raw_of({a["id"]: a for a in attrs if a.get("id") is not None}, 12))

    selftests = _selftest_entries(j)
    selftest = _selftest_state(j, selftests, protocol)
    health, notes = compute_health(j, protocol, kind, attrs, smart_available, passed)
    warnings, hard_warn, hard_crit = _warnings(
        j, protocol, kind, attrs, passed, temperature, health, settings, selftests
    )
    status = _status_from(
        warnings, health, temperature, kind, settings, hard_warn=hard_warn, hard_crit=hard_crit
    )
    if smart_available is False:
        status = "unsupported"

    nvme = _dict(j.get("nvme_smart_health_information_log"))
    scsi = {
        "error_counter_log": _dict(j.get("scsi_error_counter_log")),
        "grown_defect_list": _int(j.get("scsi_grown_defect_list")),
        "start_stop_cycle_counter": _dict(j.get("scsi_start_stop_cycle_counter")),
    }
    interface_speed = _dict(j.get("interface_speed"))
    messages = [
        {"string": str(m.get("string") or ""), "severity": str(m.get("severity") or "")}
        for m in _list(_dict(j.get("smartctl")).get("messages"))
        if isinstance(m, dict) and m.get("string")
    ]
    disk = {
        "id": make_disk_id(device, j),
        "model": model,
        "serial": serial,
        "device": device_display(device),
        "path": device.get("path"),
        "type": device.get("type"),
        "kind": kind,
        "protocol": protocol or "UNKNOWN",
        "interface": interface,
        "tran": tran,
        "size": capacity,
        "firmware": str(j.get("firmware_version") or j.get("scsi_revision") or device.get("rev") or "").strip() or None,
        "form_factor": _text(j.get("form_factor")) or None,
        "rpm": rotation,
        "logical_block_size": _int(j.get("logical_block_size")),
        "physical_block_size": _int(j.get("physical_block_size")),
        "lu_wwn": str(j.get("logical_unit_id") or "").strip() or None,
        "trim": _dict(j.get("trim")),
        "ata_version": _text(j.get("ata_version")) or None,
        "sata_version": _text(j.get("sata_version")) or None,
        "nvme_version": _text(j.get("nvme_version")) or None,
        "interface_speed": interface_speed,
        "nvme_error_log": _dict(j.get("nvme_error_information_log")),
        "nvme_self_test_log": _dict(j.get("nvme_self_test_log")),
        "nvme_namespaces": _list(j.get("nvme_namespaces")),
        "smart_support": _dict(j.get("smart_support")),
        "smart_available": smart_available,
        "smart_passed": passed,
        "temperature": temperature,
        "temperature_trip": temp_trip,
        "power_on_hours": power_on_hours,
        "power_cycles": power_cycles,
        "health": health,
        "health_heuristic": health,
        "health_source": "heuristic",
        "hds_health": None,
        "health_notes": notes,
        "status": status,
        "warnings": warnings,
        "attributes": attrs,
        "nvme": nvme,
        "scsi": scsi,
        "selftests": selftests,
        "selftest": selftest,
        "messages": messages,
        "smart_exit": _int(j.get("_exit_status")),
        "raw": _public_raw(j),
        "updated_at": now,
        "online": True,
        "standby": False,
        "error": None,
    }
    for key in ("_stderr",):
        if j.get(key):
            disk["smart_stderr"] = str(j[key])[:1000]
    return disk


def minimal_disk(
    device: dict[str, Any],
    status: str,
    error: str | None = None,
    now: float | None = None,
) -> dict[str, Any]:
    import time as _time

    dev = device or {}
    now = float(now if now is not None else _time.time())
    tran = str(dev.get("tran") or "").strip().lower() or None
    if tran == "nvme":
        kind = "nvme"
    elif dev.get("rota") is False:
        kind = "ssd"
    else:
        kind = "hdd"
    return {
        "id": make_disk_id(dev, {}),
        "model": str(dev.get("model") or "未知硬盘").strip(),
        "serial": str(dev.get("serial") or "").strip(),
        "device": device_display(dev),
        "path": dev.get("path"),
        "type": dev.get("type"),
        "kind": kind,
        "protocol": "",
        "interface": (tran or "").upper() or "未知接口",
        "tran": tran,
        "size": _int(dev.get("size")),
        "firmware": str(dev.get("rev") or "").strip() or None,
        "form_factor": None,
        "rpm": None,
        "logical_block_size": None,
        "physical_block_size": None,
        "lu_wwn": None,
        "trim": {},
        "ata_version": None,
        "sata_version": None,
        "nvme_version": None,
        "interface_speed": {},
        "nvme_error_log": {},
        "nvme_self_test_log": {},
        "nvme_namespaces": [],
        "smart_support": {},
        "smart_available": None,
        "smart_passed": None,
        "temperature": None,
        "temperature_trip": None,
        "power_on_hours": None,
        "power_cycles": None,
        "health": None,
        "health_heuristic": None,
        "health_source": "unknown",
        "hds_health": None,
        "health_notes": [],
        "status": status,
        "warnings": [error] if error else [],
        "attributes": [],
        "nvme": {},
        "scsi": {},
        "selftests": [],
        "selftest": {
            "in_progress": False, "type": None, "status": "",
            "remaining_percent": None, "estimated_seconds": None,
        },
        "messages": [],
        "smart_exit": None,
        "raw": {},
        "updated_at": now,
        "online": True,
        "standby": status == "standby",
        "error": error,
    }


def run_report(
    smartctl: str,
    device: dict[str, Any],
    xall: bool = True,
    avoid_spinup: bool = True,
    timeout: int = 40,
) -> dict[str, Any]:
    """Read the complete human-readable smartctl report on demand."""
    cmd = [smartctl, "-x" if xall else "-a"]
    if avoid_spinup:
        cmd += ["-n", "standby"]
    dtype = str(device.get("type") or "").strip()
    if dtype:
        cmd += ["-d", dtype]
    cmd.append(str(device.get("path")))
    rc, out, err = _run(cmd, timeout=timeout)
    return {
        "text": out,
        "stderr": err,
        "exit": rc,
        "xall": bool(xall),
    }


def run_selftest(
    smartctl: str,
    device: dict[str, Any],
    action: str,
    timeout: int = 30,
) -> tuple[bool, str]:
    """Start or abort a SMART self-test.

    Only short, long and abort are accepted.  This function never runs a
    destructive surface write test.
    """
    action = str(action or "").strip().lower()
    if action not in ("short", "long", "abort"):
        raise SmartError("只支持 short、long 或 abort")
    cmd = [smartctl]
    if action == "abort":
        cmd += ["-X"]
    else:
        cmd += ["-t", action]
    dtype = str(device.get("type") or "").strip()
    if dtype:
        cmd += ["-d", dtype]
    cmd.append(str(device.get("path")))
    rc, out, err = _run(cmd, timeout=timeout)
    text = (out + "\n" + err).strip()
    low = text.lower()
    if rc == 0:
        return True, text[:2000]
    if action == "abort":
        if "abort" in low and "error" not in low and "fail" not in low:
            return True, text[:2000]
        if "no test" in low or "not in progress" in low:
            raise SmartError("当前没有正在进行的自检")
    else:
        if "testing has begun" in low or ("self-test" in low and ("start" in low or "begun" in low)):
            if "fail" not in low and "error" not in low:
                return True, text[:2000]
    raise SmartError(text[:400] or f"smartctl 返回码 {rc}")
