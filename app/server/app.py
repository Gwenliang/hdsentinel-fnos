"""硬盘哨兵 for fnOS — local HTTP service.

Only the Python standard library is required.  smartctl is invoked as a
subprocess; no shell is used, and only whitelisted self-test actions are
accepted.
"""
from __future__ import annotations

import argparse
import copy
import csv
import datetime as dt
import hmac
import io
import json
import logging
import mimetypes
import os
import signal
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import monitor as monitor_mod
import notify as notify_mod
import smart
import store as store_mod
import surface as surface_mod
import badsector as badsector_mod
import blockread as blockread_mod

APP_VERSION = "1.11.5"
LOG = logging.getLogger("hdsentinel")

DEFAULT_SETTINGS: dict[str, Any] = {
    "interval": 60,
    "retain_days": 30,
    "avoid_spinup": True,
    "repeat_min": 360,
    "notify_recover": True,
    "health_warn": 60,
    "health_crit": 30,
    "snapshot_auto_hours": 6,
    "snapshot_keep_days": 180,
    "snapshot_keep_max": 500,
    "temp_warn": {"hdd": 50, "ssd": 60, "nvme": 65},
    "temp_crit": {"hdd": 60, "ssd": 70, "nvme": 75},
    "pushplus_token": "",
    "webhook_url": "",
    "destructive_password": "",
}

MIME_OVERRIDES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
}


# ---------------------------------------------------------------------------
# settings persistence
# ---------------------------------------------------------------------------

