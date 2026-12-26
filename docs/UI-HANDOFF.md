# 硬盘哨兵 Web UI 交接与 Codex 优化说明

当前版本：**1.10.1**  
交接日期：2026-12-23  
项目目录：`hdsentinel-fnos/`

这份文档用于把当前 Web UI 的代码结构、接口契约、设计约束和已知问题完整交接给 Codex / 其他前端优化者。目标是**在不改变硬盘哨兵后端行为、不重新引入 SSD Senitel、不执行破坏性磁盘操作**的前提下优化界面和前端代码结构。

---

## 0. 给 Codex 的直接任务

请先读完本文件，再改 UI：

> 优化 `hdsentinel-fnos` 的 Web UI，保持现有功能、API 契约、安全限制和数据目录不变。  
> 重点是：拆分过大的前端文件、统一组件和视觉规范、改善响应式/可访问性、修复交互状态同步、保持 6 个顶部选项卡，不重新加入已经移除的“SSD 哨兵”页面。  
> 不要在前端引入 CDN、在线字体或外部脚本；当前页面的 CSP 是 `script-src 'self'`。  
> 不要调用写盘、修复、格式化、坏道修复等破坏性接口做 UI 测试。

当前导航固定为：

```text
总览 / 表面测试 / 坏道检测 / 历史快照 / 事件 / 设置
```

`#/ssdsentinel`、`/api/ssdsentinel/status`、`app/bin/ssd-sentinel-cli` 已在 1.10.1 删除，**不要恢复**。

---

## 1. 文件与代码规模

| 文件 | 作用 | 当前规模 |
| --- | --- | ---: |
| `app/ui/index.html` | 页面壳、顶部导航、静态页面的 HTML 结构 | 407 行 |
| `app/ui/app.js` | 全部前端逻辑：状态、路由、接口、渲染、轮询、弹窗、图表 | 3420 行 / 约 185 KB |
| `app/ui/style.css` | 设计变量、布局、组件、响应式、深浅色主题 | 690 行 |
| `app/server/app.py` | Python 标准库 HTTP 服务，所有 `/api/*` 后端 | — |
| `docs/screens/` | 页面截图，`dashboard.png`、`snapshots-page.png` 已按当前 6 标签页重拍 | — |
| `scripts/build_fpk.py` | 生成 fnOS `.fpk` 安装包 | — |

前端特点：

- **原生 JS，无框架、无打包器、无 npm 构建**。
- 页面加载 `index.html`，再加载 `/app.js` 和 `/style.css`。
- 通过 `hash` 路由切换 `section.view`，没有服务端渲染。
- 大部分内容由 JS 用模板字符串写入 `innerHTML`；表格、卡片、表单、图表都手写。
- 必须保留离线运行能力；当前没有 CDN 依赖。
- UI 测试目前以浏览器冒烟测试和模块测试为主，没有前端单元测试框架。

运行地址：`http://<NAS_IP>:18766/`  
当前已安装版本：`1.10.1`。

---

## 2. 页面结构与路由

### 顶部结构

`index.html` 的 `<header class="topbar">`：

- 左侧品牌区 `brand`。
- 中间 `.tabs` 中 6 个 `<a>` 选项卡。
- 右侧：监控状态 chip、刷新按钮、主题切换按钮。
- 页面主体是 `<main class="page">`，每个页面为一个 `<section class="view">`。

### 路由

`app.js` 的 `parseRoute()` 位于约 3156 行：

| Hash | 页面 | 渲染入口 |
| --- | --- | --- |
| `#/` | 总览 | `renderOverview()` |
| `#/disk/<id>` | 单盘详情 | `loadDisk()` / `renderDisk()` |
| `#/surface`、`#/surface/<id>` | 表面测试 | `loadSurfacePage()` / `renderSurfacePage()` |
| `#/badsector`、`#/badsector/<id>` | 坏道检测 + LBA 块读 | `loadBadSectorPage()` / `renderBadSectorPage()` |
| `#/snapshots` | 历史快照 | `loadSnapshotsPage()` / `renderSnapshotsPage()` |
| `#/events` | 事件与告警 | `loadEvents()` / `renderEventList()` |
| `#/settings` | 设置 | `loadSettingsData()` / `renderSettingsValues()` |

`showView()` 约在 3175 行，负责隐藏/显示 `#view*` 和切换 `.tab.active`。

注意：

