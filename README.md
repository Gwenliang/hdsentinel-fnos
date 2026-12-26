# 硬盘哨兵 for fnOS

[![GitHub](https://img.shields.io/badge/GitHub-Gwenliang%2Fhdsentinel--fnos-181717?logo=github)](https://github.com/Gwenliang/hdsentinel-fnos)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/release/Gwenliang/hdsentinel-fnos)](https://github.com/Gwenliang/hdsentinel-fnos/releases)

把 Windows 上 **Hard Disk Sentinel（硬盘哨兵）** 的核心能力，做成飞牛 NAS 上可直接安装、开机自启的原生应用。

> 原版是 Windows 闭源程序，依赖 Windows 磁盘 IOCTL / 驱动接口。  
> 本应用不是 Wine 套壳，也不包含 Windows 版二进制：监控和 SMART 用 fnOS 的 `smartmontools`，表面测试用 Python 标准库直接访问裸盘；健康度优先调用官方 **HDSentinel Linux console 0.20c** 的 `-solid` 输出，缺失时才退回本应用 SMART 启发式。

## 1.11.5 表面测试与坏道检测

![表面测试页的目标硬盘，模拟数据](docs/screens/v1.11.5/picker-surface.png)

[坏道检测](docs/screens/v1.11.5/picker-badsector.png) · [手机布局](docs/screens/v1.11.5/picker-phone.png) · [深色模式](docs/screens/v1.11.5/picker-dark.png)

两页共用硬盘选择组件。每块盘显示类型图标、容量、设备路径、型号、接口与序列号。蓝框和勾选标记表示当前检测目标，「查看硬盘详情」指向该盘。卡片较多时可以滑动或点左右箭头浏览，点按卡片才切换目标。键盘可用方向键、Home 和 End 移动焦点，按 Enter 或空格选择。

组件与样式分别在 `app/ui/picker.js`、`app/ui/picker.css`。三种本地图标随应用打包。保留原有检测接口和二次确认。1.11.5 已安装到 NAS 运行；以下截图为开发机模拟数据。

## 1.11.4 SCSI 错误计数

![SCSI 错误计数，模拟数据](docs/screens/v1.11.4/scsi.png)

[手机布局](docs/screens/v1.11.4/scsi-mobile.png) · [深色模式](docs/screens/v1.11.4/scsi-dark.png)

单盘详情将已增长缺陷和读取、写入、校验的未校正错误集中显示在顶部。纠错统计用同一张表对齐三个操作方向，窄屏自动交换行列。数据量保留上报的小数位，缺少的读数显示为「—」。下方并列展示启停与加载卸载的累计次数和设计值。数据来源和告警逻辑保持不变。

前端代码见 `app/ui/scsi.js` 与 `app/ui/scsi.css`。本次仅在开发机用模拟数据做浏览器测试并构建安装包，未部署到 NAS。

## 1.11.3 机械硬盘的不安全关机次数

在机械硬盘的「设备信息」中，通电次数下方显示设备明确上报的不安全关机或意外断电累计次数及来源。首次显示后，原有完整报告加载完成时可补充读数。计数优先使用明确的不安全关机字段，其次使用意外断电计数，同类来源不叠加。没有相应读数时显示「未上报」，设备明确返回的零值显示「0 次」。此项不参与健康度计算或告警。

[模拟读数](docs/screens/v1.11.3/shutdown.png) · [仅有磁头回缩计数](docs/screens/v1.11.3/shutdown-reference.png) · [手机端](docs/screens/v1.11.3/shutdown-mobile.png)

`app/ui/shutdown.js` 按设备返回的字段名称识别计数，不单凭 SMART 编号推断。磁头回缩也可能由硬盘保护机制触发，仅作参考。通电、启停和加载卸载次数不用于推算。参见 [Seagate 对紧急卸载事件的说明](https://github.com/Seagate/openSeaChest/wiki/Drive-Health-and-SMART#number-of-high-priority-unload-events) 和 [smartmontools 设备属性库](https://github.com/smartmontools/smartmontools/blob/main/drivedb/drivedb.h)。

## 1.11.2 NVMe 健康日志

温度、已用寿命、可用备用空间和介质错误集中在顶部。其余指标分为读写统计、运行与供电、告警与错误三组。点击「字段说明」可查看中文解释和读写原始计数。未上报项单独收起，零值正常显示。日志缺少温度、通电时间或电源循环时，优先补用同一设备已有的 SMART 读数。

![NVMe 健康日志，使用模拟数据](docs/screens/v1.11.2/nvme.png)

[手机布局](docs/screens/v1.11.2/nvme-mobile.png) · [深色模式](docs/screens/v1.11.2/nvme-dark.png) · [字段说明](docs/screens/v1.11.2/nvme-hints.png) · [缺少部分数据](docs/screens/v1.11.2/nvme-partial.png)

`app/ui/nvme.js` 和 `app/ui/nvme.css` 负责本面板。浏览器测试覆盖完整、缺项、无日志、零值和异常读数，采用本地模拟数据。

## 1.11.1 界面更新

总览默认按状态排列硬盘，支持筛选和卡片切换。桌面列表与卡片可查看 24 小时温度走势，数据来自已有历史采样。单盘详情可导出当前时间范围的 CSV。快照支持展开完整指标，事件可按类型筛选。浏览器只加载本地资源。

![历史快照，模拟数据](docs/screens/v1.11.1/snapshots.png)

快照恢复紧凑表格，默认显示最近 10 条。「仅看变化」筛选带有变化明细的记录，「完整快照」也会列出手动保存的无变化记录。两项筛选均覆盖所有历史。点击记录右侧的查看按钮可按列对比每块盘的指标。无异常表示与上次对比的关键计数未变化，原有问题仍需查看硬盘详情。

[完整指标](docs/screens/v1.11.1/changes.png) · [手机快照](docs/screens/v1.11.1/snapshot-small.png) · [深色快照](docs/screens/v1.11.1/snapshot-dark.png)

![硬盘总览，模拟数据](docs/screens/v1.11.1/dashboard.png)

[深色主题](docs/screens/v1.11.0/dark.png) · [手机总览](docs/screens/v1.11.0/mobile.png) · [单盘详情](docs/screens/v1.11.0/detail.png) · [表面测试](docs/screens/v1.11.0/surface.png) · [坏道检测](docs/screens/v1.11.0/badsector.png) · [历史快照](docs/screens/v1.11.1/snapshots.png) · [告警与事件](docs/screens/v1.11.0/events.png) · [设置](docs/screens/v1.11.0/settings.png)

1.11.1 截图使用模拟数据。当前 Windows 上运行 46 项 Python 测试，42 项通过，4 项 Linux 直接 I/O 测试跳过。Edge 与 WebKit 通过 9 种屏宽的离线测试，覆盖最近 10 条无变化的 13 条记录，以及需加载更早数据的 53 条记录。开发机可运行 `python scripts/smoke_ui.py --channel msedge` 或 `python scripts/smoke_ui.py --webkit` 复查。

本版新增 `app/ui/snapshots.css` 和 `app/ui/trends.js`。总览只为可见的趋势图读取历史，按盘缓存 5 分钟。默认快照页请求最近 32 条，显示前 10 条以外的完整快照时间。切换到历史筛选或展开全部时可按需读取全量记录，此时通过「刷新快照」更新。其他模块说明见 [1.11.0 前端说明](docs/UI-1.11.0.md)。

## 界面截图

截图使用模拟数据，展示当前 6 个顶部选项卡与主要页面。

| 总览 | 单盘详情 |
| --- | --- |
| ![总览](docs/screens/v1.11.1/dashboard.png) | ![单盘详情](docs/screens/v1.11.0/detail.png) |

| 表面测试 | 坏道检测 |
| --- | --- |
| ![表面测试](docs/screens/v1.11.0/surface.png) | ![坏道检测](docs/screens/v1.11.5/picker-badsector.png) |

| 历史快照 | 告警与事件 |
| --- | --- |
| ![历史快照](docs/screens/v1.11.1/snapshots.png) | ![告警与事件](docs/screens/v1.11.0/events.png) |

| 设置 | 深色模式 |
| --- | --- |
| ![设置](docs/screens/v1.11.0/settings.png) | ![深色模式](docs/screens/v1.11.0/dark.png) |

手机端：<img src="docs/screens/v1.11.0/mobile.png" width="260" alt="手机端总览">

<details>
<summary>旧版实机截图与 SMART 字段示例</summary>


| 表面测试（当前 HGST HM-SMR 锁定示例） | 坏道/坏块 检测与修复（B 阶梯） |
| --- | --- |
| ![表面测试](docs/screens/surface-page.png) | ![坏道/坏块 检测](docs/screens/badsector-page.png) |

![LBA 块级读测（128 KiB）](docs/screens/badsector-blockread.png)

![历史快照（参考 sashealth）](docs/screens/snapshots-page.png)

| 健康度来源与算法 | NVMe 字段解释 / smartctl 消息解释 |
| --- | --- |
| ![健康度说明](docs/screens/health-explain.png) | ![NVMe](docs/screens/nvme-smart.png) |

| ATA 属性逐项解释 | 完整报告字段中文导读 |
| --- | --- |
| ![ATA 属性](docs/screens/smart-attributes.png) | ![完整报告导读](docs/screens/report-guide.png) |

| SCSI 错误计数（紧凑版，无说明） | 完整 smartctl -x 原文 |
| --- | --- |
| ![SCSI 错误计数](docs/screens/scsi-compact.png) | ![完整报告](docs/screens/smart-report.png) |

| 破坏性测试口令设置 | 深色模式 |
| --- | --- |
| ![口令设置](docs/screens/settings-password.png) | ![深色模式](docs/screens/dark.png) |

手机端：<img src="docs/screens/mobile.png" width="260" alt="手机端总览">

</details>

---

## 1. 已交付内容

| 路径 | 说明 |
| --- | --- |
| [`dist/hdsentinel-1.11.5.fpk`](dist/hdsentinel-1.11.5.fpk) | fnOS 应用包，应用中心手动安装或 `appcenter-cli install-fpk`；也可从 [GitHub Releases](https://github.com/Gwenliang/hdsentinel-fnos/releases) 下载 |
| [`Dockerfile`](Dockerfile)、[`docker-compose.yml`](docker-compose.yml) | Linux Docker / 非 fnOS 部署 |
| [`docs/DOCKER.md`](docs/DOCKER.md) | Docker 部署、挂载安全、数据迁移与限制 |
| [`dist/SHA256SUMS`](dist/SHA256SUMS) | 应用包 SHA-256 |
| [`app/`](app) | 服务端、Web UI、内置 `smartctl`、官方 `HDSentinel` Linux console |
| [`cmd/`](cmd) | fnOS 生命周期脚本 |
| [`tests/`](tests) | 46 个自动化测试与脱敏 SMART 样本 |
| [`docs/surface-test.md`](docs/surface-test.md) | 表面测试算法、保护逻辑、实测依据 |
| [`docs/snapshots.md`](docs/snapshots.md) | 历史快照、故障分级、sashealth 参考告警状态机 |
| [`docs/UI-1.11.0.md`](docs/UI-1.11.0.md) | 1.11.0 前端结构、交互与验证范围 |
| [`scripts/smoke_ui.py`](scripts/smoke_ui.py) | 可选的离线浏览器回归测试 |
| [`docs/UI-HANDOFF.md`](docs/UI-HANDOFF.md) | 1.10.1 原始交接记录，包含路由、API 和安全约束 |
| [`scripts/build_fpk.py`](scripts/build_fpk.py) | 可复现的 `.fpk` 打包脚本 |

**1.11.5 已在本地构建并安装到 NAS 运行；以下地址和早期实机记录仍可用于环境参考。**

```
http://<NAS_IP>:18766/
```

本机实际验证地址：`http://<NAS_IP>:18766/`。页面可直接打开，**没有 HTTP Basic 登录框**。

## Docker / 非 fnOS 部署

普通 Linux 主机也可以直接运行 Docker 版，不需要飞牛系统。已发布镜像到 GitHub Container Registry：

```bash
docker compose pull
docker compose up -d
```

也可以不拉镜像，直接从源码构建：

```bash
docker compose up -d --build
```

打开 `http://<NAS_IP>:18766/`。数据保存在当前目录的 `data/` 下。镜像地址：`ghcr.io/gwenliang/hdsentinel-fnos:1.11.5`。

Docker 需要：

- `linux/amd64`
- `privileged: true`（直接访问裸盘执行 SMART / 表面测试 / 坏道检测）
- 挂载 `/dev`、`/sys`、`/run/udev`
- 挂载宿主 `/proc/1/mountinfo`，让容器保留“哪些盘已挂载”的安全判断

完整参数、直接 `docker run` 命令、数据迁移和限制见 [docs/DOCKER.md](docs/DOCKER.md)。

---

## 2. 功能

### 监控、健康度与 SMART

- **自动发现**：`lsblk` + `smartctl --scan`；支持 SATA、SAS、NVMe。
- **健康度来源**：
  - **主值**：官方 `HDSentinel Linux console 0.20c` 的 `-solid` 健康度（应用内置 `app/bin/HDSentinel`，每 5 分钟刷新一次）；
  - **回退**：官方 console 不支持此盘时，使用本应用基于 SMART 的启发式；
  - 详情页显示来源、本应用估算对照和“健康度怎么算？”折叠说明；
  - 这不是 HDSentinel Windows GUI 的厂商私有算法，而是官方 Linux console 的结果；若它给不出值才回退。
- **全部 SMART**：
  - ATA：全部属性 ID、名称、当前/最差/阈值/原始值、类型、失败状态；
  - NVMe：SMART / Health Information、Error Information Log、Self-Test Log、Namespaces；
  - SCSI：读/写/校验纠错计数、未校正错误、已增长缺陷列表、启动/停止与加载周期；
  - 设备信息：逻辑/物理扇区、接口速率、TRIM、ATA/SATA 版本、WWN、固件、序列号、容量、转速等；
  - **完整 `smartctl -x` 报告**：页面内读取、下载 TXT；
  - **原始 JSON**：最近一次 `smartctl -a -j` 的完整 JSON。
- **完整报告字段中文导读**：对 `smartctl -x` 原始正文逐字段解析，显示原文字段、本次值和中文含义（Vendor、Product、User Capacity、Logical block size、SMART Health Status、Current Drive Temperature 等；SAS/ATA/NVMe 常见字段均覆盖）。这是“完整 SMART 信息”原文的导读，不是 SCSI 错误计数面板。
- **字段中文解释**：
  - ATA 每一行属性名下方有中文含义；
  - NVMe 16 个健康字段逐项解释；
  - 在设备信息卡勾选「显示说明」可查看逐项解释。
  - 原始 NVMe 日志和完整报告旁有字段阅读说明；
  - **SCSI 错误计数 / 缺陷 / 启停周期面板不显示说明文字**，只保留标题、项目名和数值，保持紧凑。
- **smartctl 消息解释**：例如 WDC SN530 的 `Read Self-test Log failed: Invalid Field in Command (0x4002)`，页面会解释为“NVMe 自检日志页面读取被固件拒绝，不是盘体损坏，只影响自检历史显示”。
- **历史曲线**：24 小时 / 7 天 / 30 天，CSV 导出。
- **SMART 自检**：短/长自检、中止、预计时间、历史结果。
- **告警**：状态变化、温度、自检失败、硬盘移除；PushPlus / Webhook。参考 sashealth 增加故障计数状态机：首次基线不推送、同一故障不重复、计数恶化重推、恢复补发，发送失败按退避持续重试。
- **历史快照**：手动 + 后台自动（关闭 / 6h / 12h / 24h / 3 天 / 7 天）。自动快照在关键计数无变化时只记一条「无异常」；有变化逐盘列出增量。记录缺陷、不可纠正、重读/重写、重分配、待映射、NVMe 介质错误和健康度；默认保留 180 天 / 最多 500 份完整快照。详情见 [`docs/snapshots.md`](docs/snapshots.md)。
- **休眠友好**：默认 `smartctl -n standby`。注意：官方 HDSentinel console 每 5 分钟读取健康度时可能访问磁盘；需要严格休眠时请知悉这一行为。
- **fnOS 集成**：应用中心图标、systemd 托管、开机自启。
- **命令行**：`hds-sentinel` 查看表格、JSON、事件与刷新。

### 表面测试

按 HDSentinel 的 **10000 块表面图**思路直接访问裸盘。表面测试已从硬盘详情页独立出来：顶部导航新增 **“表面测试”选项卡**，页面上方是各硬盘卡片（设备/容量/型号），点击切换目标；下方显示该盘的表面测试面板。硬盘详情页只保留监控、SMART、自检、报告和 SCSI 错误计数。

| 模式 | 行为 | 数据 | 权限 |
| --- | --- | --- | --- |
| **只读测试** | 逐块读取并检查可访问性 | 不写入 | 不需要口令；已挂载盘也可运行（会占用磁盘） |
| **读 + 写回 + 读** | 读原始数据 → 写回 → 再读回比对 | 正常情况下保留数据；中断/坏道可能损坏 | 需要破坏性测试口令；只允许未使用整盘 |
| **写 + 读（破坏性）** | 写入图案 → 同步 → 读回比对 | **永久销毁整盘数据与分区表** | 需要破坏性测试口令；只允许未使用整盘 |
| **磁盘修复** | 逐块读取；遇到不可读的 4K 扇区时写入 0 → fdatasync → 回读验证 | 被修复扇区的数据丢失；其他扇区不改写 | 需要破坏性测试口令；只允许未使用整盘；API `REPAIR` |
| **快速修复** | 只处理上次表面测试记录的坏块（状态 3），同样对不可读的 4K 扇区写 0 修复 | 被修复扇区的数据丢失 | 需要破坏性测试口令；上次测试没有坏块时不可用 |

- 10000 块对应整盘数据区（0.01% / 块）；**起始/结束块默认自动填 `0–9999`**，清空后会自动恢复；提供“全盘”按钮。
- 每个盘独立计算扇区合计和区块大小：  
  - 示例 14 TB 盘：`扇区合计 27,344,764,928`，`区块大小 2,734,476 扇区（约 1335.19 MB）`；  
  - 476 GB 盘：`扇区合计 1,000,215,216`，`区块大小 100,024 扇区（约 48.84 MB）`，与 HDSentinel 界面数字一致。
- **大表面图**：桌面端 924×924，100×100 格；每格 9px + 1px 间隙，按设备像素比渲染，避免缩放产生摩尔纹/“格子重合”。支持鼠标悬停查看“区块 / 扇区范围 / MB / 状态”；**蓝色格 = 当前正在测试的块**。
- 最后一行未满 = 已完成块数尚未达到 100 的倍数；这是测试进行中的正常进度，不是格子错误。面板里同时显示“正在测试 / 良好 / …”的状态计数。
- 右侧信息面板：扇区合计、区块合计、区块大小、状态计数（正在测试 / 良好 / 重试后正常 / 损坏 / 中止未完成 / 未测试）、遍数、已测块数、时间、预计剩余。
- 顺序：顺序、逆序、随机、蝶形（首尾交替）。
- 写入图案：全 0、全 1、块编号 + 块内偏移、随机数据。
- 进度、速度、预计剩余时间、最高温度、错误/修复/坏块统计。
- **修复模式的边界**：只对“读取失败”的 4K 扇区写入全 0；不会对整块/整盘做修复写入。被修复扇区原数据无法恢复。快速修复只取上次测试的坏块，不做全盘扫描；没有坏块时按钮禁用。
- 支持中止；**不会自动续跑**；结果写入 SQLite，生成事件。

> 写/修复测试不是原版 Windows 程序的包装，也不使用原版 Windows 引擎；本应用自己实现裸盘读、写、同步、回读校验和坏扇区写 0 修复。算法与保护逻辑详见 [`docs/surface-test.md`](docs/surface-test.md)。

### 破坏性测试口令（重要变化）

- **进入页面、监控、历史、只读测试都不需要口令**；页面不会弹出 HTTP Basic 登录框。
- 只有 `write` / `refresh` 表面测试需要口令。开始前弹出窗口，要求：
  1. 输入破坏性测试口令；
  2. 勾选“我确认该盘数据会被破坏/可能损坏”。
- 旧版本的“访问密码”如果已设置，升级时自动迁移为“破坏性测试口令”，不需要重新设置；若旧版本没有密码，则到“设置 → 破坏性测试口令”设置一次。
- 存储键从旧 `auth_password` 迁移为 `destructive_password`；页面访问不再使用 Basic Auth。
- 该口令是**误操作保护**，不是多用户权限系统；能访问页面的用户仍然可以看到监控和只读测试结果。

### 与 Windows 原版的功能边界

| 能力 | 本应用 |
| --- | --- |
| 硬盘发现、SMART、温度、全部属性/日志 | ✅ |
| 完整 `smartctl -x` 报告、原始 JSON | ✅ |
| 结构化 SMART 字段 + 完整报告原文导读 | ✅ |
| 短/长 SMART 自检与中止 | ✅ |
| 只读 / 写回 / 写+读 / 磁盘修复 / 快速修复 表面测试 | ✅ |
| 历史曲线、CSV | ✅ |
| 状态/温度/自检/表面测试告警 | ✅ PushPlus / Webhook |
| 应用中心图标、开机自启、命令行 | ✅ |
| 写盘表面测试（会销毁数据） | ✅ 破坏性测试口令 + 未使用整盘 + 弹窗勾选 |
| 健康度 | ✅ 优先官方 HDSentinel Linux console，缺失回退本应用启发式 |
| Reinitialize disk surface 多遍模式 | ❌ 未单独实现；可用写+读测试覆盖核心扫描 |
| 实时性能曲线 / Windows 磁盘休眠控制 | ❌ 不在本版范围 |
| 邮件通知 / SMTP | ❌ 当前用 PushPlus / Webhook |
| 厂商私有 Windows GUI 算法 | ⚠️ 主值来自官方 Linux console；不是 Windows GUI 的私有算法 |

---

## 3. 官方 Hard Disk Sentinel Linux 版对照

官方页面：<https://www.hdsentinel.com/hard_disk_sentinel_linux.php>

本应用内置并实际运行了：

```
Hard Disk Sentinel for LINUX console 0.20c-x64.10851 (c) 2024
```

- `-solid` 显示本机 5 块盘，健康度均为 100；1.11.5 仍把它作为健康度主来源。
- 官方 Linux 控制台的 `-h` 只列出监控、报告、声学管理和设备筛选；**没有任何表面测试参数**。
- 因此表面测试只能以 Windows 原版行为为参考、在本应用内独立实现；本应用没有伪造或包装一个“官方写测试”。
- 官方页面的功能列表也只有检测、报告、声学设置等，没有表面测试。

输出样例（只保留结构）：

```
/dev/nvme0 33 100   253 WDC_PC_SN530...
/dev/sda   29 100 11349 TOSHIBA_MG06SCA600E...
/dev/sdb   32 100    -1 HGST____HSH721414AL42M0...
/dev/sdc   40 100   278 Great_Wall_GW600_256GB...
```

---

## 4. 安装

### 方式 A：fnOS 应用中心（推荐）

1. fnOS → **应用中心**。
2. **手动安装**。
3. 选择 [`dist/hdsentinel-1.11.5.fpk`](dist/hdsentinel-1.11.5.fpk)。
4. 安装完成后打开 `http://<NAS_IP>:18766/`。

### 方式 B：SSH

```bash
sudo /usr/local/bin/appcenter-cli install-fpk /tmp/hdsentinel-1.11.5.fpk -v 1
sudo /usr/local/bin/appcenter-cli start hdsentinel
```

`-v 1` 表示安装到 `/vol1`；用 `appcenter-cli default-volume` 查看卷索引。

### 前置条件

- fnOS x86_64，Python 3.11。
- smartmontools（系统预装或内置 smartctl 7.4 兜底）。
- 应用以 root 运行；端口 `18766` 未被占用。
- 内置官方 `HDSentinel` Linux console（x86_64，0.20c）。

---

## 5. 表面测试怎么用

### 当前这台 NAS 的磁盘状态

| 磁盘 | 用途 | 写/刷新/修复测试 |
| --- | --- | --- |
| `/dev/sda` HGST 14 TB | **host-managed SMR（分区带）**；未挂载 | ❌ 锁定；只读检测/只读表面测试可用 |
| `/dev/sdb` Great Wall 256 GB | `/`、`/boot/efi`、`/vol1`（当前系统盘） | ❌ 已锁定 |
| `/dev/sdc` WDC WD20EFPX 2 TB | `/vol00/WDC...` 挂载 | ❌ 已锁定 |
| `/dev/sdd` TOSHIBA 6 TB | `/vol2` 的 RAID 成员 | ❌ 已锁定 |
| `/dev/nvme0n1` WDC 256 GB | `/vol00/...` 挂载 | ❌ 已锁定 |

写/刷新/修复测试面板会列出锁定原因（挂载点、RAID/LVM/加密映射、系统盘、host-managed SMR）。  
**当前这台 NAS 的 5 块盘全部不可写；HGST 14TB 只能只读检测，禁止写 0 修复。** 设备名会随重启变化，功能按稳定盘 ID 选择。

### 在可写整盘上执行写 + 读测试

当前机器没有可写盘；以下流程以以后接入的一块未挂载、未参与 RAID/LVM、非 zoned 的整盘为例：

1. 打开“设置”→“破坏性测试口令”。  
   如果已设置（从旧访问密码迁移），直接留空；没有则设置一次。
2. 打开顶部 **“表面测试”** 选项卡，在硬盘卡片中点击目标盘（例如 `/dev/sdX`）。
3. 确认表面测试面板显示“可以执行写/刷新/修复测试”。
4. 测试模式选 **“写 + 读（破坏性擦除）”**。
5. 起始块/结束块默认 `0–9999`；测试整盘就保持默认。
6. 点击“开始写+读测试”。
7. 弹窗输入**破坏性测试口令**，勾选确认，点击“输入口令并开始擦除”。
8. 测试过程中可中止，当前块完成后停止。

> **写测试会永久销毁目标盘上的全部数据和分区表，不能撤销。**  
> 测试结束后磁盘是未分区/未格式化状态，需要重新分区、格式化才能在 fnOS 中使用。
>
> 大容量整盘写+读可能持续十几小时甚至更久；`fdatasync` 会强制把写入落到介质后再回读校验，因此比单纯顺序写慢。

### 只读测试

不需要口令，不写入数据，可在已挂载盘上运行。适合快速验证读能力；会明显增加磁盘负载，业务高峰慎用。

### 读 + 写回 + 读

在未挂载整盘上读取原始数据、写回、再读回比对。正常情况下保留原数据，但中途断电、死机或遇到坏道仍可能损坏数据；需要破坏性测试口令并勾选确认。

### 磁盘修复（读取 + 扇区修复）

对应 HDSentinel 的“磁盘修复 (read test with sector repair)”：

- 逐块读取；正常扇区不改写。
- 某个 4K 扇区读取失败后，向该扇区写入全 0 → `fdatasync` → 回读校验。
- 回读成功：计入“重试/修复”，该块标为“重试后正常”（状态 2）。
- 回读仍失败：该块标为“损坏”（状态 3），错误写入日志。
- 被写入的坏扇区原数据无法恢复；其他未失败扇区不改写。
- 需要破坏性测试口令、未挂载整盘、弹窗确认；API `confirm=REPAIR`。当前机器没有可写盘，修复按钮在 HGST（HM-SMR）上保持禁用。

### 快速修复

对应 HDSentinel 的“快速修复 (有针对性地修复有问题的扇区)”：

- 不扫描整盘；只处理**上一次表面测试记录中状态为 3 的坏块**。
- 对坏块内的不可读 4K 扇区执行同样的写 0 + 回读修复。
- 上次记录没有坏块时，界面“开始快速修复”按钮禁用并提示原因；API 也会返回 400。
- 同样需要破坏性测试口令、未挂载整盘、弹窗确认；`confirm=REPAIR`。

---

## 5.1 坏道/坏块 检测与修复（DiskGenius 风格）

顶部导航现在是 **总览 / 表面测试 / 坏道检测 / 历史快照 / 事件 / 设置**（设备名会随重启变化，按稳定盘 ID 区分）。  
坏道检测是独立页面，实现参考 `diskgenius-badsector/REPORT.md` 的 DiskGenius 坏道检测机制；算法说明见 [`docs/badsector.md`](docs/badsector.md)。

### 检测

- 按 **柱面整块读取**：`255 磁头 × 63 扇区/道 × 512 字节 = 8,225,280 字节/柱面`。
- 范围单位：柱面 / 扇区 / 容量(MB)；扇区与容量范围按覆盖的整柱面扫描。
- 默认超时 `3000 ms`；可勾选“报告准确扇区号（速度较慢）”；默认勾选“检测时阻止系统睡眠”。
- **七档边界按设备基准 B 生成**：优秀 `B/5` / 良好 `B` / 正常 `2B` / 一般 `3B` / 欠佳 `4B` / 严重 `6B`；损坏只由读错误或超时产生；成功但慢于 `6B` 的读仍归“严重”。
- 默认 B：NVMe 80、SAS HDD 345、USB HDD 480、USB 闪存 1047、ATA SSD 80；页面“基准 B（ms）”可以手动校准。B 的生成规则原版未公开，这些是样本默认值。
- 慢磁道阈值默认 `4B`；检测时记录达到该阈值的正常柱面，修复勾选“修复时包括慢磁道”时可用。
- 每柱面显示：柱面号、起始 LBA、扇区数、耗时、级别；勾选准确扇区号时，损坏柱面按 512B 复核并记录坏扇区数。
- 检测使用 `POSIX_FADV_RANDOM`，扫描范围/每柱面读后 `DONTNEED`；准确扇区号复核前再次丢弃该柱面缓存，避免把页缓存命中当盘面耗时。
- 检测结果持久化到 SQLite；页面显示七档计数、速度、进度、当前柱面和异常柱面表。旧版（1.6.0）结果会标注“旧版占位阈值”，不当作校准结果。
- 检测只读，不需要访问密码；已挂载盘也可以检测（但会大量占用 I/O）。
- “保存报表”下载文本报告；“复位”清空当前检测结果。

### 修复

- 目标：最近一次校准检测结果中的损坏柱面；勾选“修复时包括慢磁道”时，还包含检测时记录中达到慢磁道阈值的正常柱面。
- 对每个目标柱面：写全 0 → `fdatasync`/`fsync` → `DONTNEED` 丢弃页缓存 → 回读验证全 0。
- 需要破坏性测试口令、未挂载整盘、弹窗确认；API `confirm=ZERO`。
- **host-managed SMR（分区带）盘禁止修复**：前部 conventional 区随机写会真的落盘，后部顺序区会 EIO；表面测试的写/刷新/修复同样锁定，只读测试可用。
- 警告：会把目标柱面（以及附近数据）清零，可能破坏分区表；不是数据恢复手段。
- 必须先检测；没有检测结果时“尝试修复”按钮禁用。
- 目前不实现 DiskGenius 的“重新初始化磁盘表面”多遍模式。

### Linux 实现差异

- 检测使用缓冲 I/O + `POSIX_FADV_RANDOM` + `DONTNEED`；8,225,280 字节柱面不对齐 4096，Linux `O_DIRECT` 不适用。耗时口径仍可能与 Windows DiskGenius 有差异。
- 超时时间用于耗时分级；Linux 同步读无法真正中断卡死的 I/O（界面有提示）。停止命令等待当前柱面完成。
- 慢磁道阈值在**检测时**记录；修复时使用检测记录中达到阈值的慢磁道。
- “准确扇区号”只影响损坏柱面的 512B 扇区级复核与报告，修复仍按柱面清零。
- `systemd-inhibit` 使用 `--what=idle:sleep`；检测和修复阶段都会启动。
- 异常详情只保存异常（损坏/达到慢阈值）的柱面，最多 5000 条；页面最多显示 200 条，报告下载完整结果。

### LBA 块级读测（第二模式）

页面顶部模式切换：`DiskGenius 柱面` / `LBA 块读（128 KiB）`。该模式是只读辅助测试，不用于 B 阶梯校准，也不做修复。

- **块大小**：131072 B（128 KiB），逻辑扇区 512 B。
- **全盘默认**：新测试的 LBA 范围始终默认整盘 `0–total_sectors-1`，另提供“全盘”按钮；页面底部会保留并标注“上次结果范围”，不会把上次的小范围自动当作新测试范围。
- **六档延迟**：`<3 / <10 / <50 / <150 / <500 / >=500 ms`。
- **错误计数**：`ERR`（I/O 错误）/`TIME`（超过超时时间）能可靠记录；`UNC/IDNF/ABRT/AMNF` 需要 SG_IO/ATA sense，当前显示 0，未解码。
- **进度**：当前 LBA、总 LBA、块数、读数速度、ETA、已读/总量。
- **异常块**：ERR / TIME / >=500ms 的 LBA、字节数、耗时、类型/档位。
- **只读**：不需要口令，不会尝试修复；与 DiskGenius 柱面任务互斥启动。
- HM-SMR（当前 `/dev/sdc` HGST）也可做只读块读。
- 持久化在 `blockread_scans`；支持保存报表、复位。
- API：`GET /api/blockread/status?disk=<id>`、`POST /api/blockread/start|stop|clear`、`GET /api/blockread/report?disk=<id>`。

## 6. 健康度、SMART 消息与字段解释

### 健康度依据

1. **主值**：`HDSentinel -solid` 输出的健康度百分比。它由官方 Linux console 自己计算。
2. **回退**：官方没有该盘输出时，本应用使用启发式：SMART 综合状态、重映射/待映射/离线不可校正/已报告不可校正/CRC/命令超时、when_failed、SSD 寿命、NVMe 介质错误/备用空间/寿命/严重警告、SAS 增长缺陷/未校正错误。温度越线会改变告警状态，但不直接扣健康分。
3. **不是**：HDSentinel Windows GUI 的厂商私有算法。详情页会写清楚来源；如果官方 Linux console 给出值，主值显示官方结果，本应用估算作为对照。

### WDC PC SN530 的 smartctl 消息

截图里的：

```
Read Self-test Log failed: Invalid Field in Command (0x4002)
```

含义：读取 NVMe Self-Test Log 时，SSD 固件返回 NVMe 状态 `0x02 Invalid Field in Command`（完整 16 位码 `0x4002`）。常见原因是该固件没有实现或拒绝返回自检日志页面。  
**这不是盘体损坏信号**，也不影响 NVMe 健康日志、温度、已用寿命、介质错误等 SMART 数据读取；只是读不到 NVMe 自检历史记录。本应用在 1.3.0 起就把它显示在消息下面。

### 字段解释

- ATA 属性：每条属性名下方显示中文含义（160–169 等 Unknown_Attribute 也明确标注为厂商自定义/未识别）。
- NVMe：16 个健康字段逐项解释，原始 Error Log / Self-Test Log / Namespaces 旁有字段说明。
- SCSI：纠错计数、缺陷、启动/停止周期逐项解释。
- 设备信息：温度/容量/接口/介质/通电/序列号/固件/WWN/扇区等逐项解释。
- 完整 `smartctl -x` 报告：英文原始字段可按上方中文说明阅读；`smartctl` 返回码非 0 时显示“部分命令未接受，见下方消息”。

---

## 7. 运维

| 项目 | 路径 |
| --- | --- |
| 程序目录 | `/vol1/@appcenter/hdsentinel` |
| 数据目录 | `/vol1/@appdata/hdsentinel` |
| 设置 | `/vol1/@appdata/hdsentinel/settings.json`（600） |
| 数据库 | `/vol1/@appdata/hdsentinel/hdsentinel.db` |
| 日志 | `/vol1/@appdata/hdsentinel/hdsentinel.log` |
| systemd | `/etc/systemd/system/hdsentinel.service` |
| 命令行 | `/usr/local/bin/hds-sentinel` |

```bash
appcenter-cli status hdsentinel
systemctl status hdsentinel --no-pager
journalctl -u hdsentinel -n 100 --no-pager
tail -f /vol1/@appdata/hdsentinel/hdsentinel.log

hds-sentinel
hds-sentinel --json
hds-sentinel --events 20
hds-sentinel --refresh
```

- 卸载时**不要勾选“删除应用数据”**；重装后历史和配置保留。
- `install-fpk` 对已安装版本会提示 `is installed`。升级时先卸载（保留数据）再安装新版；本机 `1.0.1 → 1.2.0 → 1.3.0 → 1.3.1 → 1.3.2 → 1.4.0 → 1.5.0 → 1.6.0 → 1.7.0 → 1.8.0 → 1.9.0 → 1.10.0 → 1.10.1 → 1.11.3 → 1.11.5` 都按此流程，历史采样和口令保留。
- 忘记破坏性测试口令：root 可编辑 `settings.json` 清空 `destructive_password`，或到页面“设置”清除后重新设置；这会同时让写/刷新/修复测试先锁定。

---

## 8. 技术实现

```
fnOS 应用中心
  └─ hdsentinel.service (systemd, root)
      └─ app/server/app.py :18766
          ├─ Monitor：smartctl -a -j -n standby → 解析 → 官方 HDSentinel -solid 健康度 → SQLite
          ├─ SurfaceTester：O_DIRECT + preadv/pwritev + fdatasync → 10000 块表面图
          ├─ Notifier：PushPlus / Webhook
          └─ UI：静态单页 + 独立“表面测试”选项卡 + 924×924 整数像素 Canvas + SVG 曲线
```

- 仅 Python 标准库；`smartctl` 和 `HDSentinel` 通过参数数组调用，不经过 shell。
- 表面测试只接受白名单模式、图案、顺序；写/刷新/修复额外校验破坏性口令、确认字段、`lsblk` 占用、sysfs holders、RAID/LVM/加密映射、挂载点。
- 表面测试默认 `O_DIRECT`，写入后 `fdatasync`，再直接读回比对；不支持 direct I/O 时回退并标记“缓冲 I/O”。
- 表面图每格对应 10000 块中的一块；真实块边界按 4096 对齐；UI 展示的是按盘容量计算的扇区合计/名义区块大小。
- 前端无 React/Vue、无 CDN、无外部字体。

### API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/health` | 健康检查 |
| GET | `/api/overview` | 总览、磁盘、设置、系统信息 |
| GET | `/api/disk/<id>` | 硬盘完整详情（含 raw JSON、扩展字段、health_source） |
| GET | `/api/disk/<id>/report?xall=1` | 完整 `smartctl -x` 报告；`download=1` 下载 TXT |
| GET | `/api/history/<id>?hours=24` | 历史采样 |
| GET | `/api/events?limit=100` | 事件列表 |
| GET | `/api/surface/status?disk=<id>` | 表面测试状态、占用检查、口令状态、历史 |
| POST | `/api/surface/start` | `{disk,mode,pattern,order,start_block,end_block,confirm,password}` |
| POST | `/api/surface/abort` | 中止当前表面测试 |
| GET | `/api/badsector/status?disk=<id>` | 坏道检测/修复状态、几何参数、占用与口令状态 |
| POST | `/api/badsector/start` | `{disk,unit,start,end,timeout_ms,accurate,prevent_sleep,slow_threshold_ms,b_ms}`，只读检测；`b_ms` 省略时按设备类别取默认，`slow_threshold_ms=0` 默认 4B |
| POST | `/api/badsector/stop` | 停止当前坏道检测/修复（等待当前柱面完成） |
| POST | `/api/badsector/repair` | `{disk,include_slow,password,confirm:"ZERO"}` |
| POST | `/api/badsector/clear` | 清空该盘坏道检测结果 |
| GET | `/api/badsector/report?disk=<id>` | 下载最近检测报表；`format=json` 返回 JSON |
| GET | `/api/blockread/status?disk=<id>` | LBA 块读状态/几何（512B LBA、128 KiB 块） |
| POST | `/api/blockread/start` | `{disk,start_lba,end_lba,timeout_ms}`，只读，无需口令 |
| POST | `/api/blockread/stop` | 停止块级读测 |
| POST | `/api/blockread/clear` | 清空该盘块级读测结果 |
| GET | `/api/blockread/report?disk=<id>` | 下载 LBA 块读报表；`format=json` 返回 JSON |
| GET | `/api/snapshots[?limit=10&all=1]` | 历史快照列表、总数、自动间隔与保留策略 |
| POST | `/api/snapshot` | 手动创建完整快照（不受自动间隔限制） |
| GET | `/api/settings` | 脱敏设置（含 `snapshot_auto_hours` / `snapshot_keep_days` / `snapshot_keep_max`） |
| POST | `/api/settings` | 保存设置；`destructive_password` 设置/更换，`clear_destructive_password` 清除 |
| POST | `/api/scan` | 立即扫描 SMART |
| POST | `/api/selftest` | `{disk,action:"short|long|abort"}` |
| POST | `/api/test_notify` | 发送测试通知 |
| GET | `/api/export.csv?disk=<id>&hours=720` | 导出 CSV |

- 写/刷新/修复 API：必须同时满足 `password` 正确、`confirm` 为 `ERASE`/`REFRESH`/`REPAIR`、磁盘可用；否则返回 403/409。
- 坏道检测 API：只读，不需要口令；坏道修复 API 需要 `password` 正确、`confirm=ZERO`、磁盘未使用；否则返回 403/409。
- 只读 API：不需要 `password`。
- 页面和所有只读接口不再返回 HTTP Basic 401。

---

## 9. 实测记录（2026-12-16，飞牛 NAS）

- **应用**：`hdsentinel` / `硬盘哨兵` / `1.11.5` / `running`；`systemctl active`（页面地址仍为 `http://<NAS_IP>:18766/`）。
- **页面访问**：`GET /` → HTTP 200，无 `WWW-Authenticate`；无需登录。
- **只读测试**：`POST /api/surface/start` 只读模式不传口令 → HTTP 200；sdb block 0–0 约 1.4GB 完成，错误 0，最高 33°C，约 77.8 MB/s；表面图 block 0 正常。
- **破坏性口令**：旧访问密码迁移为 `destructive_password`；`write_allowed=true`；无口令/错口令写/修复测试返回 403；页面不登录。
- **写/修复测试保护**：未设置口令时 403；设置后写/修复测试可用；对已挂载/RAID 的 `/dev/sda` 返回 409；不执行真实写/修复测试。
- **表面测试独立页面**：`#/surface` 顶部 4 个硬盘卡片可切换（NVMe/sda/sdb/sdc），切换 sdb 后标题、容量、表面测试状态同步；硬盘详情页 `#viewDisk` 内已无表面测试面板（全局 DOM 里只有隐藏的 `#viewSurface` 页面保留面板）。
- **SCSI 错误计数**：`#viewDisk` 的 SCSI 面板 `.kv-desc` 数量为 0，只显示项目名和数值；完整报告的字段导读仍保留在 FULL SMART 面板。
- **表面图**：桌面 924×924，canvas 924×924（按 DPR 适配）；每格 9px + 1px 间隙；sdb 扇区合计 `27,344,764,928`，区块大小 `2,734,476 扇区（≈1335.19 MB）`；输入默认 `0–9999`；悬停显示区块/扇区/MB。并发测试中 `current_block=0` 时蓝色当前块计数为 1；测试完成后恢复为最新结果。
- **进度中 vs 完成**：NVMe 256GB 全盘只读测试（0–9999）完成后界面为 `已完成`、`10,000 / 10,000` 良好、`未测试 0`、整图全绿；测试进行中时最后一行不满 100 格是已完成块数未满 100 的倍数，不是格子错误。
- **健康度**：5 块盘 `health_source=hdsentinel`，主值 100，本应用估算 100；系统信息显示官方 HDSentinel Linux console 版本。
- **SMART 解释**：NVMe 16 个字段有中文说明；ATA 29 条属性各有说明；设备信息 14 个字段有说明；NVMe 自检日志报错有中文解释。
- **完整报告导读**：sdb 的 `smartctl -x` 正文识别出 35 个标准字段，NVMe 识别 36 个；导读表逐行显示原文字段、本次值和中文含义。表面测试进行中/完成后状态切换无 JS 控制台错误。
- **完整 SMART**：sdc `smartctl -x` 报告约 9,933 字符；页面无 JS 控制台错误。
- **自动化测试**：45 个通过（Windows 跳过 4 个 Linux 直接 I/O 用例）；Linux 上 6 个 surface、4 个 badsector、3 个 blockread、新增快照/告警测试全部通过。
- **1.10.0 历史快照**：顶部新增“历史快照”选项卡；首次启动自动创建 5 盘完整快照，`GET /api/snapshots` 返回 5 盘、总数为 1，自动间隔 6h、保留 180 天/500 份。手动 `POST /api/snapshot` 成功创建第 2 份完整快照；`fault_alert_inited=1` 基线已写入，初始 `alert_state` 为空。页面无 JS 控制台错误。
- **1.10.1 移除 SSD 哨兵**：删除 SSD Sentinel sidecar 集成、`SSD 哨兵` 选项卡、`/api/ssdsentinel/status`、`ssdsentinel.py`、`ssd-sentinel-cli` 二进制与许可证文件；保留历史快照与参考告警机制。顶部导航回到 6 个选项卡。
- **1.7.0 校准**：B 阶梯写入实现；HGST 14TB（当前 `/dev/sdc`，host-managed SMR）单柱面只读检测：`completed/detect`，B=345、慢阈值=1380、优秀=1、损坏=0；`/api/badsector/repair` 即使口令正确也返回 409（HM-SMR 锁定）。未执行写入/修复。
- **1.7.0 缓存处理**：检测 fd `POSIX_FADV_RANDOM`，范围与每柱面读后 `DONTNEED`；修复回读前 `DONTNEED`；`systemd-inhibit` 使用 `idle:sleep`。
- **1.7.0 保护**：`/dev/sdc` 的 surface usage 也返回 host-managed SMR 锁定原因；只读检测/只读表面测试仍可执行。
- **1.8.0 LBA 块读**：HGST `/dev/sdc` LBA 0–2047（1 MiB，8 × 128 KiB 块）只读测试：8 块完成，`<3ms=7`、`<50ms=1`、ERR=0、TIME=0；未写入。
- **1.8.0 页面**：坏道检测页新增“LBA 块读（128 KiB）”模式标签、六档延迟、ERR/TIME/UNC/IDNF/ABRT/AMNF、速度/ETA、LBA 范围、异常块、保存报表/复位；与 DiskGenius 柱面模式互斥启动；无 JS 错误。
- **官方 Linux console 0.20c**：`-h` 无表面测试参数；`-solid` 当前 5 块盘健康度 100。
- **安装/升级**：`1.0.1 → 1.2.0 → 1.3.0 → 1.3.1 → 1.3.2 → 1.4.0 → 1.5.0 → 1.6.0 → 1.7.0 → 1.8.0 → 1.9.0 → 1.10.0 → 1.10.1 → 1.11.3 → 1.11.5`，卸载安装流程，数据目录保留。
- **1.11.5**：安装 Codex 优化版（表面测试/坏道检测的硬盘选择器、SCSI 面板模块化）；当前 20 条历史快照保留，6 个顶部标签正常，全部页面无 JS 控制台错误，HDD 详情与不安全关机字段正常。服务端测试 45 项（41 通过，4 项 Windows 跳过）。
- **Docker（非 fnOS）**：新增 `Dockerfile`、`docker-compose.yml`、`docs/DOCKER.md`。在 fnOS Docker 28.5.2 上用 `debian:bookworm-slim` 构建并启动；5 块盘全部识别，`/api/health` 返回 `1.11.5`，healthcheck 为 `healthy`；通过挂载宿主 `/proc/1/mountinfo` 并合并到 lsblk，已挂载/RAID/SMR 盘的写测试保护仍生效。服务端测试 46 项（42 通过，4 项 Windows 跳过）。
- **1.11.3**：安装 Codex 优化版 UI（拆分模块、总览/快照/事件/设置重构），已安装运行；提取包内服务端代码运行 45 项测试通过（4 项 Windows 跳过）；6 个顶部标签、历史快照 14 条记录、HDD 详情「不安全关机次数（未上报）」均实测正常，无 JS 控制台错误。

---

## 10. 已知限制

1. 写/刷新/修复测试不能对已挂载盘执行；本应用不会自动卸载卷。系统盘（`/`、`/boot/efi`、`/vol1` 所在盘）会被锁定。host-managed SMR（分区带）盘也锁定写/修复（只读检测/只读表面测试可用）。
2. 写测试后磁盘没有分区/文件系统，应用不会自动格式化。
3. 中止只发生在当前块/当前 I/O 之后；磁盘严重卡死时无法保证立即停止。
4. 不会自动续跑；中断、断电或服务重启后不能从中间块继续。
5. 没有实现 Reinitialize disk surface 的多遍特殊流程；需要多遍可重复执行，会多次擦除。
6. 表面测试只能针对整块物理盘；RAID 控制器成员、LVM LV、MD、dm-crypt、USB 桥的特殊映射盘会被拒绝；只读监控仍正常。
7. 健康度主值来自官方 Linux console；它不支持/没有输出时回退本应用启发式。官方 Linux console 0.20c 可能唤醒休眠盘；严格休眠场景需注意。不是 Windows GUI 的私有厂商算法。
8. 破坏性测试口令是误操作保护，不是访问控制；页面本身开放。
9. 通知渠道只有 PushPlus / Webhook，不含 SMTP 邮件。
10. 内置官方 HDSentinel Linux console 仅用于健康度；它不包含表面测试。
11. 坏道检测使用缓冲 I/O；8,225,280 字节柱面不对齐 4096，Linux `O_DIRECT` 不适用。耗时分级可能与 Windows DiskGenius 有差异。
12. 坏道“超时时间”用于耗时分级；Linux 同步读不能真正取消已卡死的 I/O。停止操作等待当前柱面完成。
13. 七档边界由设备基准 B 生成（`B/5,B,2B,3B,4B,6B`）；B 的原版生成规则仍未解开，当前按设备类别默认（NVMe 80、SAS HDD 345、USB HDD 480、USB 闪存 1047、ATA SSD 80），页面可手动校准。不能保证与 Windows 原版逐毫秒一致。
14. 坏道修复是整个目标柱面写 0，不是只写坏扇区；慢磁道阈值在检测时记录（默认 4B），修复包括哪些慢磁道由检测时的阈值决定。
15. 坏道修复必须先检测；不支持未检测直接修复。未实现 DiskGenius 的“重新初始化磁盘表面”多遍模式；也不实现保存/读取检测信息文件（仅 SQLite 保留最近结果、可下载报表）。
16. 坏道异常详情只保存异常柱面，最多 5000 条；页面最多显示 200 条。不是数据恢复工具。
17. 1.7.0 的缓存处理是 `POSIX_FADV_RANDOM` + `DONTNEED`（并非 `O_DIRECT`）；B 阶梯/4B 慢阈值/6B 损坏边界仍与原版有未验证差异，结果需与 DiskGenius 对照后再作为最终口径。
18. 坏道检测/停止/清空接口仍无鉴权；修复才需要破坏性测试口令。局域网部署需自行限制访问来源。
19. LBA 块读是 128 KiB 粒度的只读辅助模式；`pread` 只能可靠产生 ERR/TIME，`UNC/IDNF/ABRT/AMNF` 需要 SG_IO/ATA sense，当前为 0（未解码）。它不等于 DiskGenius 桶，也不替代 B 阶梯。
20. 历史快照和故障告警状态机参考 `ttkl9559-cell/sashealth`（MIT）的思路实现；本应用没有复制其邮件/SMTP 发送实现，仍使用 PushPlus / Webhook。通知失败会按退避重试，不会在事件列表里丢弃。
21. 故障告警以首次扫描为静默基线；同一故障、同一严重程度不重复推送，计数恶化才重推，恢复补发。自动快照关闭时仍可手动快照；没有历史快照基线时无法判断“缺陷增长/重分配增长”，但 SMART 失败、不可纠正错误和待映射扇区仍可独立判定。

---

## 11. 许可与归属

- 本应用**原创代码**采用 MIT License，见 [`LICENSE`](LICENSE)。
- `app/bin/smartctl` 来自 smartmontools 7.4（GPL），其版权说明在 [`app/bin/smartctl.copyright`](app/bin/smartctl.copyright)。
- `app/bin/HDSentinel` 为官方 Hard Disk Sentinel for LINUX console 0.20c-x64，来源与说明在 [`app/bin/HDSentinel.NOTICE.txt`](app/bin/HDSentinel.NOTICE.txt)。
- 历史快照/告警状态机参考 [`ttkl9559-cell/sashealth`](https://github.com/ttkl9559-cell/sashealth)（MIT）；本应用为独立实现，详见 [`docs/snapshots.md`](docs/snapshots.md)。
- 本应用其余代码为本次实现；是独立项目，与 H.D.S. Hungary 无隶属关系。
