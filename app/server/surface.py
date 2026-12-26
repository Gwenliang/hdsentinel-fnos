"""Raw-disk surface test engine for fnOS / Linux.

The test is intentionally close to the Windows Hard Disk Sentinel surface
test: the data area is divided into 10000 blocks, each block is covered by
read or write+read I/O, and a per-block surface map is produced.

Modes
-----
read     read every selected byte (non-destructive)
refresh  read original data, write it back, read it back and compare
write    write a test pattern, read it back and compare (destructive)

The engine only ever opens a whole block device.  ``test_only=True`` is a
development/testing escape hatch for regular files and is never used by the
HTTP API.
"""
from __future__ import annotations

import errno
import json
import logging
import mmap
import os
import random
import stat
import struct
import subprocess
import threading
import time
from typing import Any, Callable

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows development/test hosts
    fcntl = None  # type: ignore[assignment]

LOG = logging.getLogger("hdsentinel.surface")

ALIGN = 4096
TOTAL_BLOCKS = 10000
MAX_CHUNK = 16 * 1024 * 1024
MAX_RETRIES = 2

MODES = ("read", "refresh", "write", "repair", "quick")
PATTERNS = ("zero", "one", "block", "random")
ORDERS = ("sequential", "backward", "random", "butterfly")

STACKED_TYPES = {
    "lvm", "raid0", "raid1", "raid4", "raid5", "raid6", "raid10",
    "crypt", "dm", "mpath",
}
STACKED_FSTYPES = {
    "linux_raid_member", "LVM2_member", "crypto_LUKS", "zfs_member",
    "swap",
}
MODE_LABELS = {
    "read": "只读表面测试",
    "refresh": "读 + 写回 + 读（保留数据）",
    "write": "写 + 读（破坏性）",
    "repair": "磁盘修复（读取 + 扇区修复）",
    "quick": "快速修复（仅上次坏块）",
}
STATUS_LABELS = {
    "running": "正在测试",
    "completed": "已完成",
    "aborted": "已中止",
    "failed": "失败",
}


class SurfaceError(RuntimeError):
    pass


class SurfaceConflict(SurfaceError):
    pass


class SurfacePermission(SurfaceError):
    pass


class VerifyError(SurfaceError):
    pass


# ---------------------------------------------------------------------------
# pure geometry / ordering helpers
# ---------------------------------------------------------------------------

