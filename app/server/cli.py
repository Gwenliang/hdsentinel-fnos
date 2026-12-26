#!/usr/bin/env python3
"""hds-sentinel — command line view for the local hdsentinel service."""
from __future__ import annotations

import argparse
import base64
import glob
import json
import os
import sys
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

VERSION = "1.11.5"
DEFAULT_PORT = 18766
STATUS_LABELS = {
    "ok": "良好", "warn": "注意", "crit": "危险",
    "standby": "休眠", "unknown": "未知", "unsupported": "不支持",
}


def find_data_dir() -> str | None:
    env = os.environ.get("HDS_DATA")
    candidates: list[str] = []
    if env:
        candidates.append(env)
    candidates += sorted(glob.glob("/vol*/@appdata/hdsentinel"))
    candidates += sorted(glob.glob("/usr/local/apps/@appdata/hdsentinel"))
    for path in candidates:
        if os.path.isdir(path):
            return path
    return None


def read_auth_password(data_dir: str | None) -> str:
    if not data_dir:
        return ""
    path = os.path.join(data_dir, "settings.json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return str(data.get("auth_password") or "")
    except (OSError, ValueError):
        return ""


def http_json(url: str, password: str, method: str = "GET") -> dict:
    data = b"{}" if method == "POST" else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if password:
        token = base64.b64encode(("hds:" + password).encode("utf-8")).decode("ascii")
        headers["Authorization"] = "Basic " + token
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            body = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        if exc.code == 401:
            raise RuntimeError("服务返回 401 未授权（本应用页面与只读接口默认无需口令；请检查是否有反向代理保护）") from None
        try:
            detail = json.loads(body).get("error") or body[:300]
        except ValueError:
            detail = body[:300] or exc.reason
        raise RuntimeError(f"HTTP {exc.code}: {detail}") from None
    except urllib.error.URLError as exc:
        raise RuntimeError(f"无法连接本地服务：{exc.reason}") from None
    try:
        return json.loads(body)
    except ValueError:
        raise RuntimeError("服务返回了非 JSON 响应") from None


def cell_width(value: str) -> int:
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in value)


def pad(value: str, width: int) -> str:
    return value + " " * max(0, width - cell_width(value))


def print_table(payload: dict) -> None:
    disks = payload.get("disks") or []
    summary = payload.get("summary") or {}
    headers = ["型号", "设备", "状态", "温度", "健康度", "通电(h)"]
    rows = []
    for d in disks:
        rows.append([
            str(d.get("model") or "-"),
            str(d.get("device") or "-"),
            STATUS_LABELS.get(str(d.get("status") or ""), str(d.get("status") or "-")),
            "-" if d.get("temperature") is None else f"{round(float(d['temperature']))}°C",
            "-" if d.get("health") is None else f"{round(float(d['health']))}%",
            "-" if d.get("power_on_hours") is None else str(round(float(d["power_on_hours"]))),
        ])
    widths = [cell_width(h) for h in headers]
    for row in rows:
        for i, value in enumerate(row):
            widths[i] = max(widths[i], cell_width(value))
    print("  ".join(pad(h, widths[i]) for i, h in enumerate(headers)))
    print("  ".join("-" * widths[i] for i in range(len(headers))))
    for row in rows:
        print("  ".join(pad(value, widths[i]) for i, value in enumerate(row)))
    if not rows:
        print("（没有发现硬盘，或 smartctl 读取失败）")
    print()
    print(
        "共 {total} 块 · 良好 {ok} · 注意 {warn} · 危险 {crit} · 休眠 {standby} · 未知 {unknown}".format(
            total=summary.get("total", 0), ok=summary.get("ok", 0), warn=summary.get("warn", 0),
            crit=summary.get("crit", 0), standby=summary.get("standby", 0),
            unknown=summary.get("unknown", 0),
        )
    )


def print_events(payload: dict) -> None:
    events = payload.get("events") or []
    if not events:
        print("没有事件记录。")
        return
    for e in events:
        ts = int(e.get("ts") or 0)
        when = ""
        try:
            import datetime
            when = datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")
        except (OverflowError, OSError, ValueError):
            when = str(ts)
        level = {"info": "信息", "warn": "注意", "crit": "危险"}.get(str(e.get("level")), str(e.get("level")))
        print(f"[{when}] [{level}] {e.get('title') or ''}")
        if e.get("message"):
            print(f"    {e.get('message')}")
        if e.get("notify"):
            if e.get("notify_error"):
                print(f"    推送失败：{e.get('notify_error')}")
            elif e.get("notified"):
                print("    已推送")
            else:
                print("    等待推送")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="硬盘哨兵命令行工具")
    parser.add_argument("--port", type=int, default=int(os.environ.get("HDS_PORT", DEFAULT_PORT)))
    parser.add_argument("--data", default=os.environ.get("HDS_DATA", ""))
    parser.add_argument("--password", default=os.environ.get("HDS_PASSWORD", ""))
    parser.add_argument("--json", action="store_true", help="输出原始 JSON")
    parser.add_argument("--refresh", action="store_true", help="立即重新扫描")
    parser.add_argument("--events", type=int, default=0, metavar="N", help="显示最近 N 条事件")
    parser.add_argument("--version", action="version", version=VERSION)
    args = parser.parse_args(argv)

    data_dir = args.data or find_data_dir()
    password = args.password or read_auth_password(data_dir)
    base = f"http://127.0.0.1:{args.port}"
    try:
        if args.refresh:
            http_json(base + "/api/scan", password, method="POST")
        if args.events:
            payload = http_json(base + f"/api/events?limit={max(1, args.events)}", password)
            if args.json:
                print(json.dumps(payload, ensure_ascii=False, indent=2))
            else:
                print_events(payload)
            return 0
        payload = http_json(base + "/api/overview", password)
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print_table(payload)
        return 0
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