- `viewDashboard`、`viewSnapshots`、`viewEvents`、`viewSettings` 在 `index.html` 中已有静态结构。
- `viewDisk`、`viewSurface`、`viewBadSector` 是空容器，由 JS 动态渲染。
- `#/ssdsentinel` 已删除；旧书签会落到总览，不要重新添加导航。
- 顶栏移动端可以横向滚动；6 个英文/中文短标签应保持一行。

---

## 3. 前端状态和关键函数

`app.js` 顶部 `state` 对象包含：

```text
overview, view, diskId, disk, history, historyHours,
settings, scanning, loadingOverview, loadingDiskId, loadingEvents,
saving, selftestBusy,
surface, surfaceDiskId, surfaceLoadingId, surfaceError, surfaceTimer,
surfaceLoading, surfaceBusy,
badsector, badsectorDiskId, badsectorLoadingId, badsectorError,
badsectorTimer, badsectorBusy, badsectorLoading, badsectorIncludeSlow,
badMode, blockread, blockreadError, blockreadLoading, blockreadBusy,
snapshots, snapshotsAll, snapshotsTotal, snapshotsAuto,
snapshotsKeepDays, snapshotsKeepMax, snapshotsLoading, snapshotsBusy,
smartReport, smartReportLoading
```

关键基础函数：

| 函数 | 作用 |
| --- | --- |
| `api(path, options)` | 统一 `fetch`、JSON 解析、错误处理 |
| `esc(value)` | HTML 转义；模板字符串中必须继续使用 |
| `toast(message, kind)` | 全局浅色/错误 Toast |
| `confirmDialog(...)` | 普通确认弹窗 |
| `confirmTypedDialog(...)` | 输入确认词 |
| `confirmDestructiveDialog(...)` | 破坏性操作二次确认 + 口令 / 确认词 |
| `updateMonitorChip()` | 顶栏“监控中 / 正在扫描 / 离线”状态 |
| `backgroundTick()` | 每 15 秒按当前页面刷新 |
| `bindEvents()` | 全局点击 / change / 表单事件代理 |

主要渲染区：

- **总览**：`loadOverview()`、`renderOverview()`、`diskCard()`、`chartsHtml()`、`buildChart()`。
- **事件**：`loadEvents()`、`eventItem()`、`notifyText()`。
- **历史快照**：`loadSnapshotsPage()`、`renderSnapshotsPage()`、`snapshotTableHtml()`、`takeSnapshot()`、`setSnapshotAuto()`。
- **单盘详情**：`loadDisk()`、`renderDisk()`、`renderAttributes()`、`renderNvme()`、`renderScsi()`、`renderSelftests()`、`renderReportGuide()`。
- **表面测试**：`loadSurfacePage()`、`renderSurfacePage()`、`surfacePanelHtml()`、`drawSurfaceMap()`、`updateSurfaceControls()`、`startSurfaceTest()`、`abortSurfaceTest()`。
- **坏道检测**：`loadBadSectorPage()`、`renderBadSectorPage()`、`badSectorPanelHtml()`、`blockReadPanelHtml()`、`startBadDetection()`、`stopBadDetection()`、`startBadRepair()`、`startBlockRead()`。
- **设置**：`loadSettingsData()`、`renderSettingsValues()`、`collectSettings()`、`saveSettings()`、`testNotify()`。

---

## 4. 后端 API 契约（UI 只依赖这些）

除非同步改后端，否则不要改变字段名或请求方式。

### 读接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/health` | `{ok, service, version, time}` |
| GET | `/api/overview` | `{monitor, summary, disks, system, settings, started_at}` |
| GET | `/api/disk/<id>` | `{ok, disk}`，含完整 SMART / 属性 / 自检 / 报告字段 |
| GET | `/api/history/<id>?hours=24` | `{ok, disk_id, hours, points:[{t,temp,health,status}]}` |
| GET | `/api/events?limit=200&disk=<id>` | `{ok, events:[...]}` |
| GET | `/api/snapshots?limit=10&all=1` | `{ok, items:[...], total, auto_hours, keep_days, keep_max}` |
| GET | `/api/settings` | `{ok, settings: public_settings}` |
| GET | `/api/surface/status?disk=<id>` | 表面测试状态 |
| GET | `/api/badsector/status?disk=<id>` | DiskGenius 柱面检测状态 |
| GET | `/api/blockread/status?disk=<id>` | LBA 块读状态 |
| GET | `/api/export.csv?disk=<id>&hours=720` | CSV 下载 |
| GET | `/api/badsector/report?disk=<id>` | 坏道报表，`format=json` 可返回 JSON |
| GET | `/api/blockread/report?disk=<id>` | 块读报表 |

