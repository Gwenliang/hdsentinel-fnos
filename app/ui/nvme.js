import { esc, fmtBytes, fmtCount, fmtHours, state } from './core.js';

const symbols = {
  temperature: '<path d="M8 13.5V5a3 3 0 0 1 6 0v8.5a5 5 0 1 1-6 0ZM11 8v9m7-12h3m-3 4h2m-2 4h3"/><circle cx="11" cy="17.5" r="1"/>',
  endurance: '<path d="M3 18a10 10 0 1 1 18 0M12 14l5-5M5 13h1m1-5 1 1m4-4v1m6 7h1"/><circle cx="12" cy="14" r="1.5"/>',
  space: '<path d="m12 2 10 5-10 5L2 7Zm-10 10 10 5 10-5M2 17l10 5 10-5"/>',
  shield: '<path d="M12 2 4 5v6c0 5 3 8 8 11 5-3 8-6 8-11V5Z"/>',
  transfer: '<path d="M4 7h16l-4-4m4 14H4l4 4"/>',
  time: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  warning: '<path d="M10.2 4a2 2 0 0 1 3.6 0l8 14a2 2 0 0 1-1.8 3H4a2 2 0 0 1-1.8-3ZM12 9v5m0 3h.01"/>',
  help: '<circle cx="12" cy="12" r="9"/><path d="M9.5 9a2.5 2.5 0 1 1 4 2c-1 .7-1.5 1-1.5 2.3M12 17h.01"/>',
  arrow: '<path d="m6 9 6 6 6-6"/>',
};

function icon(name, extra = '') {
  return `<svg class="line-icon" viewBox="0 0 24 24" aria-hidden="true">${symbols[name]}${extra}</svg>`;
}

