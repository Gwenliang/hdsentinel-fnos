import { $, $$, state, KIND, esc, fmtBytes, fmtTemp, fmtHealth, fmtHours, fmtCount, fmtRelative, fmtDuration, statusLabel, statusClass, statusColorVar, selftestStatusLabel, selftestTypeLabel, diskArt, latestSelftest, api, toast } from './core.js';
import { confirmDialog } from './dialogs.js';
import { reportPanelHtml, updateReportDom, ensureSmartReport } from './report.js';
import { shutdownAttributeHelp } from './shutdown.js';
import { renderScsi } from './scsi.js';
import { renderNvme } from './nvme.js';
import { chartsHtml, bindChartHovers } from './charts.js';

const ATA_DESC = {
  1: '原始读取错误率。原始值通常包含错误计数与厂商编码，不同品牌不能直接横向比较。',
  2: '吞吐性能（归一化值）。',
  3: '主轴启动时间（HDD，归一化值）。',
  4: '启动/停止次数。',
  5: '重映射扇区数。非零表示固件已用备用扇区替换坏扇区，需关注是否持续增长。',
  7: '寻道错误率（HDD）。',
  8: '寻道时间性能（HDD，归一化值）。',
  9: '累计通电小时数。原始值通常就是小时。',
  10: '主轴重试次数。',
  11: '校准重试次数。',
  12: '通电周期/开关机次数。',
  13: '软读取错误率（软错误可被 ECC 纠正）。',
  22: '氦气密封硬盘的氦气水平（归一化值）。',
  160: '厂商自定义属性。不同 SSD 固件含义不同；企业盘、消费盘可能完全不同。',
  161: '厂商自定义属性。常见于 SSD 的 NAND/断电统计，需看具体固件说明。',
  162: '厂商自定义属性。',
  163: '厂商自定义属性。',
  164: '厂商自定义属性。',
  165: '厂商自定义属性。',
  166: '厂商自定义属性。',
  167: '厂商自定义属性。',
  168: '厂商自定义属性。',
  169: '厂商自定义属性；部分 SSD 把它作为寿命/磨损指标，但并非统一规范。',
  170: '可用保留空间（部分 SSD）。',
  171: '编程失败计数（SSD，厂商自定义）。',
  172: '擦除失败计数（SSD，厂商自定义）。',
  173: '平均擦写次数/磨损指标（SSD，厂商自定义）。',
  174: '意外断电计数（SSD，厂商自定义）。',
  175: 'Program Fail Count Chip：按芯片统计的编程失败次数。',
  176: 'Erase Fail Count Chip：按芯片统计的擦除失败次数。',
  177: 'Wear Leveling Count：磨损均衡计数/剩余寿命参考；原始值编码和归一化值以厂商为准。',
  178: 'Used Rsvd Blk Cnt Chip：已使用的保留块计数。',
  181: 'Program Fail Count Total：累计编程失败次数。',
  182: 'Erase Fail Count Total：累计擦除失败次数。',
  183: 'SATA Interface Downshift：SATA 链路降速次数。',
  184: '端到端错误计数（End-to-End Error）。',
  187: 'Reported Uncorrectable：控制器上报的不可校正错误次数；非零表示有数据可能读不出来。',
  188: 'Command Timeout：命令超时次数，可能与线缆、控制器或盘体有关。',
  189: 'High Fly Writes：磁头飞行高度异常计数（HDD）。',
  190: 'Airflow Temperature：气流温度；不同厂商的原始值可能带最小值/最大值编码。',
  191: 'G-Sense Error Rate：冲击/振动错误率（HDD）。',
  192: 'Power-Off Retract Count：断电/磁头回缩次数；SSD 上常表示不安全断电次数。',
  193: 'Load Cycle Count：磁头加载周期（HDD）。',
  194: 'Temperature：当前温度。原始值通常为摄氏度；部分厂商把历史温度编码进原始值。',
  195: 'Hardware ECC Recovered：硬件 ECC 纠错计数，定义因厂商而异。',
  196: 'Reallocated Event Count：重映射事件次数（与 05 相关）。',
  197: 'Current Pending Sector Count：待映射/不稳定扇区数；非零说明有待处理的读取问题。',
  198: 'Offline Uncorrectable：离线扫描时无法校正的扇区数。',
  199: 'UDMA CRC Error Count：SATA 数据线/接口 CRC 错误次数；优先检查线缆、背板和接口。',
  200: 'Multi-Zone Error Rate：多区错误率（HDD）。',
  201: 'Soft Read Error Rate：软读取错误率。',
  202: 'Percent Lifetime Remain：剩余寿命百分比（部分 SSD）。',
  203: 'Run Out Cancel：数据取消/超时统计（HDD）。',
  204: 'Soft ECC Correction：软 ECC 纠正次数。',
  205: 'Thermal Asperity Rate：热粗糙度错误率（HDD）。',
  206: 'Flying Height：磁头飞行高度（HDD）。',
  207: 'Spin High Current：主轴高电流统计（HDD）。',
  208: 'Spin Buzz：主轴蜂鸣/摩擦统计（HDD）。',
  209: 'Offline Seek Performance：离线寻道性能（HDD）。',
  220: 'Disk Shift：盘片偏移量（HDD）。',
  221: 'G-Sense Error Rate：冲击/振动错误率（HDD）。',
  222: 'Loaded Hours：磁头加载小时数（HDD）。',
  223: 'Load Retry Count：加载重试次数。',
  224: 'Load Friction：加载摩擦统计。',
  225: 'Load In Time：加载时间。',
  226: 'Load Out Time：卸载时间。',
  227: 'Load Retry Count：加载重试次数（部分厂商）。',
  230: '厂商自定义属性。',
  231: 'SSD Life Left / Remaining Life：SSD 剩余寿命百分比（部分固件）。',
  232: 'Available Reserved Space：可用保留空间百分比。',
  233: 'Media Wearout Indicator：介质磨损指标（Intel 等）。',
  234: '厂商自定义属性。',
  235: '厂商自定义属性。',
  236: '厂商自定义属性。',
  237: '厂商自定义属性。',
  238: '厂商自定义属性。',
  239: '厂商自定义属性。',
  240: 'Head Flying Hours：磁头飞行小时数（HDD）。',
  241: 'Total LBAs Written：累计写入的 LBA 数。乘以逻辑扇区大小可估算写入字节数。',
  242: 'Total LBAs Read：累计读取的 LBA 数。乘以逻辑扇区大小可估算读取字节数。',
  250: 'Read Error Retry Rate：读取重试率。',
  254: 'Free Fall Sensor：自由落体传感器计数。',
  255: '厂商自定义属性。',
};

