"""DiskGenius-style cylinder bad-sector detection and zero-fill repair."""
from __future__ import annotations

import json
import logging
import os
import signal
import stat
import subprocess
import threading
import time
from typing import Any

import surface as surface_mod

LOG = logging.getLogger("hdsentinel.badsector")

HEADS = 255
SECTORS_PER_TRACK = 63
SECTOR_SIZE = 512
SECTORS_PER_CYLINDER = HEADS * SECTORS_PER_TRACK
CYLINDER_BYTES = SECTORS_PER_CYLINDER * SECTOR_SIZE
CLASS_KEYS = ("excellent", "good", "normal", "fair", "poor", "serious", "damaged")
# DiskGenius 5.x/6.2 .rpt headers store a per-device base B; the six latency
# boundaries are B/5, B, 2B, 3B, 4B, 6B.  B itself is not a fixed global
# value.  These are the samples available from the calibration audit:
# NVMe=80, SAS HDD=345 (5.4.6 sample), USB HDD=480~485, USB flash=1047.
CLASS_FACTORS = (0.2, 1.0, 2.0, 3.0, 4.0, 6.0)
DEFAULT_B_MS = 480.0
CLASS_LABELS = {
    "excellent": "优秀",
    "good": "良好",
    "normal": "正常",
    "fair": "一般",
    "poor": "欠佳",
    "serious": "严重",
    "damaged": "损坏",
}
MAX_DETAILS = 5000
MAX_BAD_SECTORS = 4096


class BadSectorError(RuntimeError):
    pass


class BadSectorConflict(BadSectorError):
    pass