def block_boundaries(
    total_bytes: int,
    total_blocks: int = TOTAL_BLOCKS,
    align: int = ALIGN,
) -> list[int]:
    """Return contiguous block boundaries aligned down to ``align``.

    The final entry is the last aligned byte; a trailing partial sector is
    deliberately ignored, as it cannot be addressed safely by direct I/O.
    """
    if total_bytes <= 0:
        return [0] * (total_blocks + 1)
    usable = (int(total_bytes) // align) * align
    out = [((usable * i) // total_blocks // align) * align for i in range(total_blocks)]
    out.append(usable)
    return out


def ordered_blocks(
    start_block: int,
    end_block: int,
    order: str,
    rng: random.Random | None = None,
) -> list[int]:
    start_block = int(start_block)
    end_block = int(end_block)
    if not (0 <= start_block <= end_block < TOTAL_BLOCKS):
        raise ValueError("块范围必须是 0–9999，且起始块不能大于结束块")
    blocks = list(range(start_block, end_block + 1))
    if order == "sequential":
        return blocks
    if order == "backward":
        return list(reversed(blocks))
    if order == "random":
        (rng or random.Random()).shuffle(blocks)
        return blocks
    if order == "butterfly":
        out: list[int] = []
        lo, hi = start_block, end_block
        while lo <= hi:
            out.append(lo)
            if hi != lo:
                out.append(hi)
            lo += 1
            hi -= 1
        return out
    raise ValueError("未知的扇区顺序")


def format_duration(seconds: float) -> str:
    seconds = max(0, float(seconds))
    if seconds < 90:
        return f"{seconds:.0f} 秒"
    if seconds < 3600:
        return f"{seconds / 60:.1f} 分钟"
    if seconds < 86400:
        return f"{seconds / 3600:.1f} 小时"
    return f"{seconds / 86400:.1f} 天"


# ---------------------------------------------------------------------------
# safety: usage map from lsblk / sysfs / mountpoints
# ---------------------------------------------------------------------------

def host_managed_zoned(path: str) -> bool:
    """True for host-managed SMR (zoned block) devices.

    Random writes/repairs on these disks are unsafe: consecutive write
    pointers and zone state reject random writes, while conventional
    zones at the front can still be overwritten (including the MBR/GPT).
    """
    try:
        name = os.path.basename(os.path.realpath(str(path or "")))
        if not name:
            return False
        with open(f"/sys/block/{name}/queue/zoned", "r", encoding="ascii", errors="replace") as fh:
            return fh.read().strip().lower() == "host-managed"
    except OSError:
        return False


def _unescape_mountinfo(value: str) -> str:
    """Decode the octal escapes used by proc(5) mountinfo mount points."""
    return (
        value.replace("\\040", " ")
        .replace("\\011", "\t")
        .replace("\\012", "\n")
        .replace("\\134", "\\")
    )


def _sysfs_block_name(major_minor: str) -> str | None:
    """Map a mountinfo major:minor to its /sys/dev/block node name."""
    node = f"/sys/dev/block/{major_minor}"
    if not os.path.exists(node):
        return None
    try:
        return os.path.basename(os.path.realpath(node)) or None
    except OSError:
        return None


def read_host_mountinfo(
    path: str,
    resolver: Callable[[str], str | None] | None = None,
) -> dict[str, list[tuple[str, str]]]:
    """Read a host /proc/<pid>/mountinfo into {block_name: [(mountpoint, fstype)]}.

    A container has its own mount namespace, so lsblk inside the container
    cannot see host mount points.  Docker deployments pass the host mountinfo
    through a read-only bind mount; this helper restores the safety view
    without sharing the host mount namespace.
    """
    resolve = resolver or _sysfs_block_name
    mounts: dict[str, list[tuple[str, str]]] = {}
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                parts = line.split()
                if len(parts) < 10 or "-" not in parts:
                    continue
                sep = parts.index("-")
                if len(parts) < sep + 2:
                    continue
                major_minor = parts[2]
                if ":" not in major_minor:
                    continue
                name = resolve(major_minor)
                if not name:
                    continue
                mountpoint = _unescape_mountinfo(parts[4])
                fstype = parts[sep + 1] if parts[sep + 1] != "none" else ""
                mounts.setdefault(name, []).append((mountpoint, fstype))
    except OSError:
        return {}
    return mounts


def merge_host_mountinfo(
    data: dict[str, Any],
    mounts: dict[str, list[tuple[str, str]]],
) -> dict[str, Any]:
    """Merge host mountpoints/fstypes into an lsblk JSON tree (in place)."""
    if not mounts or not isinstance(data, dict):
        return data

    def visit(node: Any) -> None:
        if not isinstance(node, dict):
            return
        name = str(node.get("name") or "")
        entries = mounts.get(name) or []
        if entries:
            current = node.get("mountpoints")
            if current is None:
                current = node.get("mountpoint")
            if current is None:
                current = []
            if isinstance(current, str):
                current = [current]
            if not isinstance(current, list):
                current = []
            mountpoints = [str(item) for item in current if item]
            for mountpoint, fstype in entries:
                if mountpoint and mountpoint not in mountpoints:
                    mountpoints.append(mountpoint)
                if fstype and not node.get("fstype"):
                    node["fstype"] = fstype
            node["mountpoints"] = mountpoints
        for child in node.get("children") or []:
            visit(child)

    for root in data.get("blockdevices") or []:
        visit(root)
    return data


def inspect_lsblk(lsblk_json: dict[str, Any], path: str, disk_type: str | None = None) -> dict[str, Any]:
    """Return whether a disk is in use, based on lsblk output.

    A disk with an unmounted filesystem is allowed (the user may explicitly
    destroy it).  A disk or any child with a mountpoint, an active stacked
    device, a stacked filesystem signature, or a sysfs holder is blocked.
    """
    reasons: list[str] = []
    mounts: list[str] = []
    fstypes: list[str] = []
    holders: list[str] = []

    if disk_type:
        reasons.append(f"控制器成员/虚拟盘（{disk_type}）")
    zoned = host_managed_zoned(path)
    if zoned:
        reasons.append("host-managed SMR（分区带）盘：拒绝随机写入/修复")

    def visit(node: dict[str, Any]) -> None:
        if not isinstance(node, dict):
            return
        name = str(node.get("name") or "")
        node_type = str(node.get("type") or "")
        if node_type in STACKED_TYPES:
            reasons.append(f"存在活动设备映射：{name}（{node_type}）")
        if node_type == "part" and node.get("fstype") in STACKED_FSTYPES:
            reasons.append(f"分区 {name} 是 {node.get('fstype')} 成员")
        fs = node.get("fstype")
        if fs:
            fstypes.append(str(fs))
            if str(fs) in STACKED_FSTYPES:
                reasons.append(f"文件系统标记为 {fs}：{name}")
        raw_mounts = node.get("mountpoints")
        if raw_mounts is None:
            raw_mounts = node.get("mountpoint")
        if isinstance(raw_mounts, str):
            raw_mounts = [raw_mounts]
        if isinstance(raw_mounts, list):
            for mount in raw_mounts:
                if mount:
                    mounts.append(str(mount))
                    reasons.append(f"存在挂载点 {mount}：{name}")
        if name:
            try:
                found = os.listdir(f"/sys/class/block/{name}/holders")
            except OSError:
                found = []
            if found:
                holders.extend(found)
                reasons.append(f"设备 {name} 正被 {', '.join(found)} 持有")
        for child in node.get("children") or []:
            visit(child)

    found_node = None
    for node in lsblk_json.get("blockdevices") or []:
        if not isinstance(node, dict):
            continue
        if str(node.get("path") or "") == path or str(node.get("name") or "") == os.path.basename(path):
            found_node = node
            break
    if found_node is None:
        # Sometimes lsblk exposes a partition path but not the parent.
        for node in lsblk_json.get("blockdevices") or []:
            if not isinstance(node, dict):
                continue
            if str(node.get("path") or "") == path:
                found_node = node
                break
    if found_node is None:
        reasons.append(f"lsblk 中找不到设备 {path}")
    else:
        visit(found_node)

    # de-duplicate while preserving order
    def unique(items: list[str]) -> list[str]:
        out: list[str] = []
        for item in items:
            if item and item not in out:
                out.append(item)
        return out

    reasons = unique(reasons)
    mounts = unique(mounts)
    fstypes = unique(fstypes)
    holders = unique(holders)
    return {
        "blocked": bool(reasons),
        "reasons": reasons,
        "mountpoints": mounts,
        "fstypes": fstypes,
        "holders": holders,
        "device": path,
        "zoned": zoned,
    }


def disk_usage(disk: dict[str, Any]) -> dict[str, Any]:
    path = str(disk.get("path") or "")
    disk_type = str(disk.get("type") or "").strip() or None
    if not path.startswith("/dev/"):
        return {
            "blocked": True,
            "reasons": [f"不是整块设备路径：{path or '空'}"],
            "mountpoints": [], "fstypes": [], "holders": [], "device": path,
            "zoned": False,
        }
    try:
        proc = subprocess.run(
            ["lsblk", "-J", "-b", "-o", "NAME,PATH,TYPE,MOUNTPOINTS,FSTYPE"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=12,
            text=True, encoding="utf-8", errors="replace", check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip() or f"lsblk 返回码 {proc.returncode}")
        data = json.loads(proc.stdout)
        mountinfo_path = os.environ.get("HDS_HOST_MOUNTINFO", "").strip()
        if mountinfo_path:
            host_mounts = read_host_mountinfo(mountinfo_path)
            if not host_mounts:
                return {
                    "blocked": True,
                    "reasons": [f"无法读取宿主挂载信息：{mountinfo_path}"],
                    "mountpoints": [], "fstypes": [], "holders": [], "device": path,
                    "zoned": False,
                }
            data = merge_host_mountinfo(data, host_mounts)
    except Exception as exc:  # noqa: BLE001
        return {
            "blocked": True,
            "reasons": [f"无法检查磁盘占用：{exc}"],
            "mountpoints": [], "fstypes": [], "holders": [], "device": path,
            "zoned": False,
        }
    return inspect_lsblk(data, path, disk_type)


def _device_size(path: str, fallback: int | None = None) -> int:
    try:
        st = os.stat(path)
        if stat.S_ISREG(st.st_mode):
            return int(st.st_size)
    except OSError:
        pass
    if fallback:
        return int(fallback)
    for cmd in (["blockdev", "--getsize64", path], ["lsblk", "-J", "-b", "-d", "-o", "SIZE,PATH"]):
        try:
            proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  timeout=10, text=True, check=False)
            if proc.returncode != 0:
                continue
            if cmd[0] == "blockdev":
                return int(proc.stdout.strip())
            data = json.loads(proc.stdout)
            for node in data.get("blockdevices") or []:
                if node.get("path") == path:
                    return int(node.get("size") or 0)
        except Exception:  # noqa: BLE001
            continue
    raise SurfaceError("无法获取设备容量")


# ---------------------------------------------------------------------------
# pattern helpers
# ---------------------------------------------------------------------------

def _pattern_base(pattern: str, block_index: int, chunk_no: int, seed: int) -> bytes:
    if pattern == "zero":
        return b"\x00" * ALIGN
    if pattern == "one":
        return b"\xff" * ALIGN
    if pattern == "block":
        tag = struct.pack("<QQ", int(block_index), int(chunk_no)) + b"HDSBLK!!"
        return (tag * (ALIGN // len(tag) + 1))[:ALIGN]
    if pattern == "random":
        rng = random.Random(
            (seed ^ (int(block_index) * 0x9E3779B1) ^ (int(chunk_no) * 0x85EBCA6B)) & 0xFFFFFFFFFFFFFFFF
        )
        return rng.randbytes(ALIGN)
    raise ValueError(f"未知写入图案：{pattern}")


def _fill_pattern(view: memoryview, length: int, pattern: str, block_index: int, chunk_no: int, seed: int) -> None:
    if length % ALIGN:
        raise SurfaceError("内部错误：非对齐的写入长度")
    base = _pattern_base(pattern, block_index, chunk_no, seed)
    view[:length] = base * (length // ALIGN)


# ---------------------------------------------------------------------------
# raw block-device runner
# ---------------------------------------------------------------------------

class SurfaceTester:
    def __init__(
        self,
        store: Any,
        notifier: Any,
        version: str = "1.0.0",
        temperature_getter: Callable[[str], float | None] | None = None,
    ):
        self.store = store
        self.notifier = notifier
        self.version = version
        self.temperature_getter = temperature_getter or (lambda _disk_id: None)
        self._lock = threading.RLock()
        self._active: dict[str, Any] | None = None
        self._blocks: bytearray | None = None
        self._error_log: list[dict[str, Any]] = []
        self._thread: threading.Thread | None = None
        self._abort = threading.Event()
        self._last_db = 0.0
        self._usage_cache: dict[tuple[Any, Any], tuple[float, dict[str, Any]]] = {}
        try:
            self.store.surface_mark_interrupted()
        except Exception as exc:  # noqa: BLE001
            LOG.warning("清理上次中断的表面测试失败: %s", exc)

    # -- public API ----------------------------------------------------
    def is_active(self) -> bool:
        with self._lock:
            return bool(self._active and self._active.get("status") == "running")

    def usage_for(self, disk: dict[str, Any], max_age: float = 10.0) -> dict[str, Any]:
        key = (disk.get("id"), disk.get("path"))
        now = time.time()
        with self._lock:
            cached = self._usage_cache.get(key)
        if cached and now - cached[0] < max_age:
            return cached[1]
        usage = disk_usage(disk)
        with self._lock:
            self._usage_cache[key] = (now, usage)
        return usage

    def start(
        self,
        disk: dict[str, Any],
        mode: str,
        pattern: str = "zero",
        order: str = "sequential",
        start_block: int = 0,
        end_block: int = TOTAL_BLOCKS - 1,
        confirm: str = "",
        destructive_allowed: bool = False,
        test_only: bool = False,
    ) -> dict[str, Any]:
        mode = str(mode or "").strip().lower()
        pattern = str(pattern or "zero").strip().lower()
        order = str(order or "sequential").strip().lower()
        if mode not in MODES:
            raise SurfaceError("测试模式只能是 read、refresh、write、repair 或 quick")
        if pattern not in PATTERNS:
            raise SurfaceError("写入图案只能是 zero、one、block 或 random")
        if order not in ORDERS:
            raise SurfaceError("扇区顺序只能是 sequential、backward、random 或 butterfly")
        try:
            start_block = int(start_block)
            end_block = int(end_block)
        except (TypeError, ValueError):
            raise SurfaceError("块范围必须是整数") from None
        if not (0 <= start_block <= end_block < TOTAL_BLOCKS):
            raise SurfaceError("块范围必须是 0–9999，且起始块不能大于结束块")

        path = str(disk.get("path") or "")
        disk_id = str(disk.get("id") or "")
        if not path or not disk_id:
            raise SurfaceError("缺少设备路径或硬盘 ID")
        confirm_texts = {
            "write": "ERASE",
            "refresh": "REFRESH",
            "repair": "REPAIR",
            "quick": "REPAIR",
        }
        if mode in confirm_texts:
            expected = confirm_texts[mode]
            if str(confirm or "") != expected:
                raise SurfacePermission(f"{MODE_LABELS[mode]}需要输入 {expected} 确认")
            if not test_only and not destructive_allowed:
                raise SurfacePermission("写/刷新/修复测试需要先在设置中设置破坏性测试口令")
        if not test_only:
            try:
                st = os.stat(path)
            except OSError as exc:
                raise SurfaceError(f"无法访问设备：{exc}") from None
            if not stat.S_ISBLK(st.st_mode):
                raise SurfaceError("表面测试只允许整块物理盘")
            if disk.get("type"):
                raise SurfaceConflict(f"控制器成员/虚拟盘暂不支持表面测试（{disk.get('type')}）")
            usage = disk_usage(disk)
            if mode != "read" and usage["blocked"]:
                raise SurfaceConflict("磁盘正在使用，禁止写入/刷新/修复测试：" + "；".join(usage["reasons"]))
        else:
            usage = {"blocked": False, "reasons": [], "mountpoints": [], "fstypes": [], "holders": [], "device": path}

        size = _device_size(path, disk.get("size"))
        boundaries = block_boundaries(size)
        if mode == "quick":
            latest = self.store.surface_latest(disk_id)
            raw_blocks = str((latest or {}).get("blocks") or "")
            targets = [i for i, ch in enumerate(raw_blocks[:TOTAL_BLOCKS]) if ch == "3"]
            if not targets:
                raise SurfaceError("没有可快速修复的坏块；请先完成一次带坏块的表面测试")
            start_block = min(targets)
            end_block = max(targets)
            target_set = set(targets)
            block_indices = [i for i in ordered_blocks(start_block, end_block, order) if i in target_set]
            total_bytes = sum(boundaries[i + 1] - boundaries[i] for i in targets)
        else:
            block_indices = ordered_blocks(start_block, end_block, order)
            total_bytes = boundaries[end_block + 1] - boundaries[start_block]
        if not block_indices or total_bytes <= 0:
            raise SurfaceError("选定块范围没有可测试的字节")

        with self._lock:
            if self._active and self._active.get("status") == "running":
                raise SurfaceConflict(
                    f"已有表面测试正在运行：{self._active.get('device')} "
                    f"{self._active.get('mode')}"
                )
            blocks = bytearray(TOTAL_BLOCKS)
            test_id = self.store.surface_create(
                disk_id=disk_id,
                device=path,
                model=str(disk.get("model") or ""),
                mode=mode,
                pattern=pattern,
                order_name=order,
                start_block=start_block,
                end_block=end_block,
                bytes_total=total_bytes,
            )
            initial_temp = disk.get("temperature")
            state = {
                "test_id": test_id,
                "disk_id": disk_id,
                "device": path,
                "model": str(disk.get("model") or ""),
                "mode": mode,
                "pattern": pattern,
                "order": order,
                "start_block": start_block,
                "end_block": end_block,
                "start_ts": int(time.time()),
                "end_ts": None,
                "updated_at": time.time(),
                "status": "running",
                "bytes_total": int(total_bytes),
                "bytes_done": 0,
                "errors": 0,
                "repaired": 0,
                "bad_blocks": 0,
                "max_temp": float(initial_temp) if initial_temp is not None else None,
                "message": "",
                "direct_io": True,
                "speed_bps": 0.0,
                "eta_seconds": None,
                "percent": 0.0,
                "current_block": None,
                "error_log": [],
            }
            self._active = state
            self._blocks = blocks
            self._error_log = []
            self._abort.clear()
            self._last_db = 0.0
            thread = threading.Thread(
                target=self._run,
                args=(state, blocks, disk, mode, pattern, order,
                      start_block, end_block, size, boundaries,
                      test_only, block_indices),
                name="hdsentinel-surface",
                daemon=True,
            )
            self._thread = thread
            thread.start()
        return self._active_public()

    def abort(self) -> dict[str, Any]:
        with self._lock:
            if not self._active or self._active.get("status") != "running":
                raise SurfaceConflict("当前没有正在运行的表面测试")
            self._abort.set()
            self._active["message"] = "正在中止（等待当前块完成）…"
            return self._active_public()

    def stop(self) -> None:
        self._abort.set()
        thread = self._thread
        if thread and thread.is_alive():
            thread.join(timeout=5)
        with self._lock:
            if self._active and self._active.get("status") == "running":
                self._active["status"] = "failed"
                self._active["message"] = "服务停止，测试中断"
                self._active["end_ts"] = int(time.time())
                self._active = None

    def _active_public(self) -> dict[str, Any] | None:
        with self._lock:
            if not self._active:
                return None
            out = dict(self._active)
            out["error_log"] = list(self._active.get("error_log") or [])
            out["blocks"] = _blocks_to_text(self._blocks)
            return out

    def status(self, disk_id: str | None = None) -> dict[str, Any]:
        with self._lock:
            active = self._active_public() if (self._active and self._active.get("status") == "running") else None
        latest = None
        history: list[dict[str, Any]] = []
        if disk_id:
            latest = decode_test_row(self.store.surface_latest(disk_id))
            history = [decode_test_row(row) for row in self.store.surface_history(disk_id, 8)]
        active_for = active if active and active.get("disk_id") == disk_id else None
        other_active = active if active and active.get("disk_id") != disk_id else None
        return {
            "disk_id": disk_id,
            "active": active_for,
            "other_active": other_active,
            "latest": latest,
            "history": history,
        }

    def _provider_configured(self) -> bool:
        try:
            settings = self.notifier.get_settings()
            return bool(str(settings.get("pushplus_token") or "").strip()
                        or str(settings.get("webhook_url") or "").strip())
        except Exception:  # noqa: BLE001
            return False

    # -- runner --------------------------------------------------------
    def _run(
        self,
        state: dict[str, Any],
        blocks: bytearray,
        disk: dict[str, Any],
        mode: str,
        pattern: str,
        order: str,
        start_block: int,
        end_block: int,
        full_size: int,
        boundaries: list[int],
        test_only: bool,
        block_indices: list[int],
    ) -> None:
        path = str(state["device"])
        disk_id = str(state["disk_id"])
        error_log: list[dict[str, Any]] = []
        errors = 0
        repaired = 0
        bad_blocks = 0
        bytes_done = 0
        max_temp = state.get("max_temp")
        status = "completed"
        message = ""
        direct_io = True
        opened = False
        fd = -1
        buf_a = buf_b = None
        mv_a = mv_b = None
        repair_buf = None
        repair_mv = None
        last_temp_check = time.time()
        last_publish = time.time()
        start_time = time.time()
        total_bytes = int(state["bytes_total"])
        pattern_seed = random.randrange(0, 1 << 62)
        chunk_size = 0
        try:
            flags = os.O_RDONLY if mode == "read" else os.O_RDWR
            direct_flag = getattr(os, "O_DIRECT", 0)
            try:
                fd = os.open(path, flags | direct_flag)
                direct_io = bool(direct_flag)
            except OSError:
                fd = os.open(path, flags)
                direct_io = False
            opened = True

            selected_sizes = [boundaries[i + 1] - boundaries[i] for i in block_indices]
            max_block = max(selected_sizes) if selected_sizes else 0
            if max_block <= 0:
                raise SurfaceError("选定的块大小为 0，无法测试")
            chunk_size = max(ALIGN, min(MAX_CHUNK, max_block))
            chunk_size = (chunk_size // ALIGN) * ALIGN
            if chunk_size <= 0:
                raise SurfaceError("内部错误：块大小无效")

            buf_a = mmap.mmap(-1, chunk_size)
            mv_a = memoryview(buf_a)
            if mode in ("repair", "quick"):
                repair_buf = mmap.mmap(-1, ALIGN)
                repair_mv = memoryview(repair_buf)
            if mode in ("write", "refresh"):
                buf_b = mmap.mmap(-1, chunk_size)
                mv_b = memoryview(buf_b)
            if mode == "write" and pattern in ("zero", "one"):
                fill = (b"\x00" if pattern == "zero" else b"\xff") * chunk_size
                mv_a[:] = fill

            aborted = False
            for idx, block_index in enumerate(block_indices):
                if self._abort.is_set():
                    aborted = True
                    break
                block_start = boundaries[block_index]
                block_end = boundaries[block_index + 1]
                block_size = block_end - block_start
                if block_size <= 0:
                    blocks[block_index] = 1
                    continue
                with self._lock:
                    state["current_block"] = int(block_index)
                block_failed = False
                block_repaired = False
                block_started = False
                chunk_no = 0
                off = block_start
                while off < block_end:
                    if self._abort.is_set():
                        aborted = True
                        break
                    length = min(chunk_size, block_end - off)
                    if length <= 0:
                        break
                    block_started = True

                    if mode == "write" and pattern in ("block", "random"):
                        _fill_pattern(mv_a, length, pattern, block_index, chunk_no, pattern_seed)

                    chunk_failed = False
                    chunk_repaired = False
                    chunk_repair_count = 0
                    chunk_error: Exception | None = None
                    chunk_error_offset = off
                    chunk_error_length = length
                    op_label = "读取"

                    if mode in ("read", "repair", "quick"):
                        for attempt in range(MAX_RETRIES + 1):
                            try:
                                self._read_exact(fd, mv_a, length, off)
                                break
                            except OSError as exc:
                                chunk_error = exc
                                if attempt >= MAX_RETRIES:
                                    chunk_failed = True
                                    break
                                chunk_repaired = True
                                time.sleep(0.1)
                        if chunk_failed and mode in ("repair", "quick") and not aborted:
                            chunk_failed = False
                            chunk_repaired = False
                            chunk_error = None
                            op_label = "读取/修复"
                            repaired_sectors = 0
                            failed_sectors: list[tuple[int, Exception]] = []
                            scan_off = off
                            zero4k = b"\x00" * ALIGN
                            while scan_off < off + length:
                                if self._abort.is_set():
                                    aborted = True
                                    break
                                try:
                                    self._read_exact(fd, repair_mv, ALIGN, scan_off)
                                except OSError:
                                    sector_ok = False
                                    sector_exc: Exception | None = None
                                    for repair_attempt in range(MAX_RETRIES + 1):
                                        try:
                                            repair_mv[:] = zero4k
                                            self._write_exact(fd, repair_mv, ALIGN, scan_off)
                                            self._sync(fd)
                                            self._read_exact(fd, repair_mv, ALIGN, scan_off)
                                            if repair_mv[:ALIGN] != zero4k:
                                                raise VerifyError("修复后回读内容不匹配")
                                            sector_ok = True
                                            break
                                        except (OSError, VerifyError) as exc:
                                            sector_exc = exc
                                            if repair_attempt >= MAX_RETRIES:
                                                break
                                            time.sleep(0.1)
                                    if sector_ok:
                                        repaired_sectors += 1
                                    else:
                                        failed_sectors.append((scan_off, sector_exc or VerifyError("修复失败")))
                                scan_off += ALIGN
                            if aborted:
                                break
                            if repaired_sectors:
                                chunk_repaired = True
                                chunk_repair_count = repaired_sectors
                            elif not failed_sectors:
                                chunk_repaired = True
                            if failed_sectors:
                                chunk_failed = True
                                chunk_error = failed_sectors[0][1]
                                chunk_error_offset = failed_sectors[0][0]
                                chunk_error_length = ALIGN
                    else:
                        if mode == "refresh":
                            # Read the original bytes once; reuse them for
                            # write/verify retries so a damaged first write
                            # never feeds corrupted data back into the buffer.
                            for attempt in range(MAX_RETRIES + 1):
                                try:
                                    self._read_exact(fd, mv_a, length, off)
                                    break
                                except OSError as exc:
                                    chunk_error = exc
                                    if attempt >= MAX_RETRIES:
                                        chunk_failed = True
                                        break
                                    chunk_repaired = True
                                    time.sleep(0.1)
                        if not chunk_failed:
                            for attempt in range(MAX_RETRIES + 1):
                                try:
                                    self._write_exact(fd, mv_a, length, off)
                                    self._sync(fd)
                                    if not direct_io:
                                        try:
                                            os.posix_fadvise(
                                                fd, off, length, os.POSIX_FADV_DONTNEED
                                            )
                                        except (AttributeError, OSError):
                                            pass
                                    self._read_exact(fd, mv_b, length, off)
                                    if mv_a[:length] != mv_b[:length]:
                                        raise VerifyError("回读内容与写入内容不一致")
                                    break
                                except (OSError, VerifyError) as exc:
                                    chunk_error = exc
                                    op_label = "写入/校验"
                                    if attempt >= MAX_RETRIES:
                                        chunk_failed = True
                                        break
                                    chunk_repaired = True
                                    time.sleep(0.2)
                        elif mode == "refresh":
                            op_label = "读取原数据"

                    if aborted:
                        break
                    if chunk_repaired:
                        repaired += (chunk_repair_count or 1)
                        block_repaired = True
                    if chunk_failed:
                        errors += 1
                        block_failed = True
                        entry = {
                            "block": int(block_index),
                            "offset": int(chunk_error_offset),
                            "length": int(chunk_error_length),
                            "op": op_label,
                            "error": str(chunk_error or "I/O error")[:300],
                        }
                        error_log.append(entry)
                        if len(error_log) > 200:
                            del error_log[:-200]
                    bytes_done += length
                    chunk_no += 1
                    off += length

                    now = time.time()
                    if now - last_publish >= 0.5:
                        self._publish_progress(
                            state, blocks, bytes_done, errors, repaired,
                            bad_blocks, max_temp, error_log, direct_io,
                            speed_only=True,
                        )
                        last_publish = now

                    if aborted:
                        if block_started:
                            blocks[block_index] = 4
                        break

                if aborted:
                    if block_started and blocks[block_index] == 0:
                        blocks[block_index] = 4
                    break

                if block_failed:
                    blocks[block_index] = 3
                    bad_blocks += 1
                elif block_repaired:
                    blocks[block_index] = 2
                else:
                    blocks[block_index] = 1

                now = time.time()
                if now - last_temp_check >= 30:
                    try:
                        temp = self.temperature_getter(disk_id)
                        if temp is not None and (max_temp is None or float(temp) > max_temp):
                            max_temp = float(temp)
                    except Exception:  # noqa: BLE001
                        pass
                    last_temp_check = now
                self._publish_progress(
                    state, blocks, bytes_done, errors, repaired, bad_blocks,
                    max_temp, error_log, direct_io, force=True,
                )
                last_publish = now

            if aborted:
                status = "aborted"
                message = "用户中止；已测试的数据不会恢复"
            elif errors:
                status = "completed"
                message = "测试完成，但发现读写/校验/修复错误"
            else:
                status = "completed"
                message = "测试完成，未发现读写/校验/修复错误"

            if mode in ("write", "repair", "quick") and not test_only:
                try:
                    self._reread_partitions(path)
                except Exception:  # noqa: BLE001
                    pass
        except Exception as exc:  # noqa: BLE001
            status = "failed"
            message = f"测试失败：{exc}"
            LOG.warning("表面测试失败 %s: %s", path, exc)
        finally:
            try:
                if mv_a is not None:
                    mv_a.release()
                if mv_b is not None:
                    mv_b.release()
                if repair_mv is not None:
                    repair_mv.release()
                if buf_a is not None:
                    buf_a.close()
                if buf_b is not None:
                    buf_b.close()
                if repair_buf is not None:
                    repair_buf.close()
            except Exception:  # noqa: BLE001
                pass
            if opened and fd >= 0:
                try:
                    os.close(fd)
                except OSError:
                    pass

            end_ts = int(time.time())
            elapsed = max(0.001, time.time() - start_time)
            speed = bytes_done / elapsed if elapsed > 0 else 0.0
            state.update({
                "end_ts": end_ts,
                "status": status,
                "bytes_done": int(bytes_done),
                "errors": int(errors),
                "repaired": int(repaired),
                "bad_blocks": int(bad_blocks),
                "max_temp": max_temp,
                "message": message,
                "direct_io": bool(direct_io),
                "error_log": list(error_log),
                "speed_bps": speed,
                "eta_seconds": 0.0,
                "percent": round(min(100.0, bytes_done / total_bytes * 100.0), 3) if total_bytes else 0.0,
            })
            self._persist(state, blocks, force=True)
            self._finish_event(state)
            with self._lock:
                if self._active is state:
                    self._active = None
                self._thread = None

    # -- I/O helpers ---------------------------------------------------
    @staticmethod
    def _read_exact(fd: int, view: memoryview, length: int, offset: int) -> None:
        n = os.preadv(fd, [view[:length]], offset)
        if n != length:
            raise OSError(errno.EIO, f"短读 {n}/{length}")

    @staticmethod
    def _write_exact(fd: int, view: memoryview, length: int, offset: int) -> None:
        n = os.pwritev(fd, [view[:length]], offset)
        if n != length:
            raise OSError(errno.EIO, f"短写 {n}/{length}")

    @staticmethod
    def _sync(fd: int) -> None:
        try:
            os.fdatasync(fd)
        except OSError:
            os.fsync(fd)

    @staticmethod
    def _reread_partitions(path: str) -> None:
        if fcntl is None:
            return
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
        try:
            fcntl.ioctl(fd, 0x125F, 0)  # BLKRRPART
        finally:
            os.close(fd)

    # -- progress / DB / event ----------------------------------------
    def _publish_progress(
        self,
        state: dict[str, Any],
        blocks: bytearray,
        bytes_done: int,
        errors: int,
        repaired: int,
        bad_blocks: int,
        max_temp: float | None,
        error_log: list[dict[str, Any]],
        direct_io: bool,
        force: bool = False,
        speed_only: bool = False,
    ) -> None:
        now = time.time()
        start = float(state.get("start_ts") or now)
        elapsed = max(0.001, now - start)
        total = float(state.get("bytes_total") or 1)
        speed = bytes_done / elapsed
        update = {
            "updated_at": now,
            "bytes_done": int(bytes_done),
            "errors": int(errors),
            "repaired": int(repaired),
            "bad_blocks": int(bad_blocks),
            "max_temp": max_temp,
            "error_log": list(error_log),
            "direct_io": bool(direct_io),
            "speed_bps": speed,
            "percent": round(min(100.0, bytes_done / total * 100.0), 3),
            "eta_seconds": ((total - bytes_done) / speed) if speed > 0 and not speed_only else state.get("eta_seconds"),
        }
        with self._lock:
            state.update(update)
        if force or now - self._last_db >= 2.5:
            self._persist(state, blocks, force=force)

    def _persist(self, state: dict[str, Any], blocks: bytearray, force: bool = False) -> None:
        now = time.time()
        if not force and now - self._last_db < 1.5:
            return
        try:
            self.store.surface_update(
                int(state["test_id"]),
                end_ts=state.get("end_ts"),
                status=state.get("status") or "running",
                bytes_total=int(state.get("bytes_total") or 0),
                bytes_done=int(state.get("bytes_done") or 0),
                errors=int(state.get("errors") or 0),
                repaired=int(state.get("repaired") or 0),
                bad_blocks=int(state.get("bad_blocks") or 0),
                max_temp=state.get("max_temp"),
                message=state.get("message") or "",
                blocks=_blocks_to_text(blocks),
                error_log=json.dumps(state.get("error_log") or [], ensure_ascii=False),
                direct_io=bool(state.get("direct_io")),
            )
            self._last_db = now
        except Exception as exc:  # noqa: BLE001
            LOG.warning("写入表面测试进度失败: %s", exc)

    def _finish_event(self, state: dict[str, Any]) -> None:
        status = str(state.get("status") or "failed")
        mode = str(state.get("mode") or "")
        model = str(state.get("model") or "硬盘")
        errors = int(state.get("errors") or 0)
        bad = int(state.get("bad_blocks") or 0)
        if status == "completed":
            title = f"表面测试完成：{model}"
            level = "warn" if errors else "info"
        elif status == "aborted":
            title = f"表面测试已中止：{model}"
            level = "info"
        else:
            title = f"表面测试失败：{model}"
            level = "crit"
        duration = max(0.0, float(state.get("end_ts") or time.time()) - float(state.get("start_ts") or time.time()))
        summary = self._summary_text(state, duration)
        notify = bool((errors or status == "failed") and self._provider_configured())
        try:
            self.store.add_event(
                time.time(), level, "surface", title, summary,
                state.get("disk_id"), notify=notify,
            )
            if notify:
                self.notifier.wake()
        except Exception as exc:  # noqa: BLE001
            LOG.warning("写入表面测试事件失败: %s", exc)

    @staticmethod
    def _summary_text(state: dict[str, Any], duration: float) -> str:
        mode = MODE_LABELS.get(str(state.get("mode")), str(state.get("mode")))
        gb = float(state.get("bytes_done") or 0) / 1_000_000_000
        total_gb = float(state.get("bytes_total") or 0) / 1_000_000_000
        errors = int(state.get("errors") or 0)
        repaired = int(state.get("repaired") or 0)
        bad = int(state.get("bad_blocks") or 0)
        temp = state.get("max_temp")
        temp_text = f"{float(temp):.0f}°C" if temp is not None else "--"
        parts = [
            f"{mode}",
            f"{gb:.2f}/{total_gb:.2f} GB",
            f"错误 {errors}",
            f"重试后成功 {repaired}",
            f"坏块 {bad}",
            f"最高温 {temp_text}",
            f"用时 {format_duration(duration)}",
        ]
        if state.get("direct_io") is False:
            parts.append("缓冲 I/O")
        if state.get("message"):
            parts.append(str(state.get("message")))
        return "；".join(parts)


def _blocks_to_text(blocks: bytearray | None) -> str:
    if not blocks:
        return "0" * TOTAL_BLOCKS
    return "".join(chr(48 + (int(v) & 7)) for v in blocks)


def decode_test_row(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if not row:
        return None
    out = dict(row)
    out["direct_io"] = bool(out.get("direct_io", 1))
    raw = out.get("error_log")
    if isinstance(raw, str):
        try:
            out["error_log"] = json.loads(raw)
        except json.JSONDecodeError:
            out["error_log"] = []
    if not isinstance(out.get("error_log"), list):
        out["error_log"] = []
    return out
