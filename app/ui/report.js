import { $, state, esc, setText, api } from './core.js';

import { renderShutdown } from './shutdown.js';

const REPORT_FIELD_DESC = {
  'vendor': '设备厂商（SCSI/SAS 报告）。',
  'product': '产品型号标识（SCSI/SAS 报告）。',
  'revision': '设备固件/修订版本。',
  'compliance': '遵循的 SCSI/SPC 规范版本。',
  'model family': '硬盘产品系列/型号族（ATA）。',
  'device model': 'ATA 设备型号。',
  'model number': 'NVMe 设备型号。',
  'user capacity': '用户可用容量（字节及显示容量）。',
  'logical block size': '逻辑块大小；4096 bytes 表示 4K 逻辑扇区。',
  'sector sizes': '逻辑/物理扇区大小。',
  'lu is fully provisioned': '逻辑单元是否已完全预分配存储空间。',
  'rotation rate': '转速；SSD 通常显示 Solid State Device。',
  'form factor': '盘体物理尺寸（2.5 / 3.5 英寸等）。',
  'logical unit id': '逻辑单元 ID，通常包含 WWN。',
  'lu wwn device id': '逻辑单元 WWN（World Wide Name）。',
  'serial number': '设备序列号。',
  'device type': 'SCSI 设备类型；host managed zoned block device 表示主机管理的分区块设备。',
  'transport protocol': '传输协议（SAS / SATA / NVMe）。',
  'local time is': '本次 smartctl 读取时的本地时间。',
  'smart support is': 'SMART 是否可用/已启用。',
  'temperature warning': '温度告警是否启用。',
  'read cache is': '读缓存状态。',
  'writeback cache is': '写回缓存状态。',
  'read look-ahead is': 'ATA 读预读（read look-ahead）状态。',
  'write cache is': 'ATA 写缓存状态。',
  'apm feature is': 'APM（高级电源管理）功能状态。',
  'dsn feature is': 'DSN（设备统计通知）功能状态。',
  'ata security is': 'ATA 安全功能状态。',
  'power mode is': '当前电源模式（ACTIVE / IDLE / STANDBY 等）。',
  'smart health status': 'SCSI/SAS 的 SMART 总体健康状态；OK 表示通过。',
  'smart overall-health self-assessment test result': 'ATA 的 SMART 总体健康自评结果。',
  'current drive temperature': '当前盘体温度。',
  'drive trip temperature': '温度保护跳闸阈值。',
  'specified cycle count over device lifetime': '设计寿命内的启动/停止次数上限。',
  'accumulated start-stop cycles': '累计启动/停止次数。',
  'specified load-unload count over device lifetime': '设计寿命内的磁头加载/卸载次数上限。',
  'accumulated load-unload cycles': '累计磁头加载/卸载次数。',
  'elements in grown defect list': '已增长缺陷列表（grown defect list）条目数；持续增加表示介质缺陷。',
  'error counter log': 'SCSI 错误计数日志；结构化解释见页面上方的“SCSI 错误计数”面板。',
  'background scan results log': '后台介质扫描结果日志。',
  'accumulated power on time, hours:minutes': '累计通电时间（小时:分钟）。',
  'number of background scans performed': '已执行的后台扫描次数。',
  'number of background scan errors': '后台扫描发现的错误数。',
  'background scan status': '后台扫描状态。',
  'smart attributes data structure revision number': 'SMART 属性表结构版本；属性逐行含义见页面上方 ATA 属性表。',
  'vendor specific smart attributes with thresholds': '厂商自定义 SMART 属性表（带阈值）；逐行含义见页面上方 ATA 属性表。',
  'smart error log version': 'SMART 错误日志版本。',
  'smart self-test log structure revision number': 'SMART 自检日志结构版本。',
  'smart selective self-test log data structure revision number': 'SMART 选择性自检日志结构版本。',
  'short self-test routine recommended polling time': '短自检建议轮询时间。',
  'extended self-test routine recommended polling time': '长自检建议轮询时间。',
  'conveyance self-test routine recommended polling time': '搬运自检建议轮询时间。',
  'selective self-test flags (0x0)': '选择性自检标志位（按位表示测试区域与失败处理）。',
  'offline data collection status': '离线数据采集状态。',
  'self-test execution status': '自检执行状态。',
  'total time to complete offline': '完成一次离线数据采集的建议总时间。',
  'offline data collection capabilities': '离线数据采集能力位图。',
  'smart capabilities': 'SMART 能力/功能位图。',
  'error logging capability': '错误日志能力。',
  'sct capabilities': 'SCT（SMART Command Transport）能力。',
  'ata version is': 'ATA 规范版本。',
  'sata version is': 'SATA 协议版本与链路速率。',
  'firmware version': '固件版本。',
  'nvme version': 'NVMe 规范版本。',
  'pci vendor/subsystem id': 'NVMe 设备的 PCI 厂商/子系统 ID。',
  'ieee oui identifier': 'NVMe 设备的 IEEE OUI 标识。',
  'total nvm capacity': 'NVMe 总容量。',
  'unallocated nvm capacity': '尚未分配的 NVMe 容量。',
  'controller id': 'NVMe 控制器 ID。',
  'number of namespaces': 'NVMe 命名空间数量。',
  'namespace 1 size/capacity': 'Namespace 1 的大小/容量。',
  'namespace 1 formatted lba size': 'Namespace 1 格式化后的逻辑块地址大小。',
  'namespace 1 ieee eui-64': 'Namespace 1 的 IEEE EUI-64 唯一标识。',
  'firmware updates': 'NVMe 固件更新能力。',
  'optional admin commands': '控制器支持的可选 Admin 命令。',
  'optional nvm commands': '控制器支持的可选 NVM 命令。',
  'log page attributes': '支持的日志页能力。',
  'maximum data transfer size': '单次数据传输最大尺寸。',
  'warning comp. temp. threshold': 'NVMe 复合温度预警阈值。',
  'critical comp. temp. threshold': 'NVMe 复合温度危险阈值。',
  'namespace 1 features': 'Namespace 1 支持的特性。',
  'supported power states': '支持的电源状态列表。',
  'critical warning': 'NVMe Critical Warning 位图：备用空间低、温度越限、可靠性降级、只读等。',
  'temperature': 'NVMe 复合温度。',
  'available spare': 'NVMe 可用备用空间百分比。',
  'available spare threshold': 'NVMe 可用备用空间告警阈值。',
  'percentage used': 'NVMe 厂商估算的寿命已使用百分比。',
  'data units read': 'NVMe 主机读取数据量（1000 个 512B 单元为单位）。',
  'data units written': 'NVMe 主机写入数据量（1000 个 512B 单元为单位）。',
  'host read commands': 'NVMe 主机读取命令次数。',
  'host write commands': 'NVMe 主机写入命令次数。',
  'controller busy time': 'NVMe 控制器忙碌时间（分钟）。',
  'power cycles': 'NVMe 上电周期数。',
  'power on hours': 'NVMe 累计通电小时数。',
  'unsafe shutdowns': '硬盘记录的不安全关机次数。具体计数方式取决于固件。',
  'unexpected power loss count': '硬盘记录的意外断电次数。',
  'media and data integrity errors': 'NVMe 介质与数据完整性错误累计次数。',
  'error information log entries': 'NVMe 错误信息日志条目数。',
  'warning comp. temperature time': 'NVMe 超过预警温度的累计时间（分钟）。',
  'critical comp. temperature time': 'NVMe 超过危险温度的累计时间（分钟）。',
  'temperature sensor 1': 'NVMe 温度传感器 1 读数。',
  'temperature sensor 2': 'NVMe 温度传感器 2 读数。',
  'sct status version': 'SCT 状态页版本。',
  'sct version (vendor specific)': 'SCT 版本（厂商自定义）。',
  'sct support level': 'SCT 支持级别。',
  'device state': 'SCT 设备状态。',
  'current temperature': 'SCT 当前温度。',
  'drive life protection status': 'SCT 寿命保护状态。',
  'life percentage used': 'SCT 寿命已使用百分比。',
};

