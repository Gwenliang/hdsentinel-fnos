"""Outbound alert delivery: PushPlus and generic JSON webhooks."""
from __future__ import annotations

import datetime as _dt
import json
import logging
import os
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Callable

LOG = logging.getLogger("hdsentinel.notify")


def _has_provider(settings: dict[str, Any]) -> bool:
    return bool(str(settings.get("pushplus_token") or "").strip()
                or str(settings.get("webhook_url") or "").strip())


def _post_json(url: str, payload: dict[str, Any], timeout: int = 12) -> tuple[bool, str]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "User-Agent": "hdsentinel-fnos/1.11.5",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(65536).decode("utf-8", "replace")
            if not 200 <= resp.status < 300:
                return False, f"HTTP {resp.status}: {raw[:160]}"
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                return True, raw[:160]
            if isinstance(data, dict) and "code" in data:
                code = data.get("code")
                if code not in (0, 200, "0", "200", None):
                    return False, f"响应 code={code}: {data.get('msg') or data.get('message') or raw[:160]}"
            if isinstance(data, dict) and data.get("errcode") not in (None, 0, "0"):
                return False, f"响应 errcode={data.get('errcode')}: {data.get('errmsg') or raw[:160]}"
            return True, raw[:160]
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read(4096).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            raw = ""
        return False, f"HTTP {exc.code}: {raw[:160]}"
    except Exception as exc:  # noqa: BLE001
        return False, f"{type(exc).__name__}: {exc}"


def _message_plain(event: dict[str, Any]) -> str:
    title = str(event.get("title") or "硬盘哨兵")
    message = str(event.get("message") or "")
    ts = event.get("ts") or int(time.time())
    try:
        when = _dt.datetime.fromtimestamp(int(ts)).strftime("%Y-%m-%d %H:%M:%S")
    except (OverflowError, OSError, ValueError):
        when = ""
    parts = [title]
    if message:
        parts.append(message)
    if when:
        parts.append(f"时间：{when}")
    return "\n".join(parts)


def _message_html(event: dict[str, Any]) -> str:
    title = str(event.get("title") or "硬盘哨兵")
    message = str(event.get("message") or "")
    ts = event.get("ts") or int(time.time())
    try:
        when = _dt.datetime.fromtimestamp(int(ts)).strftime("%Y-%m-%d %H:%M:%S")
    except (OverflowError, OSError, ValueError):
        when = ""
    escaped_title = _html_escape(title)
    escaped_message = _html_escape(message).replace("\n", "<br>")
    return (
        f"<div style=\"font-family:system-ui,-apple-system,Segoe UI,sans-serif;line-height:1.6\">"
        f"<h3 style=\"margin:0 0 12px\">{escaped_title}</h3>"
        f"<p style=\"margin:0 0 8px\">{escaped_message}</p>"
        f"<p style=\"margin:0;color:#64748b;font-size:12px\">{_html_escape(when)}</p>"
        f"</div>"
    )


def _html_escape(value: Any) -> str:
    s = str(value)
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


class Notifier:
    def __init__(
        self,
        store: Any,
        get_settings: Callable[[], dict[str, Any]],
        version: str = "1.0.0",
    ):
        self.store = store
        self.get_settings = get_settings
        self.version = version
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._run, name="hdsentinel-notify", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout=5)

    def wake(self) -> None:
        self._wake.set()

    # ------------------------------------------------------------------
    # delivery
    # ------------------------------------------------------------------

    def _send(self, event: dict[str, Any], settings: dict[str, Any]) -> tuple[bool, str]:
        errors: list[str] = []
        delivered = False
        token = str(settings.get("pushplus_token") or "").strip()
        if token:
            url = str(os.environ.get("HDS_PUSHPLUS_URL")
                      or settings.get("pushplus_url")
                      or "https://www.pushplus.plus/send").strip()
            payload = {
                "token": token,
                "title": f"硬盘哨兵 · {event.get('title') or '告警'}",
                "content": _message_html(event),
                "template": "html",
            }
            ok, msg = _post_json(url, payload)
            if ok:
                delivered = True
            else:
                errors.append("PushPlus: " + msg)
        url = str(settings.get("webhook_url") or "").strip()
        if url:
            payload = {
                "source": "hdsentinel",
                "version": self.version,
                "title": event.get("title") or "硬盘哨兵",
                "message": event.get("message") or "",
                "text": _message_plain(event),
                "level": event.get("level") or "info",
                "kind": event.get("kind") or "notice",
                "disk_id": event.get("disk_id"),
                "ts": int(event.get("ts") or time.time()),
            }
            ok, msg = _post_json(url, payload)
            if ok:
                delivered = True
            else:
                errors.append("Webhook: " + msg)
        if not token and not url:
            return False, "未配置 PushPlus Token 或 Webhook 地址"
        if delivered and errors:
            return True, "; ".join(errors)
        if delivered:
            return True, ""
        return False, "; ".join(errors) or "推送失败"

    def _process(self, event: dict[str, Any]) -> None:
        settings = self.get_settings()
        ok, error = False, ""
        for attempt in range(3):
            ok, error = self._send(event, settings)
            if ok:
                break
            if attempt < 2:
                time.sleep(3 * (attempt + 1))
        if ok:
            self.store.mark_event(int(event["id"]), True, "")
            return
        # Reference-style persistent retry: keep the event pending with a
        # capped backoff instead of dropping it after the first burst.
        attempts = int(event.get("notify_attempts") or 0) + 3
        delay = min(3600, 300 * max(1, attempts // 3))
        self.store.mark_event_retry(
            int(event["id"]), error, attempts, int(time.time()) + delay
        )

    def _run(self) -> None:
        while not self._stop.is_set():
            self._wake.wait(30)
            self._wake.clear()
            if self._stop.is_set():
                break
            try:
                events = self.store.pending_events(50)
            except Exception as exc:  # noqa: BLE001
                LOG.warning("读取待发送事件失败: %s", exc)
                continue
            for event in events:
                if self._stop.is_set():
                    break
                try:
                    self._process(event)
                except Exception as exc:  # noqa: BLE001
                    LOG.warning("发送告警失败: %s", exc)
                    self.store.mark_event(int(event["id"]), True, str(exc))
        LOG.info("通知线程已退出")

    def send_test(self, settings: dict[str, Any] | None = None) -> tuple[bool, str]:
        s = settings or self.get_settings()
        event = {
            "id": 0,
            "ts": int(time.time()),
            "title": "测试通知",
            "message": "这是一条来自硬盘哨兵的测试消息。",
            "level": "info",
            "kind": "test",
            "disk_id": None,
        }
        if not _has_provider(s):
            return False, "未配置 PushPlus Token 或 Webhook 地址"
        return self._send(event, s)