function spec(label, value, cls, desc) {
  return `<div class="spec${cls ? ` ${cls}` : ''}"${desc ? ` title="${esc(desc)}"` : ''}><span>${esc(label)}</span><strong>${value}</strong>${desc ? `<small class="spec-desc">${esc(desc)}</small>` : ''}</div>`;
}
function warningChips(disk) {
  const list = (disk.warnings || []).filter(Boolean);
  if (!list.length) return '';
  return `<div class="warn-chips">${list.map((w) => `<div class="warn-chip${disk.status === 'crit' ? ' crit' : ''}">${esc(w)}</div>`).join('')}</div>`;
}
function ataDescription(a, kind) {
  if (kind === 'hdd') {
    const help = shutdownAttributeHelp(a.name);
    if (help) return help;
    if ([174, 192, 228].includes(a.id)) return '该属性的含义由厂商定义，不能单凭编号推断不安全关机次数。';
  }
  const id = a && a.id;
  if (id !== null && id !== undefined && ATA_DESC[id]) return ATA_DESC[id];
  const name = String((a && a.name) || '');
  if (/unknown/i.test(name)) return '厂商自定义/未识别属性。不同硬盘和 SSD 固件含义不同，需结合厂商文档。';
  return '厂商自定义或 smartctl 未收录的属性；含义取决于具体盘型与固件。';
}
function attrFailedLabel(value) {
  const s = String(value || '').trim();
  if (!s) return '—';
  const low = s.toLowerCase();
  if (low.includes('now')) return '正在失败';
  if (low.includes('past')) return '曾失败';
  return s;
}
function renderAttributes(disk) {
  if (disk.protocol !== 'ATA' || !Array.isArray(disk.attributes) || !disk.attributes.length) {
    return `<div class="empty-inline">此设备没有可显示的 ATA SMART 属性表。</div>`;
  }
  const rows = disk.attributes.map((a) => {
    const raw = a.raw === null || a.raw === undefined ? 0 : Number(a.raw);
    const warn = Boolean(a.when_failed) || ((a.id === 5 || a.id === 197 || a.id === 198 || a.id === 187) && raw > 0);
    const crit = Boolean(a.when_failed) && /now|fail/i.test(a.when_failed);
    const cls = warn ? (crit ? ' attr-crit' : ' attr-warn') : '';
    const typeLabel = a.prefailure === true ? 'Pre-fail' : 'Old age';
    const failedLabel = attrFailedLabel(a.when_failed);
    const desc = ataDescription(a, disk.kind);
    return `<tr class="${cls.trim()}">
      <td class="attr-id">${a.id === null || a.id === undefined ? '--' : esc(String(a.id).padStart(2, '0'))}</td>
      <td class="attr-name">${esc(a.name || '未知属性')}<small class="attr-desc">${esc(desc)}</small></td>
      <td class="num">${a.value === null || a.value === undefined ? '--' : esc(a.value)}</td>
      <td class="num">${a.worst === null || a.worst === undefined ? '--' : esc(a.worst)}</td>
      <td class="num">${a.threshold === null || a.threshold === undefined ? '--' : esc(a.threshold)}</td>
      <td class="mono raw-cell">${esc(a.raw_string || (a.raw === null || a.raw === undefined ? '--' : a.raw))}</td>
      <td class="attr-type" title="${esc(a.flags || '')}">${esc(typeLabel)}</td>
      <td class="attr-failed">${esc(failedLabel)}</td>
    </tr>`;
  }).join('');
  return `<div class="table-legend">当前/最差：SMART 归一化值（通常 100 最好）；阈值：厂商设定的判定线；原始值：原始计数或编码；类型：Pre-fail（预失败） / Old age（寿命或统计）；失败状态：来自 SMART 阈值记录。每项含义见属性名下方说明。</div>
  <div class="table-wrap"><table class="data-table">
    <thead><tr><th scope="col">ID</th><th scope="col">属性</th><th scope="col" class="num">当前</th><th scope="col" class="num">最差</th><th scope="col" class="num">阈值</th><th scope="col">原始值</th><th scope="col">类型</th><th scope="col">失败状态</th></tr></thead>
    <tbody>${rows}</tbody></table></div>`;
}
function renderSelftests(disk) {
  const list = disk.selftests || [];
  if (!list.length) return `<div class="empty-inline">还没有自检记录。可在上方启动短自检或长自检。</div>`;
  const rows = list.map((e) => {
    const status = String(e.status || '');
    const failed = /fail|error/i.test(status) && !/without error/i.test(status);
    return `<tr>
      <td>${esc(selftestTypeLabel(e.type))}</td>
      <td class="${failed ? 'st-failed' : ''}">${esc(selftestStatusLabel(status))}</td>
      <td class="num">${e.hours === null || e.hours === undefined ? '--' : `${fmtHours(e.hours)} h`}</td>
      <td class="num">${e.lba === null || e.lba === undefined ? '--' : esc(fmtCount(e.lba))}</td>
    </tr>`;
  }).join('');
  return `<div class="table-wrap"><table class="data-table"><thead><tr><th scope="col">类型</th><th scope="col">结果</th><th scope="col" class="num">通电时间</th><th scope="col" class="num">LBA</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}
function selftestStatus(disk) {
  const st = disk.selftest || {};
  if (st.in_progress) {
    const remain = st.remaining_percent;
    const pct = remain === null || remain === undefined ? null : Math.max(0, Math.min(100, 100 - Number(remain)));
    return `
      <div class="st-status running"><span class="dot"></span><div><strong>${esc(selftestTypeLabel(st.type))}</strong><div class="st-type">正在进行中${st.estimated_seconds ? `，预计约 ${esc(fmtDuration(st.estimated_seconds))}` : ''}</div></div></div>
      ${pct === null ? '' : `<div class="st-progress"><span style="width:${pct}%"></span></div><div class="st-note">已完成约 ${Math.round(pct)}%</div>`}`;
  }
  const recent = st.status ? `最近状态：${esc(selftestStatusLabel(st.status))}` : '可随时启动短自检或长自检';
  return `<div class="st-status"><span class="dot"></span><div><strong>当前没有正在进行的自检</strong><div class="st-type">${recent}</div></div></div>`;
}
function smartMessageExplanation(text) {
  const low = String(text || '').toLowerCase();
  if (low.includes('read self-test log failed') || low.includes('invalid field in command')) {
    return '这是读取 NVMe 自检日志时硬盘固件返回的命令错误（NVMe 状态 0x02 Invalid Field in Command，完整码 0x4002）。常见原因是该 SSD 固件没有实现或拒绝 Self-Test Log 页面；它不是盘体损坏信号，也不影响 NVMe 健康日志、温度和其他 SMART 数据读取。只是读不到 NVMe 自检历史记录。';
  }
  if (low.includes('standby')) {
    return '硬盘处于休眠状态，smartctl 没有主动唤醒读取；这不代表故障。下一次检查或手动刷新时再看。';
  }
  if (low.includes('smart support is') && low.includes('unavailable')) {
    return '设备没有向 smartctl 提供可用的 SMART 数据；可能是 USB/SATA 桥接、RAID 控制器、虚拟机直通或固件限制。';
  }
  return 'smartctl 返回的提示或警告，不等于一定是硬盘故障；请结合健康度、属性、错误日志和完整报告判断。';
}

function driveIndicators(d) {
  const attr = id => d.attributes?.find(a => a.id === id)?.raw;
  const values = d.protocol === 'NVME'
    ? [['已用寿命', d.nvme?.percentage_used, '%'], ['备用空间', d.nvme?.available_spare, '%'], ['介质错误', d.nvme?.media_errors]]
    : d.protocol === 'ATA'
      ? [['重分配扇区', attr(5)], ['待映射扇区', attr(197)], ['离线不可校正', attr(198)]]
      : [['已增长缺陷', d.scsi?.grown_defect_list], ['读取未校正', d.scsi?.error_counter_log?.read?.total_uncorrected_errors],
         ['写入未校正', d.scsi?.error_counter_log?.write?.total_uncorrected_errors]];
  const fields = values.filter(([,v]) => v != null);
  if (!fields.length) return '';
  return `<dl class="drive-indicators">${fields.map(([name,v,unit]) =>
    `<div><dt>${name}</dt><dd>${fmtCount(v)}${unit || ''}</dd></div>`).join('')}</dl>`;
}
let diskRequest = 0;
let historyRequest = 0;

function renderDisk() {
  const d = state.disk;
  if (!d) return;
  const view = $('#viewDisk');
  if (!view) return;
  const status = statusClass(d.status);
  const health = d.health === null || d.health === undefined ? null : Math.max(0, Math.min(100, Number(d.health)));
  const healthText = health === null ? '--' : fmtHealth(health);
  const st = d.selftest || {};
  const running = Boolean(st.in_progress);
  const canTest = d.status !== 'unsupported';
  const latest = latestSelftest(d.selftests || []);
  const smartText = d.smart_passed === true ? '通过' : d.smart_passed === false ? '未通过' : '未知';
  const healthSource = d.health_source === 'hdsentinel'
    ? '官方 HDSentinel Linux console'
    : '本应用 SMART 启发式估算';
  const heuristic = d.health_heuristic === null || d.health_heuristic === undefined ? null : Number(d.health_heuristic);
  const latestText = latest
    ? `<strong>${esc(selftestTypeLabel(latest.type))}</strong> · ${esc(selftestStatusLabel(latest.status))}${latest.hours !== null && latest.hours !== undefined ? ` · 通电 ${esc(fmtHours(latest.hours))} 小时` : ''}`
    : '暂无自检记录';
  const notes = (d.health_notes || []).filter(Boolean);
  const notesHtml = notes.length
    ? `<ul class="note-list">${notes.map((n) => `<li>${esc(n)}</li>`).join('')}</ul>`
    : `<ul class="note-list"><li>${d.health_source === 'hdsentinel' ? '主健康度来自官方 HDSentinel Linux console；计算规则见下方说明。' : '健康度依据 SMART 关键属性估算，用于趋势参考，不等同于厂商诊断工具。'}</li></ul>`;
  const healthExplain = `
    <details class="health-explain">
      <summary>健康度怎么算？</summary>
      <div>
        <p><strong>主值来源：</strong>优先采用官方 HDSentinel Linux console 0.20c 的 <code>-solid</code> 健康度；如果该工具不支持此盘或没有输出，才回退到本应用 SMART 启发式估算。</p>
        <p><strong>本应用启发式看这些：</strong>SMART 综合通过/失败；重映射扇区（05）、待映射扇区（C5）、离线不可校正（C6）、已报告不可校正（BB）、CRC（C7）、命令超时（BC）、属性 when_failed；SSD 剩余寿命；NVMe 已用寿命/介质错误/可用备用空间/严重警告位；SAS 已增长缺陷/未校正错误。</p>
        <p><strong>温度与健康分的关系：</strong>温度越过预警/危险阈值会改变告警状态，但不直接扣健康分。</p>
        <p><strong>它不是：</strong>Hard Disk Sentinel Windows 原版的厂商私有算法。若官方 Linux console 可用，页面主值显示官方结果，本应用估算只作为对照。</p>
      </div>
    </details>`;
  const extraSpecs = [];
  if (d.logical_block_size || d.physical_block_size) {
    extraSpecs.push(spec('逻辑 / 物理扇区', `${d.logical_block_size === null || d.logical_block_size === undefined ? '--' : esc(d.logical_block_size)} / ${d.physical_block_size === null || d.physical_block_size === undefined ? '--' : esc(d.physical_block_size)} B`, '', '逻辑扇区是操作系统可寻址的最小单位；物理扇区是盘体实际读写单位，4K 盘通常显示 512 / 4096。'));
  }
  const ifspeed = d.interface_speed || {};
  const curSpeed = ifspeed.current ? (ifspeed.current.string || ifspeed.current.name || '') : '';
  const maxSpeed = ifspeed.max ? (ifspeed.max.string || ifspeed.max.name || '') : '';
  if (curSpeed || maxSpeed) {
    extraSpecs.push(spec('接口速率', esc(`${curSpeed || '--'}${maxSpeed ? `（最大 ${maxSpeed}）` : ''}`), '', '当前协商的链路速率与设备支持的最大速率。'));
  }
  if (d.trim && typeof d.trim.supported === 'boolean') {
    extraSpecs.push(spec('TRIM', d.trim.supported ? '支持' : '不支持', '', 'TRIM 让 SSD 在删除文件后回收无效块；不等于数据擦除，也不影响 SMART 读取。'));
  }
  const versions = [d.ata_version, d.sata_version].filter(Boolean);
  if (versions.length) extraSpecs.push(spec('ATA / SATA 版本', esc(versions.join(' · ')), '', '硬盘遵循的 ATA 命令集/SATA 协议版本。'));
  if (d.lu_wwn) extraSpecs.push(spec('WWN', esc(d.lu_wwn), 'mono', '设备逻辑单元 WWN（World Wide Name），用于唯一标识设备；与接口地址不同。'));
  if (Array.isArray(d.nvme_namespaces) && d.nvme_namespaces.length) {
    extraSpecs.push(spec('NVMe 命名空间', `${d.nvme_namespaces.length} 个`, '', 'NVMe 命名空间是可通过 NVMe 命令访问的逻辑存储空间。'));
  }
  const specHtml = [
    spec('温度', d.temperature === null || d.temperature === undefined ? '--' : `${fmtTemp(d.temperature)} °C${d.temperature_trip ? `<small> / 上限 ${esc(d.temperature_trip)}</small>` : ''}`, '', '当前温度；上限来自硬盘的过热保护/告警阈值（若有）。'),
    spec('容量', fmtBytes(d.size), '', '用户可用容量，按 1000 进制换算。'),
    spec('接口', esc(d.interface || '--'), '', 'smartctl 识别到的传输接口与协议。'),
    spec('介质', esc((KIND[d.kind] || d.kind || '--') + (d.rpm ? ` · ${d.rpm} rpm` : '')), '', '机械硬盘 / 固态硬盘 / NVMe，以及机械盘转速。'),
    spec('通电时间', d.power_on_hours === null || d.power_on_hours === undefined ? '--' : `${fmtHours(d.power_on_hours)} 小时`, '', '累计通电小时数。'),
    spec('通电次数', d.power_cycles === null || d.power_cycles === undefined ? '--' : `${fmtCount(d.power_cycles)} 次`, '', '累计上电/开关机周期数。'),
    d.kind === 'hdd' ? '<div class="spec wide shutdown-spec" id="hddShutdown"></div>' : '',
    spec('序列号', esc(d.serial || '--'), 'mono', '硬盘唯一序列号。'),
    spec('固件', esc(d.firmware || '--'), 'mono', '设备报告的固件版本。'),
    spec('外形', esc(d.form_factor || '--'), '', '盘体物理尺寸。'),
    spec('设备路径', esc(d.device || '--'), 'mono', '当前 /dev 设备路径；插槽/重启后可能变化，本应用内部使用序列号生成稳定 ID。'),
    ...extraSpecs,
  ].join('');
  const chartPanel = `
    <section class="panel chart-panel">
      <div class="chart-toolbar">
        <div>
          <div class="eyebrow">TREND</div>
          <h2 style="margin:3px 0 0;font-size:19px;letter-spacing:-.025em">历史趋势</h2>
        </div>
        <a id="historyCsv" class="text-link" href="/api/export.csv?disk=${encodeURIComponent(d.id)}&amp;hours=${state.historyHours}" download>导出 CSV</a>
        <div class="range-tabs" role="group" aria-label="历史时间范围">
          ${[[24, '24 小时'], [168, '7 天'], [720, '30 天']].map(([hours, label]) => `<button type="button" aria-pressed="${state.historyHours === hours}" data-range="${hours}" class="${state.historyHours === hours ? 'active' : ''}">${label}</button>`).join('')}
        </div>
      </div>
      <div id="charts" class="charts">${chartsHtml()}</div>
    </section>`;
  const isNvme = d.protocol === 'NVME';
  const isScsi = d.protocol === 'SCSI' || d.protocol === 'SAS';
  const attrBody = isNvme ? renderNvme(d) : isScsi ? renderScsi(d)
    : d.protocol === 'ATA' ? `<div class="panel-head">
        <div><h3>SMART 属性</h3><p>带阈值与原始值的完整属性表。</p></div>
        <span class="panel-tag">ATA</span>
      </div>${renderAttributes(d)}`
    : '<div class="empty-inline">此设备未提供可识别的 SMART 属性。</div>';
  const attrPanel = isNvme ? 'nvme' : isScsi ? 'scsi' : '';
  const messages = (d.messages || []).filter((m) => m && m.string);
  const messagesHtml = messages.length
    ? `<div class="subhead">smartctl 消息</div><div class="smart-messages">${messages.map((m) => `<div class="smart-message"><code>${esc(m.string)}</code><p>${esc(smartMessageExplanation(m.string))}</p></div>`).join('')}</div>`
    : '';
  view.innerHTML = `
    <div class="breadcrumb"><a href="#/">总览</a><span class="sep">/</span><span>${esc(d.model || '硬盘')}</span></div>
    <div class="detail-head">
      <div class="detail-title">
        ${diskArt(d.kind)}
        <div>
          <div class="eyebrow">${esc((KIND[d.kind] || '硬盘').toUpperCase())} · ${esc(d.device || '')}</div>
          <h1>${esc(d.model || '未知硬盘')}</h1>
          <p>${esc(d.device || '')}${d.serial ? ` · SN ${esc(d.serial)}` : ''} · 更新于 ${esc(fmtRelative(d.updated_at))}</p>
        </div>
      </div>
      <div class="detail-actions">
        <span class="status-pill ${status}">${esc(statusLabel(d.status))}</span>
        <button class="btn ghost small" id="detailRefresh" type="button">刷新</button>
      </div>
    </div>

    <div class="detail-grid">
      <section class="panel health-panel">
        <div class="gauge" style="--value:${health === null ? 0 : health};--gauge-color:${statusColorVar(d.status)}">
          <div class="gauge-inner"><strong>${health === null ? '--' : `${esc(healthText)}<small>%</small>`}</strong><span>${d.health_source === 'hdsentinel' ? 'HDSentinel 健康度' : '健康度估算'}</span></div>
        </div>
        <h3 class="health-title">${status === 'crit' || status === 'warn' ? esc(statusLabel(status)) : health === null ? '暂无健康评分' : health >= 85 ? '状态很好' : health >= 60 ? '需要留意' : health >= 30 ? '建议尽快检查' : '风险很高'}</h3>
        <p class="health-sub">SMART 综合状态：${esc(smartText)}</p>
        <p class="health-source">来源：${esc(healthSource)}${d.health_source === 'hdsentinel' && heuristic !== null && heuristic !== health ? `　·　本应用估算：${esc(fmtHealth(heuristic))}%` : ''}</p>
        ${warningChips(d)}
        ${driveIndicators(d)}
        ${notesHtml}
        ${healthExplain}
      </section>

      <section class="panel specs-panel">
        <div class="panel-head"><div><h3>设备信息</h3><p>${esc(d.protocol || 'SMART')} 设备参数</p></div>
          <label class="specs-toggle"><input type="checkbox" id="specHints">显示说明</label></div>
        <div class="spec-grid">${specHtml}</div>

      </section>

      <section class="panel selftest-panel">
        <div class="panel-head"><div><h3>自检</h3><p>使用硬盘内置 SMART 自检，只读取，不写入。</p></div><span class="panel-tag">TEST</span></div>
        ${selftestStatus(d)}
        <div class="st-actions">
          <button class="btn ghost small" type="button" data-st-action="short" ${(!canTest || running) ? 'disabled' : ''}>短自检</button>
          <button class="btn ghost small" type="button" data-st-action="long" ${(!canTest || running) ? 'disabled' : ''}>长自检</button>
          <button class="btn ghost small" type="button" data-st-action="abort" ${(!canTest || !running) ? 'disabled' : ''}>中止</button>
        </div>
        <p class="st-note">SMART 内置自检只读；写盘表面测试在顶部“表面测试”页面中单独提供，需要显式确认。</p>
        <div class="st-latest">最近记录：${latestText}</div>
        <nav class="test-links" aria-label="当前硬盘的其他工具">
          <a href="#/surface/${encodeURIComponent(d.id)}">表面测试 <span aria-hidden="true">→</span></a>
          <a href="#/badsector/${encodeURIComponent(d.id)}">坏道检测 <span aria-hidden="true">→</span></a>
        </nav>
      </section>
    </div>

    ${chartPanel}

    <section class="panel table-panel${attrPanel ? ` ${attrPanel}-panel` : ''}"${attrPanel ? ` id="${attrPanel}Panel" aria-labelledby="${attrPanel}Title"` : ''}>
      ${attrBody}
      ${messagesHtml}
    </section>

    <section class="panel table-panel">
      <div class="panel-head"><div><h3>自检记录</h3><p>设备保存的历史自检结果。</p></div><span class="panel-tag">SELFTEST</span></div>
      ${renderSelftests(d)}
    </section>

    ${reportPanelHtml(d)}`;
  bindChartHovers();
  updateReportDom();
  ensureSmartReport(d.id);
}

function renderLoadError(message) {
  const view = $('#viewDisk');
  if (!view) return;
  view.innerHTML = `<div class="breadcrumb"><a href="#/">总览</a><span class="sep">/</span><span>硬盘</span></div>
    <div class="panel"><div class="empty-state"><div class="empty-art"><svg viewBox="0 0 120 120" aria-hidden="true"><rect x="20" y="25" width="80" height="70" rx="15"/><circle cx="60" cy="60" r="20"/><circle cx="60" cy="60" r="5"/><path d="M25 35l70 50"/></svg></div><h3>无法显示这块硬盘</h3><p>${esc(message)}</p></div></div>`;
}

export async function loadDisk(id, hours, silent) {
  if (!id) return;
  const targetHours = hours || state.historyHours || 24;
  if (state.loadingDiskId === id && silent) return;
  const request = ++diskRequest;
  const routeId = state.routeId;
  const historyId = ++historyRequest;
  state.loadingDiskId = id;
  state.diskId = id;
  if (!silent) {
    const view = $('#viewDisk');
    if (view) view.innerHTML = `<div class="breadcrumb"><a href="#/">总览</a><span class="sep">/</span><span>硬盘</span></div><div class="panel"><div class="empty-inline">正在读取硬盘信息…</div></div>`;
  }
  try {
    const [detail, history] = await Promise.all([
      api(`/api/disk/${encodeURIComponent(id)}`),
      api(`/api/history/${encodeURIComponent(id)}?hours=${encodeURIComponent(targetHours)}`),
    ]);
    if (routeId !== state.routeId || request !== diskRequest || state.diskId !== id) return;
    state.disk = detail.disk;
    if (historyId === historyRequest) {
      state.history = history.points || [];
      state.historyHours = targetHours;
    }
    // The number and order of optional logs can change between SMART samples.
    const sectionKey = item => item.dataset.log || item.className;
    const open = new Map();
    if (silent) {
      for (const item of $$('#viewDisk details')) open.set(sectionKey(item), item.open);
    }
    const hints = silent && $('#specHints')?.checked;
    const nvmeHints = silent && $('#nvmeHints')?.getAttribute('aria-expanded') === 'true';
    renderDisk();
    if (hints) $('#specHints').checked = true;
    if (nvmeHints) $('#nvmeHints')?.setAttribute('aria-expanded', 'true');
    for (const item of $$('#viewDisk details')) {
      const key = sectionKey(item);
      if (open.has(key)) item.open = open.get(key);
    }
  } catch (err) {
    if (request === diskRequest && routeId === state.routeId && !silent) {
      renderLoadError(err.message);
      toast(err.message, 'error');
    }
  } finally {
    if (request === diskRequest) state.loadingDiskId = null;
  }
}

export async function refreshDisk(hours) {
  if (!state.diskId) return;
  await loadDisk(state.diskId, hours || state.historyHours, true);
}

export async function changeRange(hours) {
  if (!state.diskId) return;
  const request = ++historyRequest;
  const routeId = state.routeId;
  if (hours === state.historyHours) return;
  try {
    const history = await api(`/api/history/${encodeURIComponent(state.diskId)}?hours=${hours}`);
    if (request !== historyRequest || routeId !== state.routeId) return;
    state.historyHours = hours;
    $('#historyCsv').href = `/api/export.csv?disk=${encodeURIComponent(state.diskId)}&hours=${hours}`;
    state.history = history.points || [];
    const charts = $('#charts');
    if (charts) {
      charts.innerHTML = chartsHtml();
      bindChartHovers();
    }
    $$('.range-tabs button').forEach((btn) => {
      const selected = Number(btn.dataset.range) === Number(hours);
      btn.classList.toggle('active', selected);
      btn.setAttribute('aria-pressed', selected);
    });
  } catch (err) {
    toast(err.message, 'error');
  }
}

export async function runSelftest(action) {
  if (!state.diskId || state.selftestBusy) return;
  const d = state.disk || {};
  const labels = { short: '短自检', long: '长自检', abort: '中止自检' };
  const title = `${labels[action] || '自检'} · ${d.model || '硬盘'}`;
  let body;
  if (action === 'long') {
    body = '将启动硬盘内置长自检（只读检测，不会写入数据）。6 TB 以上机械盘可能需要数小时甚至更久，期间硬盘性能可能下降。\n\n如果硬盘已经出现「危险」告警，请先备份重要数据。确认继续？';
  } else if (action === 'short') {
    body = '将启动硬盘内置短自检（只读检测，不会写入数据），通常几分钟内完成。确认继续？';
  } else {
    body = '确认中止当前正在进行的自检？已完成的检查结果仍然保留。';
  }
  const ok = await confirmDialog(title, body, action === 'abort' ? '中止自检' : '开始自检');
  if (!ok) return;
  state.selftestBusy = true;
  $$('[data-st-action]').forEach((btn) => { btn.disabled = true; });
  try {
    const res = await api('/api/selftest', {
      method: 'POST',
      body: JSON.stringify({ disk: state.diskId, action }),
    });
    toast(`${labels[action] || '自检'}已提交`, 'success');
    window.setTimeout(() => {
      if (state.view === 'disk' && state.diskId) refreshDisk(state.historyHours);
    }, 2200);
  } catch (err) {
    toast(err.message, 'error');
    window.setTimeout(() => {
      if (state.view === 'disk' && state.diskId) refreshDisk(state.historyHours);
    }, 500);
  } finally {
    state.selftestBusy = false;
  }
}