### 写接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/scan` | 立即扫描 SMART |
| POST | `/api/selftest` | `{disk, action:"short|long|abort"}` |
| POST | `/api/settings` | 保存设置；返回脱敏 settings |
| POST | `/api/snapshot` | 手动创建完整快照 |
| POST | `/api/test_notify` | 发送测试通知 |
| POST | `/api/surface/start` | 表面测试；写/刷新/修复需要口令和确认词 |
| POST | `/api/surface/abort` | 中止当前表面测试 |
| POST | `/api/badsector/start` | 柱面检测，只读 |
| POST | `/api/badsector/stop` | 停止当前检测 |
| POST | `/api/badsector/repair` | 坏道修复；需口令，`confirm:"ZERO"` |
| POST | `/api/badsector/clear` | 清空检测结果 |
| POST | `/api/blockread/start` | LBA 块读，只读 |
| POST | `/api/blockread/stop` | 停止块读 |
| POST | `/api/blockread/clear` | 清空块读结果 |

### 关键数据形状

**事件** `events[]`：

```text
id, ts, disk_id, level(info|warn|crit), kind, title, message,
notify, notified, notify_error, notify_attempts, notify_next
```

`kind` 可能是 `status`、`temperature`、`selftest`、`disk_removed`、`status_repeat`、`fault`、`fault_recover`、`snapshot` 等。

**快照** `items[]`：

```text
id, ts, auto(0|1), nochange(0|1),
disks: [{
  key, id, device, path, model, serial, kind, protocol,
  capacity, capacity_h, health, temperature, power_on_hours,
  status, smart_ok, grade(g|y|r), reason,
  fault_kind, fault_sev, defects, uncorrected, rereads,
  reallocated, pending, media_errors
}],
deltas: { [diskKey]: [ "缺陷数 0 → 4（+4）", ... ] },
summary: { total, green, yellow, red }
```

`nochange=1` 时 `disks=[]`，界面应显示“无异常（各盘关键计数与上次相同）”。

**设置** `public_settings` 当前包含：

```text
interval, retain_days, avoid_spinup, repeat_min, notify_recover,
snapshot_auto_hours, snapshot_keep_days, snapshot_keep_max,
health_warn, health_crit, temp_warn{hdd,ssd,nvme}, temp_crit{...},
webhook_url, pushplus_configured, destructive_password_configured
```

注意：`pushplus_token`、`destructive_password` **不会**从 GET 返回明文。

---

## 5. 当前 UI 已经实现的功能

### 总览

- 5 块盘（本机）卡片，显示型号、序列号、温度、健康度、状态、容量。
- 顶部监控状态、最后扫描时间。
- 温度 / 健康度 24h / 7d / 30d 曲线与 CSV 导出。
- 最近 5 条事件摘要，链接到完整事件页。
- 告警横幅（有异常时显示）。

### 单盘详情

- 健康度主值、来源（HDSentinel / heuristic）、本应用估算对照、说明折叠。
- 全部 SMART 原始 JSON、设备信息。
- ATA 属性逐项中文解释、NVMe 字段解释、SCSI 错误计数（紧凑无重复说明）。
- SMART 短/长自检、中止按钮、最近自检结果。
- 完整 `smartctl -x` 报告及字段中文导读、下载。
- 历史温度 / 健康度曲线。

### 表面测试

- 独立页面，磁盘卡片切换。
- 10000 块表面图（924×924），当前测试块蓝色标记。
- 只读 / 读+写回+读 / 写+读（破坏性）/ 磁盘修复 / 快速修复。
- 写 / 刷新 / 修复测试需要破坏性口令和勾选确认。
- HM-SMR、已挂载盘、RAID/LVM 等显示锁定原因。
- 历史结果、中止、续跑不支持。

### 坏道检测 / LBA 块读

- DiskGenius 风格柱面模式，B 阶梯阈值。
- 柱面范围 / 扇区 / 容量单位转换。
- 检测 / 停止 / 修复 / 清空 / 报表。
- HM-SMR 修复锁定、慢磁道、准确扇区复核。
- 第二模式 LBA 块读（128 KiB），六档延迟、ERR/TIME、异常块。
- 两种模式互斥启动。
- 轮询状态；测试本身是后端线程。

