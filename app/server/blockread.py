"""Read-only 128 KiB LBA block read test (six latency bins + I/O errors)."""
from __future__ import annotations

import json
import logging
import os
import stat
import threading
import time
from typing import Any

LOG = logging.getLogger("hdsentinel.blockread")

SECTOR_SIZE = 512
DEFAULT_BLOCK_SIZE = 131072  # 128 KiB
BIN_KEYS = ("lt3", "lt10", "lt50", "lt150", "lt500", "ge500")
BIN_LABELS = {
    "lt3": "<3ms",
    "lt10": "<10ms",
    "lt50": "<50ms",
    "lt150": "<150ms",
    "lt500": "<500ms",
    "ge500": ">=500ms",
}
ERROR_KEYS = ("err", "time", "unc", "idnf", "abrt", "amnf")
ERROR_LABELS = {
    "err": "ERR",
    "time": "TIME",
    "unc": "UNC",
    "idnf": "IDNF",
    "abrt": "ABRT",
    "amnf": "AMNF",
}
MAX_DETAILS = 5000


class BlockReadError(RuntimeError):
    pass


class BlockReadConflict(BlockReadError):
    pass


def geometry(size: int) -> dict[str, Any]:
    size = max(0, int(size))
    total_sectors = size // SECTOR_SIZE
    return {
        "total_bytes": size,
        "total_sectors": total_sectors,
        "total_blocks": (size + DEFAULT_BLOCK_SIZE - 1) // DEFAULT_BLOCK_SIZE if size else 0,
        "block_size": DEFAULT_BLOCK_SIZE,
        "sector_size": SECTOR_SIZE,
    }