def geometry(size: int) -> dict[str, Any]:
    size = max(0, int(size))
    total_sectors = size // SECTOR_SIZE
    total_cylinders = max(1, (total_sectors + SECTORS_PER_CYLINDER - 1) // SECTORS_PER_CYLINDER) if total_sectors else 0
    return {
        "total_bytes": size,
        "total_sectors": total_sectors,
        "total_cylinders": total_cylinders,
        "cylinder_bytes": CYLINDER_BYTES,
        "sectors_per_cylinder": SECTORS_PER_CYLINDER,
        "heads": HEADS,
        "sectors_per_track": SECTORS_PER_TRACK,
        "sector_size": SECTOR_SIZE,
        "total_mb": max(1, size // (1024 * 1024)),
    }


def normalize_range(unit: str, start: int, end: int, size: int) -> dict[str, Any]:
    unit = str(unit or "cylinder").strip().lower()
    if unit not in ("cylinder", "sector", "mb"):
        raise BadSectorError("范围单位只能是 cylinder、sector 或 mb")
    try:
        start = int(start)
        end = int(end)
    except (TypeError, ValueError):
        raise BadSectorError("起止范围必须是整数") from None
    if start < 0 or end < 0 or start > end:
        raise BadSectorError("起止范围无效")
    geo = geometry(size)
    if unit == "cylinder":
        if end >= geo["total_cylinders"]:
            raise BadSectorError(f"柱面范围超出磁盘上限（0–{max(0, geo['total_cylinders'] - 1)}）")
        start_cyl, end_cyl = start, end
    elif unit == "sector":
        max_sector = max(0, geo["total_sectors"] - 1)
        if end > max_sector:
            raise BadSectorError(f"扇区范围超出磁盘上限（0–{max_sector}）")
        start_cyl = start // SECTORS_PER_CYLINDER
        end_cyl = end // SECTORS_PER_CYLINDER
    else:
        max_mb = max(0, geo["total_mb"] - 1)
        if end > max_mb:
            raise BadSectorError(f"容量范围超出磁盘上限（0–{max_mb} MB）")
        start_byte = start * 1024 * 1024
        end_byte = min(size, (end + 1) * 1024 * 1024)
        start_cyl = start_byte // CYLINDER_BYTES
        end_cyl = max(start_cyl, (max(0, end_byte - 1)) // CYLINDER_BYTES)
    start_byte = start_cyl * CYLINDER_BYTES
    end_byte = min(size, (end_cyl + 1) * CYLINDER_BYTES)
    total_bytes = 0
    for cyl in range(start_cyl, end_cyl + 1):
        total_bytes += min(CYLINDER_BYTES, max(0, size - cyl * CYLINDER_BYTES))
    return {
        "unit": unit,
        "start_value": start,
        "end_value": end,
        "start_cylinder": int(start_cyl),
        "end_cylinder": int(end_cyl),
        "start_byte": int(start_byte),
        "end_byte": int(end_byte),
        "total_cylinders": int(end_cyl - start_cyl + 1),
        "total_bytes": int(total_bytes),
    }


def thresholds_for_b(b_ms: float) -> tuple[float, ...]:
    b = float(b_ms) if b_ms and float(b_ms) > 0 else DEFAULT_B_MS
    return tuple(b * factor for factor in CLASS_FACTORS)


def default_b_ms(disk: dict[str, Any]) -> float:
    """Device-class fallback for DiskGenius' per-device B base.

    The original's B-producing rule is still unknown (5.x/6.2 are protected).
    These defaults come from the five available .rpt samples.  Users can
    override B in the UI/API for a more precise local calibration.
    """
    protocol = str(disk.get("protocol") or "").upper()
    kind = str(disk.get("kind") or "").lower()
    interface = str(disk.get("interface") or "").lower()
    if protocol == "NVME" or kind == "nvme":
        return 80.0
    if "usb" in interface:
        return 1047.0 if kind in ("ssd", "nvme") else 480.0
    if protocol == "SCSI" and kind == "hdd":
        return 345.0
    if kind == "ssd":
        return 80.0
    return DEFAULT_B_MS


def classify_ms(
    elapsed_ms: float,
    error: Exception | None,
    timeout_ms: int,
    b_ms: float | None = None,
) -> str:
    """Classify one cylinder read.

    DiskGenius' seven buckets follow B/5, B, 2B, 3B, 4B, 6B.  "damaged" is
    reserved for I/O errors and reads exceeding the configured timeout;
    a successful but very slow read stays in "serious" (the exact >6B
    boundary still needs an original-DG result-window sample).
    """
    if error is not None:
        return "damaged"
    if timeout_ms > 0 and elapsed_ms > float(timeout_ms):
        return "damaged"
    bounds = thresholds_for_b(float(b_ms) if b_ms and float(b_ms) > 0 else DEFAULT_B_MS)
    for key, bound in zip(CLASS_KEYS[:6], bounds):
        if elapsed_ms <= bound:
            return key
    return "serious"


def _decode_row(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if not row:
        return None
    out = dict(row)
    for key, default in (("counts", {}), ("details", [])):
        raw = out.get(key)
        if isinstance(raw, str):
            try:
                out[key] = json.loads(raw)
            except json.JSONDecodeError:
                out[key] = default
        if not isinstance(out[key], type(default)):
            out[key] = default
    for key in ("accurate", "prevent_sleep", "direct_io"):
        if key in out:
            out[key] = bool(out[key])
    return out


def report_text(row: dict[str, Any] | None) -> str:
    row = _decode_row(row)
    if not row:
        return "没有坏道检测记录。\n"
    counts = row.get("counts") or {}
    b_value = float(row.get("b_ms") or 0)
    bounds = thresholds_for_b(b_value) if b_value > 0 else ()
    lines = [
        "硬盘哨兵 · 坏道/坏块检测报告",
        f"设备: {row.get('device') or '--'}",
        f"型号: {row.get('model') or '--'}",
        f"范围单位: {row.get('unit') or '--'}  ({row.get('start_value')} - {row.get('end_value')})",
        f"柱面范围: {row.get('start_cylinder')} - {row.get('end_cylinder')}",
        f"状态: {row.get('status')} / {row.get('phase')}",
        f"B 基准: {b_value if b_value > 0 else '旧版占位阈值（未校准）'} ms",
        f"档位边界(ms): {', '.join(f'{x:.1f}' for x in bounds) if bounds else '旧版 5/10/20/50/200/1000'}",
        f"超时: {row.get('timeout_ms')} ms  准确扇区号: {bool(row.get('accurate'))}",
        f"慢磁道阈值: {row.get('slow_threshold_ms')} ms",
        f"损坏区域: {row.get('bad_count')}  慢磁道: {row.get('slow_count')}",
        "分类: 优秀=%s 良好=%s 正常=%s 一般=%s 欠佳=%s 严重=%s 损坏=%s" % (
            counts.get("excellent", 0), counts.get("good", 0), counts.get("normal", 0),
            counts.get("fair", 0), counts.get("poor", 0), counts.get("serious", 0),
            counts.get("damaged", 0),
        ),
        f"修复: 已修复={row.get('repaired_count', 0)} 失败={row.get('repair_failed_count', 0)}",
        f"说明: {row.get('message') or ''}",
        "异常柱面:",
    ]
    for item in row.get("details") or []:
        lines.append(
            "  柱面 %s  LBA %s  扇区 %s  耗时 %.3f ms  类别 %s%s  %s" % (
                item.get("cylinder"), item.get("lba_start"), item.get("sectors"),
                float(item.get("elapsed_ms") or 0), item.get("class"),
                "  坏扇区" + str(item.get("bad_sector_count")) if item.get("bad_sector_count") else "",
                item.get("repair") or item.get("error") or "",
            )
        )
    return "\n".join(lines) + "\n"


class BadSectorScanner:
    def __init__(self, store: Any, notifier: Any, version: str = "1.8.0"):
        self.store = store
        self.notifier = notifier
        self.version = version
        self._lock = threading.RLock()
        self._active: dict[str, Any] | None = None
        self._thread: threading.Thread | None = None
        self._abort = threading.Event()
        self._last_db = 0.0
        self._inhibitor: subprocess.Popen[bytes] | None = None
        try:
            self.store.badsector_mark_interrupted()
        except Exception as exc:  # noqa: BLE001
            LOG.warning("清理上次坏道检测失败: %s", exc)

    def is_active(self) -> bool:
        with self._lock:
            return bool(self._active and self._active.get("status") == "running")

    def _active_public(self) -> dict[str, Any] | None:
        with self._lock:
            if not self._active:
                return None
            out = dict(self._active)
            out["counts"] = dict(self._active.get("counts") or {})
            out["details"] = list(self._active.get("details") or [])
            return out

    def status(self, disk_id: str) -> dict[str, Any]:
        with self._lock:
            active = self._active_public() if (self._active and self._active.get("status") == "running") else None
        latest = _decode_row(self.store.badsector_latest(disk_id))
        active_for = active if active and active.get("disk_id") == disk_id else None
        other_active = active if active and active.get("disk_id") != disk_id else None
        return {
            "disk_id": disk_id,
            "active": active_for,
            "other_active": other_active,
            "latest": latest,
        }

    def _inhibitor_start(self, enabled: bool) -> None:
        if not enabled or os.name != "posix":
            return
        try:
            self._inhibitor = subprocess.Popen(
                [
                    "systemd-inhibit", "--what=idle:sleep", "--mode=block",
                    "--who=hdsentinel-fnos", "--why=坏道检测",
                    "sleep", "2147483647",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except Exception as exc:  # noqa: BLE001
            LOG.warning("启动 systemd-inhibit 失败: %s", exc)
            self._inhibitor = None

    def _inhibitor_stop(self) -> None:
        proc = self._inhibitor
        self._inhibitor = None
        if not proc or proc.poll() is not None:
            return
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except Exception:  # noqa: BLE001
            try:
                proc.terminate()
            except Exception:  # noqa: BLE001
                pass
        try:
            proc.wait(timeout=3)
        except Exception:  # noqa: BLE001
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except Exception:  # noqa: BLE001
                pass

    def start(
        self,
        disk: dict[str, Any],
        unit: str = "cylinder",
        start: int = 0,
        end: int = 0,
        timeout_ms: int = 3000,
        accurate: bool = False,
        prevent_sleep: bool = True,
        slow_threshold_ms: int = 0,
        b_ms: float = 0,
        test_only: bool = False,
    ) -> dict[str, Any]:
        path = str(disk.get("path") or "")
        disk_id = str(disk.get("id") or "")
        if not path or not disk_id:
            raise BadSectorError("缺少设备路径或硬盘 ID")
        try:
            timeout_ms = int(timeout_ms)
            slow_threshold_ms = int(slow_threshold_ms)
            b_value = float(b_ms) if b_ms else default_b_ms(disk)
        except (TypeError, ValueError):
            raise BadSectorError("超时/慢磁道/B 值必须是数字") from None
        if not 50 <= timeout_ms <= 60000:
            raise BadSectorError("超时时间必须在 50–60000 毫秒之间")
        if not 1 <= b_value <= 15000:
            raise BadSectorError("B 基准必须在 1–15000 毫秒之间")
        if slow_threshold_ms <= 0:
            slow_threshold_ms = int(round(4 * b_value))
        if not 0 <= slow_threshold_ms <= 60000:
            raise BadSectorError("慢磁道阈值必须在 0–60000 毫秒之间")
        if not test_only:
            try:
                st = os.stat(path)
            except OSError as exc:
                raise BadSectorError(f"无法访问设备：{exc}") from None
            if not stat.S_ISBLK(st.st_mode):
                raise BadSectorError("坏道检测只允许整块物理盘")
            if disk.get("type"):
                raise BadSectorConflict(f"控制器成员/虚拟盘不支持坏道检测（{disk.get('type')}）")
        size = int(disk.get("size") or 0)
        rng = normalize_range(unit, start, end, size)
        if rng["total_bytes"] <= 0:
            raise BadSectorError("选定范围没有可检测的字节")
        with self._lock:
            if self._active and self._active.get("status") == "running":
                raise BadSectorConflict(f"已有坏道任务正在运行：{self._active.get('device')} {self._active.get('phase')}")
            counts = {key: 0 for key in CLASS_KEYS}
            scan_id = self.store.badsector_create(
                disk_id=disk_id,
                device=path,
                model=str(disk.get("model") or ""),
                unit=rng["unit"],
                start_value=rng["start_value"],
                end_value=rng["end_value"],
                start_cylinder=rng["start_cylinder"],
                end_cylinder=rng["end_cylinder"],
                start_byte=rng["start_byte"],
                end_byte=rng["end_byte"],
                timeout_ms=timeout_ms,
                accurate=bool(accurate),
                prevent_sleep=bool(prevent_sleep),
                slow_threshold_ms=slow_threshold_ms,
                b_ms=b_value,
                total_cylinders=rng["total_cylinders"],
                total_bytes=rng["total_bytes"],
            )
            state: dict[str, Any] = {
                "test_id": scan_id,
                "disk_id": disk_id,
                "device": path,
                "model": str(disk.get("model") or ""),
                "unit": rng["unit"],
                "start_value": rng["start_value"],
                "end_value": rng["end_value"],
                "start_cylinder": rng["start_cylinder"],
                "end_cylinder": rng["end_cylinder"],
                "start_byte": rng["start_byte"],
                "end_byte": rng["end_byte"],
                "timeout_ms": timeout_ms,
                "accurate": bool(accurate),
                "prevent_sleep": bool(prevent_sleep),
                "slow_threshold_ms": slow_threshold_ms,
                "b_ms": b_value,
                "thresholds": thresholds_for_b(b_value),
                "phase": "detect",
                "status": "running",
                "start_ts": int(time.time()),
                "end_ts": None,
                "total_cylinders": rng["total_cylinders"],
                "cylinders_done": 0,
                "total_bytes": rng["total_bytes"],
                "bytes_done": 0,
                "speed_bps": 0.0,
                "counts": counts,
                "bad_count": 0,
                "slow_count": 0,
                "details": [],
                "details_truncated": False,
                "repair_target_count": 0,
                "repair_total_cylinders": 0,
                "repair_cylinders_done": 0,
                "repair_total_bytes": 0,
                "repair_bytes_done": 0,
                "repaired_count": 0,
                "repair_failed_count": 0,
                "message": "",
                "direct_io": False,
            }
            self._active = state
            self._abort.clear()
            self._last_db = 0.0
            thread = threading.Thread(
                target=self._run_detect,
                args=(state, disk, size, test_only),
                name="hdsentinel-badsector",
                daemon=True,
            )
            self._thread = thread
            thread.start()
        return self._active_public() or {}

    def stop(self) -> dict[str, Any]:
        with self._lock:
            if not self._active or self._active.get("status") != "running":
                raise BadSectorConflict("当前没有正在运行的坏道任务")
            self._abort.set()
            self._active["message"] = "正在中止（等待当前柱面完成）…"
            return self._active_public() or {}

    def clear(self, disk_id: str) -> int:
        with self._lock:
            if self._active and self._active.get("status") == "running":
                raise BadSectorConflict("任务运行中，无法清空结果")
            return int(self.store.badsector_clear(disk_id))

    def repair(
        self,
        disk: dict[str, Any],
        include_slow: bool = False,
        test_only: bool = False,
    ) -> dict[str, Any]:
        path = str(disk.get("path") or "")
        disk_id = str(disk.get("id") or "")
        if not path or not disk_id:
            raise BadSectorError("缺少设备路径或硬盘 ID")
        if not test_only:
            try:
                st = os.stat(path)
            except OSError as exc:
                raise BadSectorError(f"无法访问设备：{exc}") from None
            if not stat.S_ISBLK(st.st_mode):
                raise BadSectorError("坏道修复只允许整块物理盘")
            if disk.get("type"):
                raise BadSectorConflict(f"控制器成员/虚拟盘不支持坏道修复（{disk.get('type')}）")
            if surface_mod.host_managed_zoned(path):
                raise BadSectorConflict("host-managed SMR（分区带）盘禁止坏道修复；只读检测可用")
            usage = surface_mod.disk_usage(disk)
            if usage.get("blocked"):
                raise BadSectorConflict("磁盘正在使用，禁止坏道修复：" + "；".join(usage.get("reasons") or []))
        with self._lock:
            if self._active and self._active.get("status") == "running":
                raise BadSectorConflict(f"已有坏道任务正在运行：{self._active.get('device')} {self._active.get('phase')}")
            row = _decode_row(self.store.badsector_latest(disk_id))
            if not row:
                raise BadSectorError("没有检测结果，请先执行坏道检测")
            if str(row.get("status") or "") == "running":
                raise BadSectorConflict("坏道检测仍在运行")
            details = list(row.get("details") or [])
            slow_limit = int(row.get("slow_threshold_ms") or 0)
            targets: list[int] = []
            for i, item in enumerate(details):
                if item.get("repair") == "repaired":
                    continue
                if item.get("bad"):
                    targets.append(i)
                elif include_slow and slow_limit > 0 and float(item.get("elapsed_ms") or 0) >= slow_limit:
                    targets.append(i)
            if not targets:
                raise BadSectorError("当前检测结果没有可修复的坏道/慢磁道")
            size = int(disk.get("size") or 0)
            state = dict(row)
            state["test_id"] = int(row["id"])
            state["counts"] = dict(row.get("counts") or {})
            state["details"] = details
            state["phase"] = "repair"
            state["status"] = "running"
            state["end_ts"] = None
            state["repair_target_count"] = len(targets)
            state["repair_total_cylinders"] = len(targets)
            state["repair_cylinders_done"] = 0
            state["repair_total_bytes"] = sum(
                min(CYLINDER_BYTES, max(0, size - int(details[i].get("cylinder") or 0) * CYLINDER_BYTES))
                for i in targets
            )
            state["repair_bytes_done"] = 0
            state["repaired_count"] = 0
            state["repair_failed_count"] = 0
            state["start_ts"] = int(time.time())
            state["message"] = ""
            self.store.badsector_update(
                int(row["id"]),
                phase="repair",
                status="running",
                end_ts=None,
                repair_target_count=len(targets),
                repair_total_cylinders=len(targets),
                repair_cylinders_done=0,
                repair_total_bytes=state["repair_total_bytes"],
                repair_bytes_done=0,
                repaired_count=0,
                repair_failed_count=0,
                details=json.dumps(details, ensure_ascii=False),
                message="",
            )
            self._active = state
            self._abort.clear()
            self._last_db = 0.0
            thread = threading.Thread(
                target=self._run_repair,
                args=(state, disk, size, targets, test_only),
                name="hdsentinel-badsector-repair",
                daemon=True,
            )
            self._thread = thread
            thread.start()
        return self._active_public() or {}

    def _publish(self, state: dict[str, Any], force: bool = False) -> None:
        now = time.time()
        with self._lock:
            start = float(state.get("start_ts") or now)
            elapsed = max(0.001, now - start)
            progress_bytes = state.get("repair_bytes_done") if state.get("phase") == "repair" else state.get("bytes_done")
            state["speed_bps"] = float(progress_bytes or 0) / elapsed
            state["updated_at"] = now
        if force or now - self._last_db >= 2.0:
            try:
                self.store.badsector_update(
                    int(state["test_id"]),
                    end_ts=state.get("end_ts"),
                    status=str(state.get("status") or "running"),
                    phase=str(state.get("phase") or "detect"),
                    cylinders_done=int(state.get("cylinders_done") or 0),
                    bytes_done=int(state.get("bytes_done") or 0),
                    speed_bps=float(state.get("speed_bps") or 0),
                    counts=json.dumps(state.get("counts") or {}, ensure_ascii=False),
                    bad_count=int(state.get("bad_count") or 0),
                    slow_count=int(state.get("slow_count") or 0),
                    details=json.dumps(state.get("details") or [], ensure_ascii=False),
                    repair_target_count=int(state.get("repair_target_count") or 0),
                    repair_cylinders_done=int(state.get("repair_cylinders_done") or 0),
                    repair_bytes_done=int(state.get("repair_bytes_done") or 0),
                    repaired_count=int(state.get("repaired_count") or 0),
                    repair_failed_count=int(state.get("repair_failed_count") or 0),
                    message=str(state.get("message") or ""),
                    direct_io=False,
                )
                self._last_db = now
            except Exception as exc:  # noqa: BLE001
                LOG.warning("写入坏道任务进度失败: %s", exc)

    def _finish_event(self, state: dict[str, Any]) -> None:
        model = str(state.get("model") or "硬盘")
        status = str(state.get("status") or "failed")
        phase = str(state.get("phase") or "detect")
        if phase == "repair":
            title = f"坏道修复{('完成' if status == 'completed' else '中止' if status == 'aborted' else '失败')}：{model}"
            level = "warn" if int(state.get("repair_failed_count") or 0) else "info"
        else:
            title = f"坏道检测{('完成' if status == 'completed' else '中止' if status == 'aborted' else '失败')}：{model}"
            level = "crit" if status == "failed" else "info"
        summary = str(state.get("message") or "")
        try:
            self.store.add_event(
                time.time(), level, "badsector", title, summary,
                state.get("disk_id"), notify=bool(status == "failed" and self._provider_configured()),
            )
            if status == "failed" and self._provider_configured():
                self.notifier.wake()
        except Exception as exc:  # noqa: BLE001
            LOG.warning("写入坏道事件失败: %s", exc)

    def _provider_configured(self) -> bool:
        try:
            settings = self.notifier.get_settings()
            return bool(str(settings.get("pushplus_token") or "").strip()
                        or str(settings.get("webhook_url") or "").strip())
        except Exception:  # noqa: BLE001
            return False

    def _run_detect(self, state: dict[str, Any], disk: dict[str, Any], size: int, test_only: bool) -> None:
        path = str(state["device"])
        counts = state["counts"]
        details = state["details"]
        start_cylinder = int(state["start_cylinder"])
        end_cylinder = int(state["end_cylinder"])
        timeout_ms = int(state["timeout_ms"])
        accurate = bool(state["accurate"])
        slow_threshold_ms = int(state["slow_threshold_ms"])
        b_value = float(state.get("b_ms") or default_b_ms(disk))
        bytes_done = 0
        cylinders_done = 0
        bad_count = 0
        slow_count = 0
        status = "completed"
        message = ""
        last_pub = time.time()
        self._inhibitor_start(bool(state.get("prevent_sleep")) and not test_only)
        fd = -1
        buffer = bytearray(CYLINDER_BYTES)
        mv = memoryview(buffer)
        sector_buffer = bytearray(SECTOR_SIZE)
        sector_mv = memoryview(sector_buffer)
        try:
            fd = os.open(path, os.O_RDONLY)
            try:
                os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_RANDOM)
                span = max(0, int(state["end_byte"]) - int(state["start_byte"]))
                if span:
                    os.posix_fadvise(fd, int(state["start_byte"]), span, os.POSIX_FADV_DONTNEED)
            except (AttributeError, OSError):
                pass
            for cyl in range(start_cylinder, end_cylinder + 1):
                if self._abort.is_set():
                    status = "aborted"
                    message = "用户中止检测"
                    break
                with self._lock:
                    state["current_cylinder"] = int(cyl)
                offset = cyl * CYLINDER_BYTES
                length = min(CYLINDER_BYTES, max(0, size - offset))
                if length <= 0:
                    break
                t0 = time.perf_counter()
                error: Exception | None = None
                try:
                    n = os.preadv(fd, [mv[:length]], offset)
                    if n != length:
                        raise OSError(f"短读 {n}/{length}")
                except OSError as exc:
                    error = exc
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                try:
                    os.posix_fadvise(fd, offset, length, os.POSIX_FADV_DONTNEED)
                except (AttributeError, OSError):
                    pass
                key = classify_ms(elapsed_ms, error, timeout_ms, b_value)
                counts[key] = int(counts.get(key, 0)) + 1
                bad = key == "damaged"
                slow = (not bad) and slow_threshold_ms > 0 and elapsed_ms >= slow_threshold_ms
                if bad:
                    bad_count += 1
                    anomaly = {
                        "cylinder": int(cyl),
                        "lba_start": int(cyl * SECTORS_PER_CYLINDER),
                        "sectors": int(SECTORS_PER_CYLINDER),
                        "bytes": int(length),
                        "elapsed_ms": round(elapsed_ms, 3),
                        "class": key,
                        "bad": True,
                        "error": str(error or ("超过超时时间" if elapsed_ms > timeout_ms else "读取失败"))[:200],
                        "repair": "",
                    }
                    if accurate:
                        bad_sectors = self._refine_bad_sectors(fd, offset, length, sector_mv)
                        anomaly["bad_sectors"] = bad_sectors[:MAX_BAD_SECTORS]
                        anomaly["bad_sector_count"] = len(bad_sectors)
                    if len(details) < MAX_DETAILS:
                        details.append(anomaly)
                    else:
                        state["details_truncated"] = True
                elif slow:
                    slow_count += 1
                    if len(details) < MAX_DETAILS:
                        details.append({
                            "cylinder": int(cyl),
                            "lba_start": int(cyl * SECTORS_PER_CYLINDER),
                            "sectors": int(SECTORS_PER_CYLINDER),
                            "bytes": int(length),
                            "elapsed_ms": round(elapsed_ms, 3),
                            "class": key,
                            "bad": False,
                            "error": "",
                            "repair": "",
                        })
                    else:
                        state["details_truncated"] = True
                bytes_done += length
                cylinders_done += 1
                with self._lock:
                    state["cylinders_done"] = cylinders_done
                    state["bytes_done"] = bytes_done
                    state["bad_count"] = bad_count
                    state["slow_count"] = slow_count
                    state["details"] = details
                now = time.time()
                if now - last_pub >= 0.75:
                    self._publish(state)
                    last_pub = now
            if status == "completed":
                if bad_count:
                    message = f"共检测到 {bad_count} 个损坏柱面（读错误/超时）"
                elif slow_count:
                    message = f"没有坏道；记录到 {slow_count} 个慢磁道"
                else:
                    message = "没有检测到坏磁道"
        except Exception as exc:  # noqa: BLE001
            status = "failed"
            message = f"检测失败：{exc}"
            LOG.warning("坏道检测失败 %s: %s", path, exc)
        finally:
            try:
                mv.release()
            except Exception:  # noqa: BLE001
                pass
            try:
                sector_mv.release()
            except Exception:  # noqa: BLE001
                pass
            if fd >= 0:
                try:
                    os.close(fd)
                except OSError:
                    pass
            self._inhibitor_stop()
            state.update({
                "end_ts": int(time.time()),
                "status": status,
                "cylinders_done": cylinders_done,
                "bytes_done": bytes_done,
                "bad_count": bad_count,
                "slow_count": slow_count,
                "counts": counts,
                "details": details,
                "details_truncated": bool(state.get("details_truncated")),
                "message": message,
            })
            self._publish(state, force=True)
            self._finish_event(state)
            with self._lock:
                if self._active is state:
                    self._active = None
                self._thread = None

    def _refine_bad_sectors(self, fd: int, offset: int, length: int, sector_mv: memoryview) -> list[int]:
        bad: list[int] = []
        start_lba = offset // SECTOR_SIZE
        count = length // SECTOR_SIZE
        try:
            os.posix_fadvise(fd, offset, length, os.POSIX_FADV_DONTNEED)
        except (AttributeError, OSError):
            pass
        for i in range(count):
            if self._abort.is_set():
                break
            try:
                n = os.preadv(fd, [sector_mv], (start_lba + i) * SECTOR_SIZE)
                if n != SECTOR_SIZE:
                    bad.append(start_lba + i)
            except OSError:
                bad.append(start_lba + i)
        return bad

    def _run_repair(
        self,
        state: dict[str, Any],
        disk: dict[str, Any],
        size: int,
        targets: list[int],
        test_only: bool,
    ) -> None:
        path = str(state["device"])
        details = state["details"]
        phase = "repair"
        status = "completed"
        message = ""
        repaired = 0
        failed = 0
        done_cyl = 0
        done_bytes = 0
        total_child = int(state.get("repair_total_cylinders") or len(targets))
        fd = -1
        zero = bytearray(CYLINDER_BYTES)
        zero_mv = memoryview(zero)
        read_buf = bytearray(CYLINDER_BYTES)
        read_mv = memoryview(read_buf)
        last_pub = time.time()
        self._inhibitor_start(bool(state.get("prevent_sleep")) and not test_only)
        try:
            fd = os.open(path, os.O_RDWR)
            try:
                os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_RANDOM)
            except (AttributeError, OSError):
                pass
            for idx in targets:
                if self._abort.is_set():
                    status = "aborted"
                    message = "用户中止修复"
                    break
                item = details[int(idx)]
                cyl = int(item.get("cylinder") or 0)
                with self._lock:
                    state["current_cylinder"] = cyl
                offset = cyl * CYLINDER_BYTES
                length = min(CYLINDER_BYTES, max(0, size - offset))
                if length <= 0:
                    continue
                ok = False
                try:
                    n = os.pwritev(fd, [zero_mv[:length]], offset)
                    if n != length:
                        raise OSError(f"短写 {n}/{length}")
                    try:
                        os.fdatasync(fd)
                    except OSError:
                        os.fsync(fd)
                    try:
                        # Do not verify against the just-written page cache:
                        # drop it and force the read-back to reach the disk.
                        os.posix_fadvise(fd, offset, length, os.POSIX_FADV_DONTNEED)
                    except (AttributeError, OSError):
                        pass
                    n = os.preadv(fd, [read_mv[:length]], offset)
                    if n != length:
                        raise OSError(f"回读短读 {n}/{length}")
                    if read_mv[:length] != zero_mv[:length]:
                        raise OSError("回读校验不是全 0")
                    ok = True
                except OSError as exc:
                    item["error"] = str(exc)[:200]
                item["repair"] = "repaired" if ok else "failed"
                if ok:
                    repaired += 1
                else:
                    failed += 1
                done_cyl += 1
                done_bytes += length
                with self._lock:
                    state["details"] = details
                    state["repaired_count"] = repaired
                    state["repair_failed_count"] = failed
                    state["repair_cylinders_done"] = done_cyl
                    state["repair_bytes_done"] = done_bytes
                now = time.time()
                if now - last_pub >= 0.75:
                    self._publish(state)
                    last_pub = now
            if status == "completed":
                message = f"成功修复 {repaired} 个坏道区域；仍有 {failed} 个"
        except Exception as exc:  # noqa: BLE001
            status = "failed"
            message = f"修复失败：{exc}"
            LOG.warning("坏道修复失败 %s: %s", path, exc)
        finally:
            try:
                zero_mv.release()
            except Exception:  # noqa: BLE001
                pass
            try:
                read_mv.release()
            except Exception:  # noqa: BLE001
                pass
            if fd >= 0:
                try:
                    os.close(fd)
                except OSError:
                    pass
            self._inhibitor_stop()
            state.update({
                "end_ts": int(time.time()),
                "status": status,
                "phase": phase,
                "details": details,
                "repaired_count": repaired,
                "repair_failed_count": failed,
                "repair_cylinders_done": done_cyl,
                "repair_bytes_done": done_bytes,
                "message": message,
            })
            self._publish(state, force=True)
            self._finish_event(state)
            with self._lock:
                if self._active is state:
                    self._active = None
                self._thread = None