### 历史快照

- 6 个顶部选项卡之一，静态容器位于 `index.html`。
- 手动拍快照、自动间隔选择（关闭 / 6h / 12h / 24h / 3d / 7d）。
- 最近完整快照、记录总数、保留策略摘要。
- 表格：时间、类型、硬盘、变化明细。
- 无变化快照显示“无异常”，有变化逐盘显示增量。
- 更多/收起所有记录。
- 告警规则说明面板（红色故障、首次基线、不重复、恢复）。

### 告警 / 事件

- 状态变化、温度、自检、硬盘移除、故障计数、故障恢复。
- 事件列表显示级别、标题、消息、磁盘 ID、时间、推送状态。
- 推送失败时显示“推送失败，等待重试：…”（1.10.1 已支持）。

### 设置

- 监控采样间隔、采样/事件保留天数、自动快照间隔、快照保留天数/最大份数、持续告警重复间隔。
- 温度阈值、健康度阈值。
- Webhook、PushPlus Token（脱敏）、恢复通知开关、测试通知。
- 破坏性测试口令（脱敏、可清除）。
- 系统信息。

---

## 6. 设计系统

`style.css` 顶部定义了浅色和深色主题：

- 背景：`--bg` / `--bg-2`
- 卡片：`--card` / `--card-2` / `--card-3`
- 文本：`--text` / `--text-2` / `--muted` / `--faint`
- 状态色：`--ok` / `--warn` / `--crit` / `--info` / `--violet` / `--standby`
- 助手色：`--primary` / `--primary-soft` / `--primary-strong`
- 圆角：`--radius: 20px` / `--radius-sm: 14px`
- 字体：Inter / Segoe UI / PingFang SC / Microsoft YaHei / Noto Sans SC。
- 阴影：`--shadow` / `--shadow-soft`。

当前视觉更偏 dashboard：半透明白卡片、柔和阴影、顶部 tab pill、数据统计卡片、大圆角。

可统一的组件：

- 页面头 `page-head`
- 面板 `panel` + `panel-head` + `panel-tag`
- 按钮 `btn` + `ghost` / `primary` / `danger`
- 标签 `panel-tag`
- 事件 `event-item` / `event-badge`
- 表格 `data-table` / `table-wrap`
- 状态 `legend-dot` / `health-*`
- 快照 `snapshot-*`
- 弹窗 `modal` / `modal-card`

建议 Codex 不要把设计改成完全另一套；在现有 token 上收敛，确保 6 个页面一致。

---

## 7. 已知问题和优化机会

1. **`app.js` 过大**：单文件约 3420 行。建议拆成：
   - `core.js`：state、API、toast、弹窗、格式化
   - `overview.js` / `disk.js` / `surface.js` / `badsector.js` / `snapshots.js` / `events.js` / `settings.js`
   - 保持无构建或使用浏览器原生 ES modules。
   - 如果拆模块，注意当前 HTML 只加载一个 `/app.js`；CSP 允许同源 script，但必须保持 `script-src 'self'`。
2. **重复的 loading/empty/error 模式**：各页面手写模板；可统一为可复用渲染函数。
3. **状态同步**：设置页和快照页都有“自动快照间隔”；在快照页修改后，设置页若已渲染也要同步。当前 `setSnapshotAuto()` 只更新了快照页状态和 `#setSnapshotAuto`，可进一步统一处理。
4. **事件可读性**：事件列表只显示 level 徽标，没有显示 `kind`；故障/恢复事件只靠标题区分。可以增加小徽标或颜色，但不要改变通知状态逻辑。
5. **快照详情**：目前是汇总表，没有单快照详情抽屉；可加展开查看完整磁盘指标，但不要改变后端快照字段。
6. **`innerHTML` + `esc`**：新增模板必须继续使用 `esc()`；建议系统检查未转义插值。
7. **可访问性**：
   - 顶部 tab 缺 `aria-current` / `role=tablist`。
   - 弹窗打开时没有焦点锁定/自动聚焦。
   - 表头、按钮、状态徽标可补充 aria-label。
   - 颜色状态应同时有文字。