def normalize_range(start_lba: int, end_lba: int, size: int, block_size: int = DEFAULT_BLOCK_SIZE) -> dict[str, Any]:
    try:
        start_lba = int(start_lba)
        end_lba = int(end_lba)
        block_size = int(block_size)
    except (TypeError, ValueError):
        raise BlockReadError("LBA 和块大小必须是整数") from None
    if block_size <= 0 or block_size % SECTOR_SIZE != 0:
        raise BlockReadError("块大小必须是 512 字节的整数倍")
    total_sectors = max(0, int(size) // SECTOR_SIZE)
    if total_sectors <= 0:
        raise BlockReadError("磁盘容量为空")
    if start_lba < 0 or end_lba < 0 or start_lba > end_lba:
        raise BlockReadError("LBA 范围无效")
    if end_lba >= total_sectors:
        raise BlockReadError(f"LBA 超出磁盘上限（0–{total_sectors - 1}）")
    start_byte = start_lba * SECTOR_SIZE
    end_byte = min(int(size), (end_lba + 1) * SECTOR_SIZE)
    total_bytes = max(0, end_byte - start_byte)
    return {
        "start_lba": start_lba,
        "end_lba": end_lba,
        "block_size": block_size,
        "sector_size": SECTOR_SIZE,
        "start_byte": start_byte,
        "end_byte": end_byte,
        "total_sectors": total_sectors,
        "total_bytes": total_bytes,
        "total_blocks": (total_bytes + block_size - 1) // block_size if total_bytes else 0,
    }


def _bin_key(elapsed_ms: float) -> str:
    if elapsed_ms < 3:
        return "lt3"
    if elapsed_ms < 10:
        return "lt10"
    if elapsed_ms < 50:
        return "lt50"
    if elapsed_ms < 150:
        return "lt150"
    if elapsed_ms < 500:
        return "lt500"
    return "ge500"


def _decode_row(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if not row:
        return None
    out = dict(row)
    for key, default in (("bins", {}), ("errors", {}), ("details", [])):
        raw = out.get(key)
        if isinstance(raw, str):
            try:
                out[key] = json.loads(raw)
            except json.JSONDecodeError:
                out[key] = default
        if not isinstance(out[key], type(default)):
            out[key] = default
    return out


def report_text(row: dict[str, Any] | None) -> str:
    row = _decode_row(row)
    if not row:
        return "没有 LBA 块级读测记录。\n"
    bins = row.get("bins") or {}
    errors = row.get("errors") or {}
    lines = [
        "硬盘哨兵 · LBA 块级读测报告",
        f"设备: {row.get('device') or '--'}",
        f"型号: {row.get('model') or '--'}",
        f"LBA 范围: {row.get('start_lba')} - {row.get('end_lba')} / {row.get('total_sectors')}",
        f"状态: {row.get('status')}",
        f"块大小: {row.get('block_size')} bytes  超时: {row.get('timeout_ms')} ms",
        "延迟: " + " ".join(f"{BIN_LABELS[k]}={bins.get(k, 0)}" for k in BIN_KEYS),
        "错误: " + " ".join(f"{ERROR_LABELS[k]}={errors.get(k, 0)}" for k in ERROR_KEYS),
        f"说明: {row.get('message') or ''}",
        "异常块:",
    ]
    for item in row.get("details") or []:
        lines.append(
            "  LBA %s  %s B  %.3f ms  %s" % (
                item.get("lba"), item.get("length"), float(item.get("elapsed_ms") or 0),
                item.get("type") or item.get("bin") or "",
            )
        )
    return "\n".join(lines) + "\n"


class BlockReadScanner:
    def __init__(self, store: Any, notifier: Any, version: str = "1.8.0"):
        self.store = store
        self.notifier = notifier
        self.version = version
        self._lock = threading.RLock()
        self._active: dict[str, Any] | None = None
        self._thread: threading.Thread | None = None
        self._abort = threading.Event()
        self._last_db = 0.0
        try:
            self.store.blockread_mark_interrupted()
        except Exception as exc:  # noqa: BLE001
            LOG.warning("清理上次块级读测失败: %s", exc)

    def _active_public(self) -> dict[str, Any] | None:
        with self._lock:
            if not self._active:
                return None
            out = dict(self._active)
            out["bins"] = dict(self._active.get("bins") or {})
            out["errors"] = dict(self._active.get("errors") or {})
            out["details"] = list(self._active.get("details") or [])
            return out

    def status(self, disk_id: str) -> dict[str, Any]:
        with self._lock:
            active = self._active_public() if (self._active and self._active.get("status") == "running") else None
        latest = _decode_row(self.store.blockread_latest(disk_id))
        return {
            "disk_id": disk_id,
            "active": active if active and active.get("disk_id") == disk_id else None,
            "other_active": active if active and active.get("disk_id") != disk_id else None,
            "latest": latest,
        }

    def start(
        self,
        disk: dict[str, Any],
        start_lba: int = 0,
        end_lba: int | None = None,
        timeout_ms: int = 3000,
        block_size: int = DEFAULT_BLOCK_SIZE,
        test_only: bool = False,
    ) -> dict[str, Any]:
        path = str(disk.get("path") or "")
        disk_id = str(disk.get("id") or "")
        if not path or not disk_id:
            raise BlockReadError("缺少设备路径或硬盘 ID")
        try:
            timeout_ms = int(timeout_ms)
            block_size = int(block_size)
        except (TypeError, ValueError):
            raise BlockReadError("超时/块大小必须是整数") from None
        if not 50 <= timeout_ms <= 60000:
            raise BlockReadError("超时时间必须在 50–60000 毫秒之间")
        if block_size < 4096 or block_size > 8 * 1024 * 1024 or block_size % 4096 != 0:
            raise BlockReadError("块大小必须在 4 KiB–8 MiB 之间且按 4 KiB 对齐")
        if not test_only:
            try:
                st = os.stat(path)
            except OSError as exc:
                raise BlockReadError(f"无法访问设备：{exc}") from None
            if not stat.S_ISBLK(st.st_mode):
                raise BlockReadError("LBA 块级读测只允许整块物理盘")
            if disk.get("type"):
                raise BlockReadConflict(f"控制器成员/虚拟盘不支持块级读测（{disk.get('type')}）")
        size = int(disk.get("size") or 0)
        if end_lba is None:
            end_lba = max(0, size // SECTOR_SIZE - 1)
        rng = normalize_range(start_lba, end_lba, size, block_size)
        if rng["total_bytes"] <= 0:
            raise BlockReadError("选定范围没有可读取的字节")
        with self._lock:
            if self._active and self._active.get("status") == "running":
                raise BlockReadConflict(f"已有块级读测正在运行：{self._active.get('device')}")
            bins = {key: 0 for key in BIN_KEYS}
            errors = {key: 0 for key in ERROR_KEYS}
            scan_id = self.store.blockread_create(
                disk_id=disk_id,
                device=path,
                model=str(disk.get("model") or ""),
                start_lba=rng["start_lba"],
                end_lba=rng["end_lba"],
                block_size=rng["block_size"],
                timeout_ms=timeout_ms,
                total_sectors=rng["total_sectors"],
                total_blocks=rng["total_blocks"],
                total_bytes=rng["total_bytes"],
            )
            state: dict[str, Any] = {
                "test_id": scan_id,
                "disk_id": disk_id,
                "device": path,
                "model": str(disk.get("model") or ""),
                "start_lba": rng["start_lba"],
                "end_lba": rng["end_lba"],
                "block_size": rng["block_size"],
                "timeout_ms": timeout_ms,
                "start_byte": rng["start_byte"],
                "end_byte": rng["end_byte"],
                "total_sectors": rng["total_sectors"],
                "total_blocks": rng["total_blocks"],
                "total_bytes": rng["total_bytes"],
                "blocks_done": 0,
                "bytes_done": 0,
                "current_lba": rng["start_lba"],
                "speed_bps": 0.0,
                "eta_seconds": 0.0,
                "bins": bins,
                "errors": errors,
                "details": [],
                "details_truncated": False,
                "status": "running",
                "message": "",
                "start_ts": int(time.time()),
                "end_ts": None,
            }
            self._active = state
            self._abort.clear()
            self._last_db = 0.0
            thread = threading.Thread(
                target=self._run, args=(state, disk, size, test_only),
                name="hdsentinel-blockread", daemon=True,
            )
            self._thread = thread
            thread.start()
        return self._active_public() or {}

    def stop(self) -> dict[str, Any]:
        with self._lock:
            if not self._active or self._active.get("status") != "running":
                raise BlockReadConflict("当前没有正在运行的块级读测")
            self._abort.set()
            self._active["message"] = "正在中止（等待当前块完成）…"
            return self._active_public() or {}

    def clear(self, disk_id: str) -> int:
        with self._lock:
            if self._active and self._active.get("status") == "running":
                raise BlockReadConflict("块级读测运行中，无法清空结果")
            return int(self.store.blockread_clear(disk_id))

    def _publish(self, state: dict[str, Any], force: bool = False) -> None:
        now = time.time()
        with self._lock:
            start = float(state.get("start_ts") or now)
            elapsed = max(0.001, now - start)
            state["speed_bps"] = float(state.get("bytes_done") or 0) / elapsed
            state["eta_seconds"] = (
                (float(state.get("total_bytes") or 0) - float(state.get("bytes_done") or 0))
                / state["speed_bps"] if state["speed_bps"] > 0 else 0.0
            )
            state["updated_at"] = now
        if force or now - self._last_db >= 2.0:
            try:
                self.store.blockread_update(
                    int(state["test_id"]),
                    status=str(state.get("status") or "running"),
                    end_ts=state.get("end_ts"),
                    blocks_done=int(state.get("blocks_done") or 0),
                    bytes_done=int(state.get("bytes_done") or 0),
                    current_lba=int(state.get("current_lba") or 0),
                    speed_bps=float(state.get("speed_bps") or 0),
                    eta_seconds=float(state.get("eta_seconds") or 0),
                    bins=json.dumps(state.get("bins") or {}, ensure_ascii=False),
                    errors=json.dumps(state.get("errors") or {}, ensure_ascii=False),
                    details=json.dumps(state.get("details") or [], ensure_ascii=False),
                    message=str(state.get("message") or ""),
                )
                self._last_db = now
            except Exception as exc:  # noqa: BLE001
                LOG.warning("写入块级读测进度失败: %s", exc)

    def _finish_event(self, state: dict[str, Any]) -> None:
        status = str(state.get("status") or "failed")
        title = f"LBA 块级读测{('完成' if status == 'completed' else '中止' if status == 'aborted' else '失败')}：{state.get('model') or '硬盘'}"
        level = "crit" if status == "failed" else "info"
        try:
            self.store.add_event(
                time.time(), level, "blockread", title, str(state.get("message") or ""),
                state.get("disk_id"),
                notify=bool(status == "failed" and self._provider_configured()),
            )
            if status == "failed" and self._provider_configured():
                self.notifier.wake()
        except Exception as exc:  # noqa: BLE001
            LOG.warning("写入块级读测事件失败: %s", exc)

    def _provider_configured(self) -> bool:
        try:
            settings = self.notifier.get_settings()
            return bool(str(settings.get("pushplus_token") or "").strip()
                        or str(settings.get("webhook_url") or "").strip())
        except Exception:  # noqa: BLE001
            return False

    def _run(self, state: dict[str, Any], disk: dict[str, Any], size: int, test_only: bool) -> None:
        path = str(state["device"])
        start_byte = int(state["start_byte"])
        end_byte = int(state["end_byte"])
        block_size = int(state["block_size"])
        timeout_ms = int(state["timeout_ms"])
        bins = state["bins"]
        errors = state["errors"]
        details = state["details"]
        block_step = block_size // SECTOR_SIZE
        start_lba = int(state["start_lba"])
        end_lba = int(state["end_lba"])
        bytes_done = 0
        blocks_done = 0
        current_lba = start_lba
        status = "completed"
        message = ""
        last_pub = time.time()
        fd = -1
        buffer = bytearray(block_size)
        mv = memoryview(buffer)
        try:
            fd = os.open(path, os.O_RDONLY)
            try:
                os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_RANDOM)
                span = max(0, end_byte - start_byte)
                if span:
                    os.posix_fadvise(fd, start_byte, span, os.POSIX_FADV_DONTNEED)
            except (AttributeError, OSError):
                pass
            lba = start_lba
            while lba <= end_lba:
                if self._abort.is_set():
                    status = "aborted"
                    message = "用户中止块级读测"
                    break
                offset = lba * SECTOR_SIZE
                length = min(block_size, max(0, end_byte - offset), max(0, size - offset))
                if length <= 0:
                    break
                current_lba = lba
                with self._lock:
                    state["current_lba"] = lba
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
                bin_key = _bin_key(elapsed_ms)
                bins[bin_key] = int(bins.get(bin_key, 0)) + 1
                item_type = ""
                if error is not None:
                    errors["err"] = int(errors.get("err", 0)) + 1
                    item_type = "ERR"
                elif elapsed_ms > timeout_ms:
                    errors["time"] = int(errors.get("time", 0)) + 1
                    item_type = "TIME"
                elif bin_key == "ge500":
                    item_type = "ge500"
                if item_type and len(details) < MAX_DETAILS:
                    details.append({
                        "lba": int(lba),
                        "length": int(length),
                        "elapsed_ms": round(elapsed_ms, 3),
                        "type": item_type,
                        "bin": bin_key,
                        "error": str(error)[:200] if error else "",
                    })
                elif item_type:
                    state["details_truncated"] = True
                bytes_done += length
                blocks_done += 1
                lba += max(1, length // SECTOR_SIZE if length < block_size else block_step)
                with self._lock:
                    state["blocks_done"] = blocks_done
                    state["bytes_done"] = bytes_done
                now = time.time()
                if now - last_pub >= 0.75:
                    self._publish(state)
                    last_pub = now
            if status == "completed":
                if errors["err"] or errors["time"]:
                    message = f"块级读测完成；ERR {errors['err']}，TIME {errors['time']}"
                else:
                    message = "块级读测完成；没有读错误/超时"
        except Exception as exc:  # noqa: BLE001
            status = "failed"
            message = f"块级读测失败：{exc}"
            LOG.warning("块级读测失败 %s: %s", path, exc)
        finally:
            try:
                mv.release()
            except Exception:  # noqa: BLE001
                pass
            if fd >= 0:
                try:
                    os.close(fd)
                except OSError:
                    pass
            state.update({
                "end_ts": int(time.time()),
                "status": status,
                "blocks_done": blocks_done,
                "bytes_done": bytes_done,
                "current_lba": current_lba,
                "bins": bins,
                "errors": errors,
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