// Zero is a valid measurement, including for lifetime used and error totals.
function numberOrNull(value) {
  if (value == null || typeof value === 'boolean' || String(value).trim() === '') return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

function metric(label, value, unit, description, options = {}) {
  return { label, value: numberOrNull(value), unit, description, ...options };
}

function reading({ value, unit, format, alert, note }) {
  let text = (format || fmtCount)(value);
  if (unit === 'bytes') [text, unit] = fmtBytes(value * 512000).split(' ');
  return `<dd>${esc(text)}${unit ? `<span class="nv-unit">${unit}</span>` : ''}
    ${note ? `<span class="nv-note">${esc(note)}</span>` : ''}${alert ? `<span class="nv-alert">${alert}</span>` : ''}</dd>`;
}

function hint(field) {
  return `<dd class="nv-hint">${esc(field.description)}</dd>`;
}

function primary(field) {
  const mark = field.icon === 'shield'
    ? field.value === 0 ? '<path d="m8 12 2.5 2.5L16 9"/>' : '<path d="M12 7v6m0 3h.01"/>'
    : '';
  return `<div class="nv-stat ${field.icon} ${field.alert ? 'nv-attention' : ''}">
    <dt><span class="nv-icon">${icon(field.icon, mark)}</span>${esc(field.label)}</dt>
    ${reading(field)}${hint(field)}
  </div>`;
}

function line(field) {
  return `<div class="nv-line${field.alert ? ' nv-attention' : ''}">
    <dt>${esc(field.label)}</dt>${reading(field)}${hint(field)}
  </div>`;
}

function ioVolume(label, units, action) {
  const count = numberOrNull(units);
  const raw = count == null ? '' : `原始计数 ${fmtCount(count)}，`;
  return metric(label, units, 'bytes', `主机累计${action}的数据量。${raw}每个计数约为 512,000 字节。`);
}

function rawLogs(disk) {
  const sources = [
    ['错误信息日志', 'NVMe Error Information Log', disk.nvme_error_log,
      'error_count 是累计错误数，sqid 和 cid 标识提交队列和命令，status_field 表示状态。lba 和 nsid 对应逻辑块地址和命名空间，elen 或 elog 记录错误数据。'],
    ['自检日志', 'NVMe Self-Test Log', disk.nvme_self_test_log,
      'status 和 type 表示自检状态和类型，self_test_code 是自检代码。lba 和 nsid 分别对应逻辑块地址和命名空间。'],
    ['命名空间', 'NVMe Namespaces', disk.nvme_namespaces, '每个命名空间对应控制器提供的一组逻辑块。'],
  ];
  return sources.filter(([, , data]) => data && Object.keys(data).length).map(([label, title, data, help]) =>
    `<details class="raw-json nv-source" data-log="${title}"><summary>${label}<span>${title}</span></summary>
      <p>${help}</p><pre>${esc(JSON.stringify(data, null, 2))}</pre></details>`
  ).join('');
}

export function renderNvme(disk) {
  const log = disk.nvme || {};
  const name = '<h3 id="nvmeTitle">NVMe 健康日志</h3>';
  if (!Object.keys(log).length) {
    return `<header class="nv-head">${name}</header><div class="empty-inline">此设备没有 NVMe 健康日志。</div>${rawLogs(disk)}`;
  }
  const threshold = numberOrNull(log.available_spare_threshold);
  const spare = numberOrNull(log.available_spare);
  const temperature = numberOrNull(log.temperature) ?? numberOrNull(disk.temperature);
  const warn = state.settings?.temp_warn?.nvme;
  const crit = state.settings?.temp_crit?.nvme;
  const summary = [
    metric('温度', temperature, '°C', numberOrNull(log.temperature) == null
      ? '日志未提供复合温度，此处显示同一块硬盘的 SMART 温度。'
      : '控制器上报的 NVMe 复合温度。', {
      icon: 'temperature', format: n => String(n),
      alert: temperature != null && temperature >= crit ? '高温' : temperature != null && temperature >= warn ? '预警' : '',
    }),
    metric('已用寿命', log.percentage_used, '%', '厂商估算的写入寿命消耗比例。数值越高，已消耗的寿命越多。', {
      icon: 'endurance', alert: Number(log.percentage_used) >= 90 ? '需关注' : '',
    }),
    metric('可用备用空间', spare, '%', '控制器仍可使用的备用块比例，低于设备阈值时固件会告警。', {
      icon: 'space', note: threshold == null ? '' : `阈值 ${threshold}%`,
      alert: spare != null && threshold != null && spare < threshold ? '低于阈值' : '',
    }),
    metric('介质错误', log.media_errors, '次', '介质与数据完整性错误的累计次数。非零时建议检查备份。', {
      icon: 'shield', alert: Number(log.media_errors) > 0 ? '需关注' : '',
    }),
  ];
  const groups = [
    ['读写统计', 'transfer', [
      ioVolume('累计读取量', log.data_units_read, '读取'),
      ioVolume('累计写入量', log.data_units_written, '写入'),
      metric('主机读取命令', log.host_reads, '次', '主机向控制器发送读取命令的次数。'),
      metric('主机写入命令', log.host_writes, '次', '主机向控制器发送写入命令的次数。'),
    ]],
    ['运行与供电', 'time', [
      metric('通电时间', numberOrNull(log.power_on_hours) ?? disk.power_on_hours, '小时', '硬盘累计通电时长，按小时显示。', {format: fmtHours}),
      metric('电源循环', numberOrNull(log.power_cycles) ?? disk.power_cycles, '次', '硬盘累计上电次数。'),
      metric('控制器忙碌时间', log.controller_busy_time, '分钟', '控制器处理主机读写命令的累计时间。'),
      metric('不安全关机', log.unsafe_shutdowns, '次', '断电前没有完成正常关机流程的累计次数。'),
    ]],
    ['告警与错误', 'warning', [
      metric('严重警告位', log.critical_warning, '', '十六进制位图，表示备用空间不足、温度越限、可靠性下降、只读模式或易失内存备份失败等。', {
        format: n => `0x${n.toString(16).padStart(2, '0')}`, alert: Number(log.critical_warning) > 0 ? '有告警' : '',
      }),
      metric('错误日志条目', log.num_err_log_entries, '条', '设备记录的错误日志条目总数，其中可能包含命令错误。'),
      metric('高温告警时间', log.warning_temp_time, '分钟', '设备复合温度达到预警范围的累计时长。'),
      metric('严重高温时间', log.critical_comp_time, '分钟', '设备复合温度达到严重高温范围的累计时长。'),
    ]],
  ];
  const reported = field => field.value != null;
  const missing = [...summary, ...groups.flatMap(([, , fields]) => fields)].filter(f => !reported(f));
  const stats = summary.filter(reported);
  const sections = groups.map(([title, symbol, fields]) => [title, symbol, fields.filter(reported)])
    .filter(([, , fields]) => fields.length);
  const statsHtml = stats.length ? `<dl class="nv-stats">${stats.map(primary).join('')}</dl>` : '';
  const grouped = sections.map(([title, symbol, fields]) => `<section class="nv-group">
    <h4>${icon(symbol)}${title}</h4><dl>${fields.map(line).join('')}</dl></section>`).join('');
  const compact = sections.flatMap(([, , fields]) => fields);
  const table = compact.length > 3 ? `<div class="nv-groups">${grouped}</div>`
    : compact.length ? `<dl class="nv-short">${compact.map(line).join('')}</dl>` : '';
  const unavailable = missing.length ? `<details class="nv-absent" data-log="missing">
    <summary>${missing.length} 项未上报${icon('arrow')}</summary>
    <dl>${missing.map(f => `<div><dt>${esc(f.label)}</dt><dd>${esc(f.description)}</dd></div>`).join('')}</dl>
  </details>` : '';
  return `<header class="nv-head">
    ${name}
    <button type="button" id="nvmeHints" aria-expanded="false" aria-controls="nvmeReadings">
      ${icon('help')}<span>字段说明</span>${icon('arrow')}
    </button>
  </header>
  <div id="nvmeReadings">${statsHtml}${table}${unavailable}</div>
  ${rawLogs(disk)}`;
}