8. **移动端**：总览/设置/快照卡片在窄屏下要避免横向溢出；顶部 6 个 tab 可横向滚动，不能换行挤压。
9. **轮询**：`backgroundTick()` 每 15 秒刷新当前页；快照页也会拉列表。可根据 `document.hidden` 已有判断，但进一步减少不必要的请求。
10. **历史截图**：`docs/screens/` 中部分旧截图可能还是 SSD 哨兵移除前的导航；当前 `dashboard.png` 与 `snapshots-page.png` 已重拍，其他截图以实际页面为准。
11. **术语**：`历史曲线`（磁盘详情）和 `历史快照`（快照列表）是两种不同功能，UI 文案要区分清楚。
12. **页面控件密度**：坏道检测页参数较多，移动端需要更清晰的折叠/分组。
13. **可测试性**：可以加入简单的 Playwright 或本地浏览器 smoke 脚本，但不要引入生产运行时依赖。

---

## 8. 必须保持的安全/行为约束

- 不要改变破坏性测试口令逻辑和弹窗确认流程。
- 不要在没有用户明确确认时调用：
  - `/api/surface/start` 的 `write` / `refresh` / `repair`
  - `/api/badsector/repair`
  - 任何清空/修复操作
- 不要修改磁盘裸设备。
- 不要重新引入 `#/ssdsentinel`、`/api/ssdsentinel/status`、`ssd-sentinel-cli` 或 `SSD 哨兵` 导航。
- 不要改变 root app、Python 标准库、无前端构建、无在线 CDN 的约束。
- 不要删除现有历史快照、告警状态、事件和自检数据。
- 不要在前端显示 PushPlus Token / 破坏性口令明文。
- 不要修改 `app/server/*` 的业务语义；如必须改后端字段，先更新本交接文档和测试。

---

## 9. 验证方式

本机（开发机）测试：

```bash
python -m unittest discover -s hdsentinel-fnos/tests -p "test_*.py"
```

当前结果：**45 个通过，Windows 跳过 4 个 Linux 直接 I/O 用例**。

构建：

```bash
python hdsentinel-fnos/scripts/build_fpk.py
```

当前包：`dist/hdsentinel-1.10.1.fpk`  
SHA-256：`efb214f7366ffcd9978dbe89e49cc6f4211520f1abfa07ed8404f44435552046`

已安装并运行：`http://<NAS_IP>:18766/`，版本 `1.10.1`。

浏览器冒烟建议：

1. `/#/`：6 个 tab、5 块盘、健康度、最近事件。
2. `/#/disk/<id>`：SMART、属性、报告、自检。
3. `/#/surface`：磁盘切换、锁定原因、只读/写选项。
4. `/#/badsector`：柱面/LBA 块读模式、参数、结果区。
5. `/#/snapshots`：摘要、2 条快照、拍快照、自动间隔。
6. `/#/events`：事件、推送状态。
7. `/#/settings`：所有字段，`snapshot_auto_hours=6`、`snapshot_keep_days=180`、`snapshot_keep_max=500`。
8. 进入以上页面后，浏览器 Console 应无 JS 异常。

当前已实测：

- `GET /api/health` → `1.10.1`
- `GET /api/ssdsentinel/status` → 404
- 顶部导航只有 6 个 tab，且不含“SSD 哨兵”
- `GET /api/snapshots` 返回 2 条记录
- 页面加载无 JS 控制台错误
- 安装目录不存在 `ssdsentinel.py` / `ssd-sentinel-cli`

---

## 10. 当前截图

当前导航状态（6 个选项卡）：

- `docs/screens/dashboard.png`
- `docs/screens/snapshots-page.png`

![历史快照页面](screens/snapshots-page.png)

---

## 11. 交接清单

- [x] 6 个选项卡：总览 / 表面测试 / 坏道检测 / 历史快照 / 事件 / 设置
- [x] SSD Sentinel 相关页面、API、二进制、文档和测试已移除
- [x] 历史快照和 sashealth 参考告警状态机完整保留
- [x] 当前应用版本 1.10.1
- [x] 45 个 Python 测试通过（Windows 跳过 4 个）
- [x] 当前 UI 无 JS 控制台异常
- [x] 设置页 / 快照页自动快照字段可正常加载
- [x] 没有在测试中执行写盘或修复
- [ ] Codex 优化完成后重新跑测试、构建 1.10.x 包并确认 6 个 tab 和无 SSD 哨兵