function reportKeyName(raw) {
  return String(raw || '').toLowerCase().replace(/\s+/g, ' ').replace(/[:.]+$/, '').trim();
}
function reportSectionLabel(name) {
  const key = String(name || '').trim().toUpperCase();
  if (key.includes('INFORMATION SECTION')) return '基础信息（设备、容量、接口、支持能力）';
  if (key.includes('READ SMART DATA SECTION')) return 'SMART 健康与读数据';
  if (key.includes('SMART DATA SECTION')) return 'SMART 数据';
  return key || '报告段落';
}
function reportSpecialRow(line) {
  let m;
  if (/^SMART Attributes Data Structure/i.test(line) || /^Vendor Specific SMART Attributes/i.test(line)) {
    return { group: 'SMART 属性表（属性逐行含义见页面上方 ATA 属性表）' };
  }
  if (/^SMART Error Log/i.test(line)) return { group: 'SMART 错误日志（结构化结果见上方自检/错误区域）' };
  if (/^SMART Self-test log/i.test(line) || /^SMART Selective self-test log/i.test(line)) return { group: 'SMART 自检日志（结构化结果见上方自检记录）' };
  if (/^SMART\/Health Information/i.test(line)) return { group: 'NVMe SMART/Health Information（日志 0x02）' };
  if (/^Error Information Log/i.test(line)) return { group: 'NVMe 错误日志（日志 0x01；原始 JSON 见上方）' };
  if (/^Self-test Log/i.test(line)) return { group: 'NVMe 自检日志（日志 0x06）' };
  if (/^Device Statistics/i.test(line)) return { group: '设备统计（Device Statistics）' };
  if (/^Background scan results log/i.test(line)) return { group: '后台扫描结果日志' };
  if (/^Error counter log/i.test(line)) return { group: 'SCSI 错误计数日志' };
  if (/^LU is fully provisioned/i.test(line)) {
    return { key: 'LU is fully provisioned', value: '是', desc: REPORT_FIELD_DESC['lu is fully provisioned'] };
  }
  if (/^LU is not fully provisioned/i.test(line)) {
    return { key: 'LU is fully provisioned', value: '否', desc: REPORT_FIELD_DESC['lu is fully provisioned'] };
  }
  if ((m = line.match(/^Grown defects during certification\s+(.+)$/i))) {
    return { key: 'Grown defects during certification', value: m[1], desc: '出厂认证期间已增长的缺陷块数量。' };
  }
  if ((m = line.match(/^Total blocks reassigned during format\s+(.+)$/i))) {
    return { key: 'Total blocks reassigned during format', value: m[1], desc: '格式化期间重映射的块数量。' };
  }
  if ((m = line.match(/^Total new blocks reassigned\s+(.+)$/i))) {
    return { key: 'Total new blocks reassigned', value: m[1], desc: '累计新重映射的块数量。' };
  }
  if ((m = line.match(/^Power on minutes since format\s+(.+)$/i))) {
    return { key: 'Power on minutes since format', value: m[1], desc: '上次格式化后累计通电分钟数。' };
  }
  if ((m = line.match(/^Manufactured in week\s+(\d+)\s+of year\s+(\d+)/i))) {
    return { key: 'Manufactured in week / year', value: `week ${m[1]}, year ${m[2]}`, desc: '设备制造周与制造年份。' };
  }
  if (/^No self-tests have been logged/i.test(line)) {
    return { key: 'No self-tests have been logged', value: '—', desc: '设备里没有保存过 SMART 自检记录。' };
  }
  if (/^No Errors Logged/i.test(line)) {
    return { key: 'No Errors Logged', value: '—', desc: 'SMART 错误日志为空。' };
  }
  return null;
}
function buildReportGuide(text) {
  if (!text) {
    return { rows: 0, html: `<div class="empty-inline">读取完整报告后显示字段中文导读。</div>` };
  }
  const rows = [];
  let count = 0;
  for (const rawLine of String(text).split(/\r?\n/)) {
    const line = rawLine.trim();
    if (!line) continue;
    if (/^smartctl\s+\d/i.test(line) || /^Copyright/i.test(line)) continue;
    const section = line.match(/^=+\s*START OF (.+?)\s*=+$/i);
    if (section) {
      rows.push({ group: reportSectionLabel(section[1]) });
      continue;
    }
    const kv = line.match(/^([^:]{1,96}):\s*(.*)$/);
    if (kv) {
      const key = kv[1].trim();
      const value = kv[2].trim();
      const desc = REPORT_FIELD_DESC[reportKeyName(key)];
      if (desc) {
        rows.push({ key, value, desc });
        count += 1;
        continue;
      }
    }
    const special = reportSpecialRow(line);
    if (special) {
      if (special.group) rows.push(special);
      else { rows.push(special); count += 1; }
    }
  }
  if (!count) {
    return { rows: 0, html: `<div class="empty-inline">当前报告没有识别到可解释的标准字段；请查看原始报告。</div>` };
  }
  const body = rows.map((r) => {
    if (r.group) return `<tr class="guide-group"><td colspan="3">${esc(r.group)}</td></tr>`;
    return `<tr><td class="guide-key">${esc(r.key)}</td><td class="guide-value">${esc(r.value || '—')}</td><td class="guide-desc">${esc(r.desc)}</td></tr>`;
  }).join('');
  return {
    rows: count,
    html: `<div class="table-wrap"><table class="report-guide-table"><thead><tr><th scope="col">原文字段</th><th scope="col">本次报告的值</th><th scope="col">中文含义</th></tr></thead><tbody>${body}</tbody></table></div>
      <p class="report-guide-note">以上是当前完整报告中可识别的标准字段。厂商私有字段和 ATA 属性表的逐行数据仍以原始报告及页面上方的属性表为准；SCSI 错误计数的结构化解释在“SCSI 错误计数”面板，不在这里。</p>`,
  };
}
function renderReportGuide(text) {
  const host = $('#smartReportGuide');
  if (!host) return;
  const out = buildReportGuide(text);
  host.innerHTML = out.html;
  const summary = $('#smartReportGuideSummary');
  if (summary) {
    summary.textContent = out.rows
      ? `完整报告字段中文导读（已识别 ${out.rows} 个字段）`
      : '完整报告字段中文导读';
  }
}

