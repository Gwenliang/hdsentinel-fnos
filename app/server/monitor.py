"""Background sampling, event detection and alert dispatch."""
from __future__ import annotations

import copy
import hashlib
import logging
import socket
import threading
import time
from typing import Any

import smart
import snapshots as snapshot_mod

LOG = logging.getLogger("hdsentinel.monitor")

STATUS_LABELS = {
    "ok": "良好",
    "warn": "注意",
    "crit": "危险",
    "standby": "休眠",
    "unknown": "未知",
    "unsupported": "不支持 SMART",
}


def _providers_configured(settings: dict[str, Any]) -> bool:
    return bool(str(settings.get("pushplus_token") or "").strip()
                or str(settings.get("webhook_url") or "").strip())


def _temp_level(temp: float | None, kind: str, settings: dict[str, Any]) -> int | None:
    if temp is None:
        return None
    warn, crit, _, _ = smart.thresholds_for(settings, kind)
    if temp >= crit:
        return 2
    if temp >= warn:
        return 1
    return 0


class Monitor:
    def __init__(
        self,
        app_dir: str,
        settings: dict[str, Any],
        store: Any,
        notifier: Any,
        version: str = "1.0.0",
    ):
        self.app_dir = app_dir
        self.settings = settings
        self.store = store
        self.notifier = notifier
        self.version = version
        self.smartctl = smart.find_smartctl(app_dir)
        self.smartctl_version = self._smartctl_version()
        self.hdsentinel = smart.find_hdsentinel(app_dir)
        self.hdsentinel_version = smart.hdsentinel_version(self.hdsentinel) if self.hdsentinel else ""
        self._hds_health_cache: dict[str, dict[str, Any]] = {}
        self._hds_health_at = 0.0
        self.hostname = socket.gethostname()
        self.disks: list[dict[str, Any]] = []
        self.by_id: dict[str, dict[str, Any]] = {}
        self.last_scan: float | None = None
        self.last_error: str | None = None
        self.scanning = False
        self.started_at = time.time()
        self._prev: dict[str, dict[str, Any]] = {}
        self._last_alert: dict[str, float] = {}
        self._fault_state: dict[str, dict[str, Any]] = {}
        self._fault_inited = False
        try:
            self._fault_state = self.store.load_alert_state()
            self._fault_inited = self.store.get_meta("fault_alert_inited") == "1"
        except Exception as exc:  # noqa: BLE001
            LOG.warning("读取故障告警状态失败: %s", exc)
        self._last_prune = 0.0
        self._state_lock = threading.Lock()
        self._scan_lock = threading.Lock()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------------
    # lifecycle
    # ------------------------------------------------------------------

    def _smartctl_version(self) -> str:
        if not self.smartctl:
            return ""
        rc, out, _ = smart._run([self.smartctl, "--version"], timeout=5)
        if rc == 0 and out.strip():
            return out.splitlines()[0].strip()
        return ""

    def _official_health(self, now: float) -> dict[str, dict[str, Any]]:
        """Refresh HDSentinel Linux console health at most every 5 minutes."""
        if not self.hdsentinel:
            return self._hds_health_cache
        if self._hds_health_cache and now - self._hds_health_at < 300:
            return self._hds_health_cache
        try:
            data = smart.read_hdsentinel_health(self.hdsentinel)
        except Exception as exc:  # noqa: BLE001
            LOG.warning("HDSentinel Linux console 读取健康度失败: %s", exc)
            return self._hds_health_cache
        if data:
            self._hds_health_cache = data
        self._hds_health_at = now
        return self._hds_health_cache

    @staticmethod
    def _official_entry(disk: dict[str, Any], official: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
        path = str(disk.get("path") or "")
        entry = official.get(path)
        if entry:
            return entry
        # HDSentinel Linux reports NVMe controllers as /dev/nvme0 while
        # smartctl/lsblk use namespace devices such as /dev/nvme0n1.
        for device, value in official.items():
            if path.startswith(device) and path[len(device):].startswith("n"):
                return value
        return None

    def _apply_official_health(
        self,
        disk: dict[str, Any],
        official: dict[str, dict[str, Any]],
        settings: dict[str, Any],
    ) -> None:
        entry = self._official_entry(disk, official)
        if not entry or entry.get("health") is None:
            return
        hds_health = int(entry["health"])
        heuristic = disk.get("health")
        disk["hds_health"] = hds_health
        disk["health_heuristic"] = heuristic
        disk["health"] = hds_health
        disk["health_source"] = "hdsentinel"
        source = self.hdsentinel_version or "Hard Disk Sentinel Linux console"
        notes = list(disk.get("health_notes") or [])
        notes.append(f"{source} 健康度：{hds_health}%")
        if heuristic is not None and heuristic != hds_health:
            notes.append(f"本应用 SMART 估算：{heuristic}%")
        disk["health_notes"] = notes

        warnings = list(disk.get("warnings") or [])
        warn_h, crit_h, warn_health, crit_health = smart.thresholds_for(settings, str(disk.get("kind") or "hdd"))
        status = str(disk.get("status") or "ok")
        if hds_health <= crit_health:
            warnings.append(f"HDSentinel 健康度 {hds_health}% 低于危险阈值 {crit_health:.0f}%")
            if status != "crit":
                status = "crit"
        elif hds_health <= warn_health:
            warnings.append(f"HDSentinel 健康度 {hds_health}% 低于预警阈值 {warn_health:.0f}%")
            if status == "ok":
                status = "warn"
        disk["warnings"] = warnings
        disk["status"] = status

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="hdsentinel-monitor", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout=10)

    def update_settings(self, settings: dict[str, Any]) -> None:
        self.settings = settings
        self._wake.set()

    def wake(self) -> None:
        self._wake.set()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.scan()
            except Exception as exc:  # noqa: BLE001
                LOG.warning("采样失败: %s", exc)
            interval = max(15, min(3600, int(self.settings.get("interval") or 60)))
            self._wake.wait(interval)
            self._wake.clear()
        LOG.info("采样线程已退出")

    # ------------------------------------------------------------------
    # scanning
    # ------------------------------------------------------------------

    def scan(self) -> None:
        with self._scan_lock:
            with self._state_lock:
                self.scanning = True
            try:
                self._scan_locked()
            except Exception as exc:
                with self._state_lock:
                    self.last_error = str(exc)
                    self.last_scan = time.time()
                raise
            finally:
                with self._state_lock:
                    self.scanning = False

    def _scan_locked(self) -> None:
        if not self.smartctl:
            raise RuntimeError("未找到 smartctl，请确认系统已安装 smartmontools")
        settings = copy.deepcopy(self.settings)
        now = time.time()
        official = self._official_health(now)
        try:
            prev_snapshot = self.store.latest_snapshot(full_only=True)
        except Exception:  # noqa: BLE001
            prev_snapshot = None
        devices = smart.discover_devices(self.smartctl)
        new_disks: list[dict[str, Any]] = []
        new_by_id: dict[str, dict[str, Any]] = {}
        seen: set[str] = set()

        for dev in devices:
            try:
                data = smart.read_smart(
                    self.smartctl,
                    dev,
                    avoid_spinup=bool(settings.get("avoid_spinup", True)),
                )
                if data.get("_standby"):
                    disk = smart.minimal_disk(dev, "standby", None, now)
                else:
                    disk = smart.parse_disk(dev, data, settings, now)
            except Exception as exc:  # noqa: BLE001
                LOG.warning("读取 %s 失败: %s", smart.device_display(dev), exc)
                disk = smart.minimal_disk(dev, "unknown", str(exc), now)

            did = str(disk.get("id") or "")
            if not did:
                disk["id"] = hashlib.sha1(
                    f"{disk.get('serial')}|{disk.get('device')}".encode("utf-8", "replace")
                ).hexdigest()[:16]
                did = disk["id"]
            if did in new_by_id:
                # Extremely unlikely (cloned serials / virtual media).  Keep
                # both visible instead of silently dropping one.
                extra = hashlib.sha1(
                    f"{did}|{disk.get('device')}|{disk.get('model')}".encode("utf-8", "replace")
                ).hexdigest()[:8]
                disk["id"] = did[:8] + extra
                did = disk["id"]
            new_by_id[did] = disk
            new_disks.append(disk)
            seen.add(did)
            self._apply_official_health(disk, official, settings)
            self._handle_disk(disk, now, settings, prev_snapshot)

        self._handle_removed(seen, now, settings)
        self._finish_fault_scan(seen, now)

        if now - self._last_prune >= 3600:
            self.store.prune(float(settings.get("retain_days") or 30))
            self._last_prune = now

        with self._state_lock:
            self.disks = new_disks
            self.by_id = new_by_id
            self.last_scan = now
            self.last_error = None

        try:
            self._maybe_auto_snapshot(new_disks, now, settings)
        except Exception as exc:  # noqa: BLE001
            LOG.warning("自动快照失败: %s", exc)

    # ------------------------------------------------------------------
    # event detection
    # ------------------------------------------------------------------

    def _emit(
        self,
        ts: float,
        level: str,
        kind: str,
        title: str,
        message: str,
        disk: dict[str, Any] | None,
        notify: bool,
        settings: dict[str, Any],
    ) -> int:
        notify = bool(notify and _providers_configured(settings))
        eid = self.store.add_event(
            ts,
            level,
            kind,
            title,
            message,
            disk.get("id") if disk else None,
            notify=notify,
        )
        if notify:
            self.notifier.wake()
        return eid

    def _summary(self, disk: dict[str, Any]) -> str:
        parts: list[str] = []
        temp = disk.get("temperature")
        if temp is not None:
            parts.append(f"温度 {float(temp):.0f}°C")
        health = disk.get("health")
        if health is not None:
            parts.append(f"健康度 {health}%")
        warnings = [w for w in (disk.get("warnings") or []) if w]
        # The health/temperature lines already repeat inside warnings.
        extras = [
            w for w in warnings
            if not w.startswith("温度 ") and not w.startswith("健康度估算")
        ]
        if extras:
            parts.extend(extras[:4])
        elif not parts:
            parts.append("暂无可用指标")
        return "；".join(parts)

    @staticmethod
    def _latest_selftest(selftests: list[dict[str, Any]]) -> dict[str, Any] | None:
        candidates = [e for e in selftests if e and not e.get("in_progress")]
        if not candidates:
            return None
        with_hours = [e for e in candidates if e.get("hours") is not None]
        if with_hours:
            return max(with_hours, key=lambda e: float(e.get("hours") or 0))
        return candidates[0]

    @staticmethod
    def _selftest_key(entry: dict[str, Any] | None) -> tuple[Any, ...] | None:
        if not entry:
            return None
        return (entry.get("type"), entry.get("status"), entry.get("hours"))

    @staticmethod
    def _selftest_failed(entry: dict[str, Any] | None) -> tuple[bool, bool]:
        """Return (failed, aborted)."""
        if not entry:
            return False, False
        status = str(entry.get("status") or "").lower()
        if "without error" in status:
            return False, False
        if "abort" in status or "interrupt" in status:
            return False, True
        if any(word in status for word in ("fail", "error", "sector")):
            return True, False
        return False, False

    # ------------------------------------------------------------------
    # reference-style fault state machine
    # ------------------------------------------------------------------

    def _fault_previous_record(
        self, disk: dict[str, Any], prev_snapshot: dict[str, Any] | None
    ) -> dict[str, Any] | None:
        if not prev_snapshot:
            return None
        key = snapshot_mod.disk_key(disk)
        for rec in prev_snapshot.get("disks") or []:
            if isinstance(rec, dict) and str(rec.get("key") or "") == key:
                return rec
        return None

    def _handle_fault(
        self,
        disk: dict[str, Any],
        now: float,
        settings: dict[str, Any],
        prev_snapshot: dict[str, Any] | None,
    ) -> dict[str, Any]:
        """Grade SMART fault counters and push only on new / worse / recovered.

        This follows the sashealth state machine: the first evaluation is a
        silent baseline; an unchanged fault is not pushed again; a higher
        severity is pushed; a cleared fault sends one recovery message.
        Missing/standby reads never count as a recovery.
        """
        status = str(disk.get("status") or "unknown")
        if status in ("standby", "unknown", "unsupported") or disk.get("smart_available") is False:
            return {"changed": False, "kind": "", "sev": 0, "reason": ""}
        did = str(disk.get("id") or "")
        if not did:
            return {"changed": False, "kind": "", "sev": 0, "reason": ""}

        prev_rec = self._fault_previous_record(disk, prev_snapshot)
        rec = snapshot_mod.build_disk_record(disk, prev_rec)
        kind = str(rec.get("fault_kind") or "")
        sev = int(rec.get("fault_sev") or 0)
        reason = str(rec.get("reason") or "")
        old = self._fault_state.get(did) or {}
        old_kind = str(old.get("kind") or "")
        old_sev = int(old.get("sev") or 0)
        old_reason = str(old.get("reason") or "")
        changed = False

        if not self._fault_inited:
            self.store.save_alert_state(did, kind, sev, reason, now)
            if kind:
                self._fault_state[did] = {
                    "kind": kind, "sev": sev, "reason": reason, "updated_ts": int(now),
                }
            else:
                self._fault_state.pop(did, None)
            return {"changed": False, "kind": kind, "sev": sev, "reason": reason}

        model = str(disk.get("model") or "硬盘")
        summary = self._summary(disk)
        if kind:
            if old_kind != kind:
                title = f"{model}：{reason}"
                message = f"故障：{reason}；{summary}"
                self._emit(now, "crit", "fault", title, message, disk, True, settings)
                changed = True
            elif sev > old_sev:
                label = snapshot_mod.FAULT_LABELS.get(kind, kind)
                title = f"{model}：{label}恶化"
                message = f"{old_reason or label} → {reason}；{summary}"
                self._emit(now, "crit", "fault", title, message, disk, True, settings)
                changed = True
            self.store.save_alert_state(did, kind, sev, reason, now)
            self._fault_state[did] = {
                "kind": kind, "sev": sev, "reason": reason, "updated_ts": int(now),
            }
        else:
            if old_kind:
                title = f"{model}：故障已恢复"
                message = f"原故障：{old_reason or snapshot_mod.FAULT_LABELS.get(old_kind, old_kind)}；{summary}"
                self._emit(
                    now, "info", "fault_recover", title, message, disk,
                    bool(settings.get("notify_recover", True)), settings,
                )
                changed = True
            self.store.save_alert_state(did, "", 0, "", now)
            self._fault_state.pop(did, None)
        return {"changed": changed, "kind": kind, "sev": sev, "reason": reason}

    def _finish_fault_scan(self, seen: set[str], now: float) -> None:
        if not self._fault_inited:
            self._fault_inited = True
            try:
                self.store.set_meta("fault_alert_inited", "1")
            except Exception as exc:  # noqa: BLE001
                LOG.warning("保存故障告警基线失败: %s", exc)
        try:
            self.store.clear_alert_state(seen)
        except Exception as exc:  # noqa: BLE001
            LOG.warning("清理故障告警状态失败: %s", exc)
        for did in list(self._fault_state):
            if did not in seen:
                self._fault_state.pop(did, None)

    # ------------------------------------------------------------------
    # history snapshots
    # ------------------------------------------------------------------

    def _prune_snapshots(self, settings: dict[str, Any]) -> None:
        try:
            self.store.prune_snapshots(
                float(settings.get("snapshot_keep_days") or snapshot_mod.SNAPSHOT_KEEP_DAYS),
                int(settings.get("snapshot_keep_max") or snapshot_mod.SNAPSHOT_KEEP_MAX),
            )
        except Exception as exc:  # noqa: BLE001
            LOG.warning("清理历史快照失败: %s", exc)

    def _save_snapshot(
        self,
        disks: list[dict[str, Any]],
        now: float,
        settings: dict[str, Any],
        auto: bool,
    ) -> dict[str, Any]:
        prev = self.store.latest_snapshot(full_only=True)
        records = snapshot_mod.build_disks(disks, prev)
        if auto and prev is not None and not snapshot_mod.snapshots_differ(records, prev):
            rec = self.store.add_snapshot(now, True, True, [], {}, {})
            self._prune_snapshots(settings)
            return rec
        deltas = snapshot_mod.compute_deltas(records, prev)
        summary = snapshot_mod.summary(records)
        rec = self.store.add_snapshot(now, auto, False, records, deltas, summary)
        self._prune_snapshots(settings)
        return rec

    def _maybe_auto_snapshot(
        self,
        disks: list[dict[str, Any]],
        now: float,
        settings: dict[str, Any],
    ) -> None:
        if not disks:
            return
        try:
            hours = int(settings.get("snapshot_auto_hours", 6))
        except (TypeError, ValueError):
            hours = 6
        if hours <= 0:
            return
        last = self.store.latest_snapshot(full_only=False)
        if last and now - int(last.get("ts") or 0) < hours * 3600:
            return
        self._save_snapshot(disks, now, settings, auto=True)

    def snapshot_now(self) -> dict[str, Any]:
        with self._state_lock:
            disks = copy.deepcopy(self.disks)
        if not disks:
            self.scan()
            with self._state_lock:
                disks = copy.deepcopy(self.disks)
        if not disks:
            raise RuntimeError("尚未扫描到硬盘，无法创建快照")
        return self._save_snapshot(disks, time.time(), copy.deepcopy(self.settings), auto=False)

    def snapshots(self, limit: int = 10, all_items: bool = False) -> list[dict[str, Any]]:
        return self.store.snapshots(limit=limit, all_items=all_items)

    def snapshot_count(self) -> int:
        return self.store.snapshot_count()

    def _handle_disk(
        self,
        disk: dict[str, Any],
        now: float,
        settings: dict[str, Any],
        prev_snapshot: dict[str, Any] | None = None,
    ) -> None:
        did = str(disk["id"])
        fault_info = self._handle_fault(disk, now, settings, prev_snapshot)
        prev = self._prev.get(did)
        if prev is None:
            last = self.store.last_sample(did)
            if last:
                prev = {
                    "status": last.get("status"),
                    "temp": last.get("temp"),
                    "health": last.get("health"),
                    "model": disk.get("model"),
                    "tran": disk.get("tran"),
                    "selftest": {},
                    "selftest_key": None,
                }
                self._prev[did] = prev

        current = {
            "status": disk.get("status"),
            "temp": disk.get("temperature"),
            "health": disk.get("health"),
            "model": disk.get("model"),
            "tran": disk.get("tran"),
            "selftest": copy.deepcopy(disk.get("selftest") or {}),
            "selftest_key": self._selftest_key(
                self._latest_selftest(disk.get("selftests") or [])
            ),
        }

        if prev is None:
            if current["status"] == "crit":
                self._last_alert[did] = now
            self._prev[did] = current
            self.store.add_sample(
                now, did, disk.get("temperature"), disk.get("health"), str(disk.get("status") or "unknown")
            )
            return

        prev_status = str(prev.get("status") or "")
        cur_status = str(disk.get("status") or "unknown")
        model = str(disk.get("model") or "硬盘")
        summary = self._summary(disk)

        if prev_status != cur_status:
            if cur_status in ("ok", "warn", "crit"):
                labels = STATUS_LABELS
                title = f"{model}：{labels.get(prev_status, prev_status or '未知')} → {labels.get(cur_status, cur_status)}"
                level = {"ok": "info", "warn": "warn", "crit": "crit"}[cur_status]
                notify = cur_status in ("warn", "crit") and not fault_info.get("changed")
                if cur_status == "ok" and prev_status in ("warn", "crit"):
                    notify = bool(settings.get("notify_recover", True)) and not fault_info.get("changed")
                self._emit(now, level, "status", title, summary, disk, notify, settings)
                if notify:
                    self._last_alert[did] = now
            elif cur_status in ("standby", "unknown", "unsupported"):
                if prev_status in ("ok", "warn", "crit"):
                    title = f"{model}：{STATUS_LABELS.get(prev_status, prev_status)} → {STATUS_LABELS.get(cur_status, cur_status)}"
                    level = "info" if cur_status == "standby" else "warn"
                    self._emit(now, level, "status", title, summary, disk, False, settings)
        else:
            # Temperature threshold crossings that don't change the overall
            # status (for example a disk already in critical health).
            old_temp = prev.get("temp")
            new_temp = disk.get("temperature")
            if old_temp is not None and new_temp is not None:
                kind = str(disk.get("kind") or "hdd")
                old_level = _temp_level(float(old_temp), kind, settings)
                new_level = _temp_level(float(new_temp), kind, settings)
                if old_level is not None and new_level is not None and new_level > old_level and new_level > 0:
                    title = f"{model} 温度{'危险' if new_level >= 2 else '预警'}"
                    level = "crit" if new_level >= 2 else "warn"
                    self._emit(
                        now, level, "temperature", title,
                        f"当前 {float(new_temp):.0f}°C，{summary}",
                        disk, True, settings,
                    )
                    self._last_alert[did] = now

        # Self-test completion / external self-test result detection.
        prev_st = prev.get("selftest") or {}
        cur_st = disk.get("selftest") or {}
        latest = self._latest_selftest(disk.get("selftests") or [])
        cur_key = self._selftest_key(latest)
        prev_key = prev.get("selftest_key")
        finished = bool(prev_st.get("in_progress")) and not bool(cur_st.get("in_progress"))
        external = (
            not bool(cur_st.get("in_progress"))
            and cur_key is not None
            and prev_key is not None
            and cur_key != prev_key
        )
        if finished or external:
            if latest:
                stype = str(latest.get("type") or "自检")
                st = str(latest.get("status") or "未知结果")
                failed, aborted = self._selftest_failed(latest)
                if failed:
                    level, title = "crit", f"{model} 自检失败：{stype}"
                elif aborted:
                    level, title = "info", f"{model} 自检已中止：{stype}"
                else:
                    level, title = "info", f"{model} 自检完成：{stype}"
                hours = latest.get("hours")
                msg = st
                if hours is not None:
                    msg += f"（通电 {hours} 小时）"
                self._emit(now, level, "selftest", title, msg, disk, failed, settings)
            else:
                recent = str(cur_st.get("status") or "")
                if "abort" in recent.lower() or "interrupt" in recent.lower():
                    self._emit(
                        now, "info", "selftest", f"{model} 自检已中止",
                        recent, disk, False, settings,
                    )
                else:
                    self._emit(
                        now, "info", "selftest", f"{model} 自检结束",
                        "自检结束，但未读取到结果记录", disk, False, settings,
                    )

        # Repeat critical alerts.
        repeat_min = int(settings.get("repeat_min") or 0)
        if (
            cur_status == "crit"
            and prev_status == "crit"
            and repeat_min > 0
            and not fault_info.get("kind")
        ):
            last = self._last_alert.get(did)
            if last is None:
                self._last_alert[did] = now
            elif now - last >= repeat_min * 60:
                self._emit(
                    now, "crit", "status_repeat", f"{model} 危险状态持续",
                    summary, disk, True, settings,
                )
                self._last_alert[did] = now

        self.store.add_sample(
            now, did, disk.get("temperature"), disk.get("health"), cur_status
        )
        self._prev[did] = current

    def _handle_removed(self, seen: set[str], now: float, settings: dict[str, Any]) -> None:
        for did in list(self._prev.keys()):
            if did in seen:
                continue
            prev = self._prev.pop(did)
            self._last_alert.pop(did, None)
            model = str(prev.get("model") or "硬盘")
            # USB drives are frequently unplugged; everything else is worth
            # a notification.
            notify = str(prev.get("tran") or "").lower() != "usb"
            self._emit(
                now, "warn", "disk_removed", f"硬盘已移除：{model}",
                "系统中已看不到这块硬盘；如非手动拔出，请检查供电、数据线和硬盘本身。",
                {"id": did, "model": model}, notify, settings,
            )

    # ------------------------------------------------------------------
    # public views
    # ------------------------------------------------------------------

    def _public_disk(self, disk: dict[str, Any], detail: bool = False) -> dict[str, Any]:
        keys = (
            "id", "model", "serial", "device", "path", "type", "kind", "protocol",
            "interface", "tran", "size", "firmware", "form_factor", "rpm",
            "smart_available", "smart_passed", "temperature", "temperature_trip",
            "power_on_hours", "power_cycles", "health", "health_heuristic",
            "health_source", "hds_health", "health_notes", "status",
            "warnings", "updated_at", "online", "standby", "error",
        )
        out: dict[str, Any] = {}
        for key in keys:
            if key in disk:
                out[key] = copy.deepcopy(disk[key])
        selftest = disk.get("selftest") or {}
        out["selftest_in_progress"] = bool(selftest.get("in_progress"))
        if detail:
            for key in (
                "logical_block_size", "physical_block_size", "lu_wwn", "trim",
                "ata_version", "sata_version", "nvme_version", "interface_speed",
                "nvme_error_log", "nvme_self_test_log", "nvme_namespaces",
                "smart_support", "raw",
                "attributes", "nvme", "scsi", "selftests", "selftest", "messages",
                "smart_exit", "smart_stderr",
            ):
                if key in disk:
                    out[key] = copy.deepcopy(disk[key])
        return out

    def overview(self) -> dict[str, Any]:
        with self._state_lock:
            disks = [self._public_disk(d) for d in self.disks]
            last_scan = self.last_scan
            last_error = self.last_error
            scanning = self.scanning
            started_at = self.started_at
        summary = {
            "total": len(disks),
            "ok": 0, "warn": 0, "crit": 0, "standby": 0,
            "unknown": 0, "unsupported": 0,
            "max_temperature": None,
        }
        temps: list[float] = []
        for d in disks:
            st = str(d.get("status") or "unknown")
            if st in summary:
                summary[st] += 1
            if d.get("temperature") is not None:
                temps.append(float(d["temperature"]))
        summary["max_temperature"] = max(temps) if temps else None
        return {
            "monitor": {
                "online": True,
                "scanning": scanning,
                "last_scan": last_scan,
                "last_error": last_error,
                "started_at": started_at,
                "interval": int(self.settings.get("interval") or 60),
            },
            "summary": summary,
            "disks": disks,
            "system": {
                "hostname": self.hostname,
                "smartctl": self.smartctl,
                "smartctl_version": self.smartctl_version,
                "hdsentinel": self.hdsentinel,
                "hdsentinel_version": self.hdsentinel_version,
                "version": self.version,
            },
        }

    def get_disk(self, disk_id: str) -> dict[str, Any] | None:
        with self._state_lock:
            disk = self.by_id.get(disk_id)
            return self._public_disk(disk, detail=True) if disk else None

    def start_selftest(self, disk_id: str, action: str) -> dict[str, Any]:
        if not self.smartctl:
            raise smart.SmartError("未找到 smartctl")
        with self._state_lock:
            disk = self.by_id.get(disk_id)
        if not disk:
            raise smart.SmartError("未找到该硬盘")
        if disk.get("status") == "unsupported":
            raise smart.SmartError("该设备不支持 SMART 自检")
        action = str(action or "").strip().lower()
        ok, text = smart.run_selftest(self.smartctl, disk, action)
        now = time.time()
        with self._state_lock:
            current = self.by_id.get(disk_id)
            if current is not None:
                st = current.get("selftest") or {}
                if action in ("short", "long"):
                    st.update({
                        "in_progress": True,
                        "type": f"{action.capitalize()} self-test",
                        "status": "已提交，等待设备开始",
                        "remaining_percent": None,
                    })
                else:
                    st.update({"in_progress": False, "status": "已中止"})
                current["selftest"] = st
                current["selftest_in_progress"] = bool(st.get("in_progress"))
        if action == "abort":
            title = f"{disk.get('model') or '硬盘'}：已中止自检"
        else:
            title = f"{disk.get('model') or '硬盘'}：已启动{'短' if action == 'short' else '长'}自检"
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        detail = " ".join(lines[-2:]) if lines else "命令已提交"
        self._emit(now, "info", "selftest", title, detail[:300], disk, False, self.settings)
        # Let the background sampler pick up the in-progress state shortly.
        timer = threading.Timer(2.0, self._wake.set)
        timer.daemon = True
        timer.start()
        return {"ok": True, "action": action, "message": text[:600]}

    def history(self, disk_id: str, hours: float) -> list[dict[str, Any]]:
        return self.store.history(disk_id, hours=hours)

    def events(self, limit: int = 100, disk_id: str | None = None) -> list[dict[str, Any]]:
        return self.store.events(limit=limit, disk_id=disk_id)