def _merge_nested(defaults: dict[str, Any], loaded: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(defaults)
    for key, value in loaded.items():
        if key in out and isinstance(out[key], dict) and isinstance(value, dict):
            out[key].update(value)
        else:
            out[key] = value
    return out


def load_settings(data_dir: Path) -> dict[str, Any]:
    path = data_dir / "settings.json"
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                old_auth = loaded.get("auth_password")
                merged = _merge_nested(DEFAULT_SETTINGS, loaded)
                if old_auth and not merged.get("destructive_password"):
                    merged["destructive_password"] = old_auth
                merged.pop("auth_password", None)
                return merged
        except (OSError, json.JSONDecodeError) as exc:
            LOG.warning("settings.json 读取失败，使用默认设置: %s", exc)
    return copy.deepcopy(DEFAULT_SETTINGS)


def _bounded_int(payload: dict[str, Any], key: str, current: int, lo: int, hi: int) -> int:
    if key not in payload:
        return int(current)
    value = payload[key]
    if isinstance(value, bool):
        raise ValueError(f"{key} 必须是整数")
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{key} 必须是整数") from None
    if not lo <= n <= hi:
        raise ValueError(f"{key} 超出范围（{lo}–{hi}）")
    return n


def _bounded_float(payload: dict[str, Any], key: str, current: float, lo: float, hi: float) -> float:
    if key not in payload:
        return float(current)
    value = payload[key]
    if isinstance(value, bool):
        raise ValueError(f"{key} 必须是数字")
    try:
        n = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{key} 必须是数字") from None
    if not lo <= n <= hi:
        raise ValueError(f"{key} 超出范围（{lo}–{hi}）")
    return n


def merge_settings(current: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("设置必须是 JSON 对象")
    out = copy.deepcopy(current)

    out["interval"] = _bounded_int(payload, "interval", out.get("interval", 60), 15, 3600)
    out["retain_days"] = _bounded_int(payload, "retain_days", out.get("retain_days", 30), 1, 3650)
    out["repeat_min"] = _bounded_int(payload, "repeat_min", out.get("repeat_min", 360), 0, 10080)
    if "snapshot_auto_hours" in payload:
        snap_hours = _bounded_int(
            payload, "snapshot_auto_hours", out.get("snapshot_auto_hours", 6), 0, 168
        )
        if snap_hours not in (0, 6, 12, 24, 72, 168):
            raise ValueError("自动快照间隔只能是关闭、6、12、24、72 或 168 小时")
        out["snapshot_auto_hours"] = snap_hours
    out["snapshot_keep_days"] = _bounded_int(
        payload, "snapshot_keep_days", out.get("snapshot_keep_days", 180), 1, 3650
    )
    out["snapshot_keep_max"] = _bounded_int(
        payload, "snapshot_keep_max", out.get("snapshot_keep_max", 500), 10, 5000
    )
    out["health_warn"] = _bounded_int(payload, "health_warn", out.get("health_warn", 60), 0, 100)
    out["health_crit"] = _bounded_int(payload, "health_crit", out.get("health_crit", 30), 0, 100)
    if out["health_crit"] >= out["health_warn"]:
        raise ValueError("健康度危险阈值必须小于预警阈值")
    if "avoid_spinup" in payload:
        out["avoid_spinup"] = bool(payload["avoid_spinup"])
    if "notify_recover" in payload:
        out["notify_recover"] = bool(payload["notify_recover"])

    for section in ("temp_warn", "temp_crit"):
        if section in payload:
            incoming = payload[section]
            if not isinstance(incoming, dict):
                raise ValueError(f"{section} 必须是对象")
            current_section = out.get(section) or {}
            for kind in ("hdd", "ssd", "nvme"):
                if kind in incoming:
                    current_section[kind] = _bounded_float(
                        incoming, kind, current_section.get(kind, 0), 20, 100
                    )
            out[section] = current_section
    for kind in ("hdd", "ssd", "nvme"):
        if out["temp_crit"].get(kind, 70) <= out["temp_warn"].get(kind, 50):
            raise ValueError(f"{kind.upper()} 的温度危险阈值必须大于预警阈值")

    if "webhook_url" in payload:
        url = str(payload.get("webhook_url") or "").strip()
        if url:
            if len(url) > 800:
                raise ValueError("Webhook 地址过长")
            if not (url.startswith("http://") or url.startswith("https://")):
                raise ValueError("Webhook 地址必须以 http:// 或 https:// 开头")
        out["webhook_url"] = url

    if payload.get("clear_pushplus"):
        out["pushplus_token"] = ""
    if payload.get("pushplus_token"):
        token = str(payload["pushplus_token"]).strip()
        if len(token) > 800:
            raise ValueError("PushPlus Token 过长")
        out["pushplus_token"] = token

    if payload.get("clear_destructive_password"):
        out["destructive_password"] = ""
    if payload.get("destructive_password"):
        password = str(payload["destructive_password"])
        if len(password) > 128:
            raise ValueError("破坏性测试口令最长 128 个字符")
        out["destructive_password"] = password
    out.pop("auth_password", None)

    return out


def public_settings(settings: dict[str, Any]) -> dict[str, Any]:
    return {
        "interval": settings.get("interval", 60),
        "retain_days": settings.get("retain_days", 30),
        "avoid_spinup": bool(settings.get("avoid_spinup", True)),
        "repeat_min": settings.get("repeat_min", 360),
        "notify_recover": bool(settings.get("notify_recover", True)),
        "snapshot_auto_hours": settings.get("snapshot_auto_hours", 6),
        "snapshot_keep_days": settings.get("snapshot_keep_days", 180),
        "snapshot_keep_max": settings.get("snapshot_keep_max", 500),
        "health_warn": settings.get("health_warn", 60),
        "health_crit": settings.get("health_crit", 30),
        "temp_warn": copy.deepcopy(settings.get("temp_warn") or {}),
        "temp_crit": copy.deepcopy(settings.get("temp_crit") or {}),
        "webhook_url": settings.get("webhook_url", ""),
        "pushplus_configured": bool(settings.get("pushplus_token")),
        "destructive_password_configured": bool(settings.get("destructive_password")),
    }


def save_settings(data_dir: Path, settings: dict[str, Any]) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / "settings.json"
    tmp = data_dir / "settings.json.tmp"
    tmp.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# application context
# ---------------------------------------------------------------------------

class Context:
    def __init__(
        self,
        app_dir: Path,
        data_dir: Path,
        settings: dict[str, Any],
        store: Any,
        notifier: Any,
        monitor: Any,
        surface: Any,
        badsector: Any,
        blockread: Any,
    ):
        self.app_dir = app_dir
        self.data_dir = data_dir
        self.settings = settings
        self.lock = threading.RLock()
        self.store = store
        self.notifier = notifier
        self.monitor = monitor
        self.surface = surface
        self.badsector = badsector
        self.blockread = blockread
        self.started_at = time.time()

    def get_settings(self) -> dict[str, Any]:
        with self.lock:
            return copy.deepcopy(self.settings)

    def replace_settings(self, new_settings: dict[str, Any]) -> None:
        with self.lock:
            self.settings = new_settings


# ---------------------------------------------------------------------------
# HTTP handler
# ---------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    server_version = "HDSentinel-fnOS/" + APP_VERSION
    protocol_version = "HTTP/1.1"
    ctx: Context  # set by main()

    # -- utilities -----------------------------------------------------
    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        LOG.debug("%s - %s", self.address_string(), fmt % args)

    def _settings(self) -> dict[str, Any]:
        return self.ctx.get_settings()

    def _send(self, status: int, body: bytes, content_type: str, extra: dict[str, str] | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; connect-src 'self'; base-uri 'none'; form-action 'self'",
        )
        if extra:
            for key, value in extra.items():
                self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, payload: Any) -> None:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8", {"Cache-Control": "no-store"})

    def _error(self, status: int, message: str) -> None:
        self._json(status, {"ok": False, "error": message})

    def _read_json(self) -> Any:
        length = int(self.headers.get("Content-Length") or 0)
        if length > 1024 * 1024:
            raise ValueError("请求体过大")
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8", "replace"))
        except json.JSONDecodeError:
            raise ValueError("请求体不是合法的 JSON") from None

    def _query(self) -> dict[str, list[str]]:
        return urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)

    # -- dispatch ------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)

        if path == "/api/health":
            self._json(200, {
                "ok": True, "service": "hdsentinel", "version": APP_VERSION,
                "time": int(time.time()),
            })
            return

        settings = self._settings()

        try:
            if path == "/api/overview":
                self._json(200, self._overview_payload())
                return
            if path.startswith("/api/disk/"):
                rest = path[len("/api/disk/"):]
                if "/" in rest:
                    disk_id, sub = rest.split("/", 1)
                    if sub == "report":
                        self._smart_report(disk_id)
                        return
                    self._error(404, "接口不存在")
                    return
                disk_id = rest
                disk = self.ctx.monitor.get_disk(disk_id)
                if not disk:
                    self._error(404, "硬盘不存在或已被移除")
                else:
                    self._json(200, {"ok": True, "disk": disk})
                return
            if path == "/api/surface/status":
                q = self._query()
                disk_id = (q.get("disk") or [""])[0]
                if not disk_id:
                    self._error(400, "缺少 disk 参数")
                    return
                disk = self.ctx.monitor.get_disk(disk_id)
                if not disk:
                    self._error(404, "硬盘不存在或已被移除")
                    return
                self._json(200, self._surface_payload(disk))
                return
            if path == "/api/badsector/status":
                q = self._query()
                disk_id = (q.get("disk") or [""])[0]
                if not disk_id:
                    self._error(400, "缺少 disk 参数")
                    return
                disk = self.ctx.monitor.get_disk(disk_id)
                if not disk:
                    self._error(404, "硬盘不存在或已被移除")
                    return
                self._json(200, self._badsector_payload(disk))
                return
            if path == "/api/badsector/report":
                q = self._query()
                disk_id = (q.get("disk") or [""])[0]
                if not disk_id:
                    self._error(400, "缺少 disk 参数")
                    return
                row = self.ctx.badsector.status(disk_id).get("latest")
                if not row:
                    self._error(404, "没有坏道检测记录")
                    return
                if str((q.get("format") or ["txt"])[0]).lower() == "json":
                    self._json(200, {"ok": True, "scan": row})
                    return
                text = badsector_mod.report_text(row)
                self._send(200, text.encode("utf-8", "replace"), "text/plain; charset=utf-8", {
                    "Content-Disposition": f'attachment; filename="badsector-{disk_id}.txt"',
                    "Cache-Control": "no-store",
                })
                return
            if path == "/api/blockread/status":
                q = self._query()
                disk_id = (q.get("disk") or [""])[0]
                if not disk_id:
                    self._error(400, "缺少 disk 参数")
                    return
                disk = self.ctx.monitor.get_disk(disk_id)
                if not disk:
                    self._error(404, "硬盘不存在或已被移除")
                    return
                self._json(200, self._blockread_payload(disk))
                return
            if path == "/api/blockread/report":
                q = self._query()
                disk_id = (q.get("disk") or [""])[0]
                if not disk_id:
                    self._error(400, "缺少 disk 参数")
                    return
                row = self.ctx.blockread.status(disk_id).get("latest")
                if not row:
                    self._error(404, "没有块级读测记录")
                    return
                if str((q.get("format") or ["txt"])[0]).lower() == "json":
                    self._json(200, {"ok": True, "scan": row})
                    return
                text = blockread_mod.report_text(row)
                self._send(200, text.encode("utf-8", "replace"), "text/plain; charset=utf-8", {
                    "Content-Disposition": f'attachment; filename="blockread-{disk_id}.txt"',
                    "Cache-Control": "no-store",
                })
                return
            if path == "/api/history" or path.startswith("/api/history/"):
                q = self._query()
                disk_id = path[len("/api/history/"):] if path.startswith("/api/history/") else (q.get("disk") or [""])[0]
                if not disk_id:
                    self._error(400, "缺少 disk 参数")
                    return
                try:
                    hours = float((q.get("hours") or ["24"])[0])
                except ValueError:
                    raise ValueError("hours 必须是数字") from None
                if not 0.1 <= hours <= 24 * 3650:
                    raise ValueError("hours 超出范围")
                points = self.ctx.monitor.history(disk_id, hours)
                self._json(200, {"ok": True, "disk_id": disk_id, "hours": hours, "points": points})
                return
            if path == "/api/events":
                q = self._query()
                try:
                    limit = int((q.get("limit") or ["100"])[0])
                except ValueError:
                    limit = 100
                events = self.ctx.monitor.events(max(1, min(1000, limit)), (q.get("disk") or [None])[0])
                self._json(200, {"ok": True, "events": events})
                return
            if path == "/api/snapshots":
                q = self._query()
                all_items = str((q.get("all") or ["0"])[0]).lower() in ("1", "true", "yes")
                try:
                    limit = int((q.get("limit") or ["10"])[0])
                except ValueError:
                    limit = 10
                items = self.ctx.monitor.snapshots(max(1, min(5000, limit)), all_items)
                self._json(200, {
                    "ok": True,
                    "items": items,
                    "total": self.ctx.monitor.snapshot_count(),
                    "auto_hours": int(settings.get("snapshot_auto_hours", 6) or 0),
                    "keep_days": int(settings.get("snapshot_keep_days", 180) or 180),
                    "keep_max": int(settings.get("snapshot_keep_max", 500) or 500),
                })
                return
            if path == "/api/settings":
                self._json(200, {"ok": True, "settings": public_settings(settings)})
                return
            if path == "/api/export.csv":
                self._export_csv()
                return
            if path.startswith("/api/"):
                self._error(404, "接口不存在")
                return
            self._serve_static(path)
        except ValueError as exc:
            self._error(400, str(exc))
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:  # noqa: BLE001
            LOG.exception("GET %s 失败", path)
            self._error(500, f"服务器内部错误：{exc}")

    def do_HEAD(self) -> None:  # noqa: N802
        self.do_GET()

    def do_POST(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        settings = self._settings()
        try:
            if path == "/api/scan":
                try:
                    self.ctx.monitor.scan()
                except Exception as exc:  # noqa: BLE001
                    self._error(503, f"扫描失败：{exc}")
                    return
                self._json(200, self._overview_payload())
                return
            if path == "/api/selftest":
                payload = self._read_json()
                if not isinstance(payload, dict):
                    raise ValueError("请求体必须是 JSON 对象")
                disk_id = str(payload.get("disk") or "").strip()
                action = str(payload.get("action") or "").strip().lower()
                if not disk_id:
                    raise ValueError("缺少 disk 参数")
                if action not in ("short", "long", "abort"):
                    raise ValueError("action 只能是 short、long 或 abort")
                try:
                    result = self.ctx.monitor.start_selftest(disk_id, action)
                except smart.SmartError as exc:
                    self._error(400, str(exc))
                    return
                self._json(200, result)
                return
            if path == "/api/settings":
                payload = self._read_json()
                with self.ctx.lock:
                    new_settings = merge_settings(self.ctx.settings, payload)
                    save_settings(self.ctx.data_dir, new_settings)
                    self.ctx.settings = new_settings
                self.ctx.monitor.update_settings(new_settings)
                self._json(200, {"ok": True, "settings": public_settings(new_settings)})
                return
            if path == "/api/snapshot":
                try:
                    snapshot = self.ctx.monitor.snapshot_now()
                except Exception as exc:  # noqa: BLE001
                    self._error(503, f"创建快照失败：{exc}")
                    return
                self._json(200, {
                    "ok": True,
                    "snapshot": snapshot,
                    "total": self.ctx.monitor.snapshot_count(),
                })
                return
            if path == "/api/test_notify":
                settings_now = self._settings()
                ok, message = self.ctx.notifier.send_test(settings_now)
                self._json(200, {"ok": bool(ok), "message": message})
                return
            if path == "/api/surface/start":
                payload = self._read_json()
                if not isinstance(payload, dict):
                    raise ValueError("请求体必须是 JSON 对象")
                disk_id = str(payload.get("disk") or "").strip()
                if not disk_id:
                    raise ValueError("缺少 disk 参数")
                disk = self.ctx.monitor.get_disk(disk_id)
                if not disk:
                    self._error(404, "硬盘不存在或已被移除")
                    return
                settings_now = self._settings()
                mode = str(payload.get("mode") or "read").strip().lower()
                destructive_allowed = True
                if mode in ("write", "refresh", "repair", "quick"):
                    configured = str(settings_now.get("destructive_password") or "")
                    supplied = str(payload.get("password") or "")
                    if not configured:
                        self._error(403, "请先在设置中设置破坏性测试口令")
                        return
                    if not hmac.compare_digest(supplied, configured):
                        self._error(403, "破坏性测试口令错误")
                        return
                try:
                    self.ctx.surface.start(
                        disk,
                        mode=mode,
                        pattern=str(payload.get("pattern") or "zero"),
                        order=str(payload.get("order") or "sequential"),
                        start_block=payload.get("start_block", 0),
                        end_block=payload.get("end_block", 9999),
                        confirm=str(payload.get("confirm") or ""),
                        destructive_allowed=destructive_allowed,
                    )
                except surface_mod.SurfacePermission as exc:
                    self._error(403, str(exc))
                    return
                except surface_mod.SurfaceConflict as exc:
                    self._error(409, str(exc))
                    return
                except surface_mod.SurfaceError as exc:
                    self._error(400, str(exc))
                    return
                self._json(200, {"ok": True, "status": self._surface_payload(disk)})
                return
            if path == "/api/surface/abort":
                try:
                    active = self.ctx.surface.abort()
                except surface_mod.SurfaceConflict as exc:
                    self._error(409, str(exc))
                    return
                self._json(200, {"ok": True, "active": active})
                return
            if path == "/api/badsector/start":
                payload = self._read_json()
                if not isinstance(payload, dict):
                    raise ValueError("请求体必须是 JSON 对象")
                disk_id = str(payload.get("disk") or "").strip()
                if not disk_id:
                    raise ValueError("缺少 disk 参数")
                disk = self.ctx.monitor.get_disk(disk_id)
                if not disk:
                    self._error(404, "硬盘不存在或已被移除")
                    return
                try:
                    self.ctx.badsector.start(
                        disk,
                        unit=str(payload.get("unit") or "cylinder"),
                        start=payload.get("start", 0),
                        end=payload.get("end", 0),
                        timeout_ms=payload.get("timeout_ms", 3000),
                        accurate=bool(payload.get("accurate")),
                        prevent_sleep=bool(payload.get("prevent_sleep", True)),
                        slow_threshold_ms=payload.get("slow_threshold_ms", 0),
                        b_ms=payload.get("b_ms", 0),
                    )
                except badsector_mod.BadSectorConflict as exc:
                    self._error(409, str(exc))
                    return
                except badsector_mod.BadSectorError as exc:
                    self._error(400, str(exc))
                    return
                self._json(200, {"ok": True, "status": self._badsector_payload(disk)})
                return
            if path == "/api/badsector/stop":
                try:
                    active = self.ctx.badsector.stop()
                except badsector_mod.BadSectorConflict as exc:
                    self._error(409, str(exc))
                    return
                self._json(200, {"ok": True, "active": active})
                return
            if path == "/api/badsector/repair":
                payload = self._read_json()
                if not isinstance(payload, dict):
                    raise ValueError("请求体必须是 JSON 对象")
                disk_id = str(payload.get("disk") or "").strip()
                if not disk_id:
                    raise ValueError("缺少 disk 参数")
                disk = self.ctx.monitor.get_disk(disk_id)
                if not disk:
                    self._error(404, "硬盘不存在或已被移除")
                    return
                settings_now = self._settings()
                configured = str(settings_now.get("destructive_password") or "")
                supplied = str(payload.get("password") or "")
                if not configured:
                    self._error(403, "请先在设置中设置破坏性测试口令")
                    return
                if not hmac.compare_digest(supplied, configured):
                    self._error(403, "破坏性测试口令错误")
                    return
                if str(payload.get("confirm") or "") != "ZERO":
                    self._error(403, "坏道修复需要 confirm=ZERO")
                    return
                try:
                    active = self.ctx.badsector.repair(
                        disk, include_slow=bool(payload.get("include_slow")),
                    )
                except badsector_mod.BadSectorConflict as exc:
                    self._error(409, str(exc))
                    return
                except badsector_mod.BadSectorError as exc:
                    self._error(400, str(exc))
                    return
                self._json(200, {"ok": True, "status": self._badsector_payload(disk), "active": active})
                return
            if path == "/api/badsector/clear":
                payload = self._read_json()
                if not isinstance(payload, dict):
                    raise ValueError("请求体必须是 JSON 对象")
                disk_id = str(payload.get("disk") or "").strip()
                if not disk_id:
                    raise ValueError("缺少 disk 参数")
                try:
                    cleared = self.ctx.badsector.clear(disk_id)
                except badsector_mod.BadSectorConflict as exc:
                    self._error(409, str(exc))
                    return
                self._json(200, {"ok": True, "cleared": cleared})
                return
            if path == "/api/blockread/start":
                payload = self._read_json()
                if not isinstance(payload, dict):
                    raise ValueError("请求体必须是 JSON 对象")
                disk_id = str(payload.get("disk") or "").strip()
                if not disk_id:
                    raise ValueError("缺少 disk 参数")
                disk = self.ctx.monitor.get_disk(disk_id)
                if not disk:
                    self._error(404, "硬盘不存在或已被移除")
                    return
                try:
                    self.ctx.blockread.start(
                        disk,
                        start_lba=payload.get("start_lba", 0),
                        end_lba=payload.get("end_lba"),
                        timeout_ms=payload.get("timeout_ms", 3000),
                        block_size=payload.get("block_size", blockread_mod.DEFAULT_BLOCK_SIZE),
                    )
                except blockread_mod.BlockReadConflict as exc:
                    self._error(409, str(exc))
                    return
                except blockread_mod.BlockReadError as exc:
                    self._error(400, str(exc))
                    return
                self._json(200, {"ok": True, "status": self._blockread_payload(disk)})
                return
            if path == "/api/blockread/stop":
                try:
                    active = self.ctx.blockread.stop()
                except blockread_mod.BlockReadConflict as exc:
                    self._error(409, str(exc))
                    return
                self._json(200, {"ok": True, "active": active})
                return
            if path == "/api/blockread/clear":
                payload = self._read_json()
                if not isinstance(payload, dict):
                    raise ValueError("请求体必须是 JSON 对象")
                disk_id = str(payload.get("disk") or "").strip()
                if not disk_id:
                    raise ValueError("缺少 disk 参数")
                try:
                    cleared = self.ctx.blockread.clear(disk_id)
                except blockread_mod.BlockReadConflict as exc:
                    self._error(409, str(exc))
                    return
                self._json(200, {"ok": True, "cleared": cleared})
                return
            if path.startswith("/api/"):
                self._error(404, "接口不存在")
                return
            self._error(404, "资源不存在")
        except ValueError as exc:
            self._error(400, str(exc))
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:  # noqa: BLE001
            LOG.exception("POST %s 失败", path)
            self._error(500, f"服务器内部错误：{exc}")

    # -- payloads ------------------------------------------------------
    def _overview_payload(self) -> dict[str, Any]:
        data = self.ctx.monitor.overview()
        data["settings"] = public_settings(self._settings())
        data["started_at"] = self.ctx.started_at
        data.setdefault("system", {})["data_dir"] = str(self.ctx.data_dir)
        return data

    def _surface_payload(self, disk: dict[str, Any]) -> dict[str, Any]:
        disk_id = str(disk.get("id") or "")
        data = self.ctx.surface.status(disk_id)
        usage = self.ctx.surface.usage_for(disk)
        settings = self._settings()
        destructive_configured = bool(str(settings.get("destructive_password") or "").strip())
        data.update({
            "ok": True,
            "version": APP_VERSION,
            "usage": usage,
            "destructive_password_configured": destructive_configured,
            "write_allowed": bool(not usage.get("blocked") and destructive_configured),
        })
        return data

    def _badsector_payload(self, disk: dict[str, Any]) -> dict[str, Any]:
        disk_id = str(disk.get("id") or "")
        data = self.ctx.badsector.status(disk_id)
        usage = self.ctx.surface.usage_for(disk)
        settings = self._settings()
        destructive_configured = bool(str(settings.get("destructive_password") or "").strip())
        data.update({
            "ok": True,
            "version": APP_VERSION,
            "usage": usage,
            "destructive_password_configured": destructive_configured,
            "write_allowed": bool(not usage.get("blocked") and destructive_configured),
            "geometry": badsector_mod.geometry(int(disk.get("size") or 0)),
            "default_b_ms": badsector_mod.default_b_ms(disk),
        })
        return data

    def _blockread_payload(self, disk: dict[str, Any]) -> dict[str, Any]:
        disk_id = str(disk.get("id") or "")
        data = self.ctx.blockread.status(disk_id)
        data.update({
            "ok": True,
            "version": APP_VERSION,
            "geometry": blockread_mod.geometry(int(disk.get("size") or 0)),
        })
        return data

    def _smart_report(self, disk_id: str) -> None:
        disk = self.ctx.monitor.get_disk(disk_id)
        if not disk:
            self._error(404, "硬盘不存在或已被移除")
            return
        smartctl = self.ctx.monitor.smartctl
        if not smartctl:
            self._error(503, "未找到 smartctl")
            return
        q = self._query()
        xall = str((q.get("xall") or ["1"])[0]).lower() not in ("0", "false", "no")
        report = smart.run_report(
            smartctl, disk, xall=xall, avoid_spinup=True, timeout=45
        )
        text = str(report.get("text") or "")
        if not text.strip() and report.get("stderr"):
            text = str(report.get("stderr"))
        if (q.get("download") or ["0"])[0] in ("1", "true", "yes"):
            body = text.encode("utf-8", "replace")
            filename = f"smartctl-{disk_id}.txt"
            self._send(200, body, "text/plain; charset=utf-8", {
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Cache-Control": "no-store",
            })
            return
        self._json(200, {
            "ok": True,
            "disk_id": disk_id,
            "text": text,
            "stderr": str(report.get("stderr") or ""),
            "exit": report.get("exit"),
            "xall": xall,
        })

    def _export_csv(self) -> None:
        q = self._query()
        disk_id = (q.get("disk") or [""])[0] or None
        try:
            hours = float((q.get("hours") or ["720"])[0])
        except ValueError:
            raise ValueError("hours 必须是数字") from None
        if not 0.1 <= hours <= 24 * 3650:
            raise ValueError("hours 超出范围")
        rows = self.ctx.store.export_rows(disk_id, hours)
        labels = {d["id"]: d.get("model") for d in self.ctx.monitor.overview().get("disks", [])}
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["time", "disk_id", "model", "temperature_c", "health", "status"])
        for row in rows:
            try:
                when = dt.datetime.fromtimestamp(int(row["ts"])).strftime("%Y-%m-%d %H:%M:%S")
            except (OverflowError, OSError, ValueError):
                when = str(row["ts"])
            writer.writerow([
                when, row["disk_id"], labels.get(row["disk_id"]) or "",
                row["temp"] if row["temp"] is not None else "",
                row["health"] if row["health"] is not None else "",
                row["status"],
            ])
        body = ("\ufeff" + buf.getvalue()).encode("utf-8")
        filename = dt.datetime.now().strftime("hdsentinel-history-%Y%m%d-%H%M%S.csv")
        self._send(200, body, "text/csv; charset=utf-8", {
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        })

    # -- static files --------------------------------------------------
    def _serve_static(self, path: str) -> None:
        rel = path.lstrip("/")
        if rel in ("", "index.html"):
            rel = "index.html"
        if rel in ("favicon.ico", "apple-touch-icon.png"):
            rel = "images/icon_64.png"
        suffix = Path(rel).suffix.lower()
        if suffix not in (".html", ".css", ".js", ".png", ".svg", ".ico", ".json"):
            self._error(404, "资源不存在")
            return
        ui_dir = (self.ctx.app_dir / "ui").resolve()
        target = (ui_dir / rel).resolve()
        try:
            target.relative_to(ui_dir)
        except ValueError:
            self._error(404, "资源不存在")
            return
        if not target.is_file():
            self._error(404, "资源不存在")
            return
        body = target.read_bytes()
        mime = MIME_OVERRIDES.get(suffix) or mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        headers = {"Cache-Control": "no-cache"}
        self._send(200, body, mime, headers)


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def setup_logging() -> None:
    logging.basicConfig(
        level=os.environ.get("HDS_LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


def _default_app_dir() -> Path:
    return Path(__file__).resolve().parent.parent


def main(argv: list[str] | None = None) -> int:
    setup_logging()
    parser = argparse.ArgumentParser(description="硬盘哨兵 for fnOS")
    parser.add_argument("--host", default=os.environ.get("HDS_HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("HDS_PORT", "18766")))
    parser.add_argument("--data", default=os.environ.get("HDS_DATA", ""))
    parser.add_argument("--app", default=os.environ.get("HDS_APP", ""))
    parser.add_argument("--version", action="version", version=APP_VERSION)
    args = parser.parse_args(argv)

    app_dir = Path(args.app).resolve() if args.app else _default_app_dir()
    data_dir = Path(args.data).resolve() if args.data else (app_dir.parent / "data").resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(data_dir, 0o700)
    except OSError:
        pass

    settings = load_settings(data_dir)
    save_settings(data_dir, settings)
    store = store_mod.Store(str(data_dir / "hdsentinel.db"))
    notifier = notify_mod.Notifier(store, lambda: ctx.get_settings(), APP_VERSION)
    ctx_holder: dict[str, Context] = {}

    def current_settings() -> dict[str, Any]:
        return ctx_holder["ctx"].get_settings()

    # Notifier is constructed before the Context exists; swap the getter to
    # the context-backed one after context creation.
    monitor = monitor_mod.Monitor(str(app_dir), settings, store, notifier, APP_VERSION)
    surface = surface_mod.SurfaceTester(
        store,
        notifier,
        APP_VERSION,
        temperature_getter=lambda disk_id: (monitor.get_disk(disk_id) or {}).get("temperature"),
    )
    badsector = badsector_mod.BadSectorScanner(store, notifier, APP_VERSION)
    blockread = blockread_mod.BlockReadScanner(store, notifier, APP_VERSION)
    ctx = Context(app_dir, data_dir, settings, store, notifier, monitor, surface, badsector, blockread)
    ctx_holder["ctx"] = ctx
    notifier.get_settings = current_settings

    Handler.ctx = ctx
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    server.daemon_threads = True
    server.allow_reuse_address = True

    LOG.info("硬盘哨兵 for fnOS %s 启动", APP_VERSION)
    LOG.info("监听 %s:%s，数据目录 %s", args.host, args.port, data_dir)
    LOG.info("smartctl: %s", monitor.smartctl or "未找到")
    LOG.info("smartctl 版本: %s", monitor.smartctl_version or "-")

    notifier.start()
    monitor.start()

    stop_once = threading.Event()

    def shutdown() -> None:
        if stop_once.is_set():
            return
        stop_once.set()
        LOG.info("正在停止服务…")
        surface.stop()
        try:
            badsector.stop()
        except Exception:  # noqa: BLE001
            pass
        try:
            blockread.stop()
        except Exception:  # noqa: BLE001
            pass
        monitor.stop()
        notifier.stop()
        try:
            server.shutdown()
        except Exception:  # noqa: BLE001
            pass
        try:
            store.close()
        except Exception:  # noqa: BLE001
            pass

    def handle_signal(signum: int, _frame: Any) -> None:
        LOG.info("收到信号 %s", signum)
        threading.Thread(target=shutdown, daemon=True).start()

    for sig in (signal.SIGINT, getattr(signal, "SIGTERM", None)):
        if sig is not None:
            try:
                signal.signal(sig, handle_signal)
            except (ValueError, OSError):
                pass

    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        shutdown()
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