export function reportPanelHtml(disk) {
  const cached = state.smartReport && state.smartReport.diskId === disk.id ? state.smartReport : null;
  const raw = disk.raw && Object.keys(disk.raw).length ? JSON.stringify(disk.raw, null, 2) : '暂无原始 JSON';
  const status = cached
    ? (cached.exit === 0 ? '来自 smartctl -x' : `smartctl 返回码 ${cached.exit}（部分命令未接受，见下方消息）`)
    : '点击“读取完整报告”';
  return `
    <section class="panel report-panel">
      <div class="panel-head">
        <div>
          <div class="eyebrow">FULL SMART</div>
          <h3>完整 SMART 信息</h3>
          <p>原始 <code>smartctl -x</code> 报告与最近一次监控采样的原始 JSON，包含设备能看到的所有 SMART 字段。英文原始字段可对照上方的中文说明阅读。</p>
        </div>
        <span class="panel-tag">XALL</span>
      </div>
      <div class="report-actions">
        <button class="btn ghost small" type="button" data-report-action="refresh">读取完整报告</button>
        <a class="btn ghost small" href="/api/disk/${encodeURIComponent(disk.id)}/report?download=1&xall=1" download>下载 TXT</a>
        <span id="smartReportStatus" class="form-hint">${esc(status)}</span>
      </div>
      <details class="report-guide" open>
        <summary><span id="smartReportGuideSummary">完整报告字段中文导读</span></summary>
        <div id="smartReportGuide" class="report-guide-body"><div class="empty-inline">读取完整报告后显示字段中文导读。</div></div>
      </details>
      <pre id="smartReport" class="report-pre${cached ? '' : ' hidden'}">${esc(cached ? cached.text : '')}</pre>
      <details class="raw-json">
        <summary>原始 JSON（最近一次 smartctl -a -j 采样）</summary>
        <pre>${esc(raw)}</pre>
      </details>
    </section>`;
}
export function updateReportDom() {
  const pre = $('#smartReport');
  if (!pre) return;
  const report = state.smartReport;
  const disk = state.disk;
  const current = report && disk && report.diskId === disk.id;
  if (disk?.kind === 'hdd') renderShutdown(disk, current ? report.text : '');
  if (current) {
    pre.textContent = report.text || '';
    pre.classList.remove('hidden');
    setText('#smartReportStatus', report.exit === 0 ? '来自 smartctl -x' : `smartctl 返回码 ${report.exit}（部分命令未接受，见下方消息）`);
    renderReportGuide(report.text || '');
  } else {
    pre.classList.add('hidden');
    pre.textContent = '';
    renderReportGuide('');
  }
}
export async function ensureSmartReport(diskId, force) {
  const cached = state.smartReport && state.smartReport.diskId === diskId ? state.smartReport : null;
  if (cached && !force) {
    updateReportDom();
    return;
  }
  if (state.smartReportLoading === diskId) return;
  state.smartReportLoading = diskId;
  const status = $('#smartReportStatus');
  if (status) status.textContent = '正在读取完整报告…';
  try {
    const data = await api(`/api/disk/${encodeURIComponent(diskId)}/report?xall=1`);
    if (state.view !== 'disk' || state.diskId !== diskId) return;
    state.smartReport = {
      diskId,
      text: data.text || '',
      exit: data.exit,
      stderr: data.stderr || '',
    };
    updateReportDom();
  } catch (err) {
    if (status) status.textContent = `读取失败：${err.message}`;
  } finally {
    state.smartReportLoading = null;
  }
}
