import { esc, fmtCount } from './core.js';

const scsiDirections = [
  ['read', '读取'],
  ['write', '写入'],
  ['verify', '校验'],
];

const scsiMetrics = [
  ['errors_corrected_by_eccfast', '快速 ECC 校正', '快速 ECC'],
  ['errors_corrected_by_eccdelayed', '延迟 ECC 校正', '延迟 ECC'],
  ['errors_corrected_by_rereads_rewrites', '重读 / 重写校正', '重读/重写'],
  ['total_errors_corrected', '已校正总数', '校正总数'],
  ['correction_algorithm_invocations', '校正调用次数', '校正调用'],
  ['gigabytes_processed', '处理数据量 (GB)', '处理量 (GB)'],
];

const scsiIcons = {
  defects: '<rect x="3" y="4" width="18" height="16" rx="3"/><path d="M3 14h18M7 17h.01M11 17h.01M9 9h6"/>',
  read: '<path d="M12 3v12m-5-5 5 5 5-5M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4"/>',
  write: '<path d="M12 15V3m-5 5 5-5 5 5M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4"/>',
  verify: '<path d="M12 2 4 5v6c0 5 3 8 8 11 5-3 8-6 8-11V5Zm-4 10 2.5 2.5L16 9"/>',
  calendar: '<rect x="3" y="5" width="18" height="16" rx="3"/><path d="M7 3v4m10-4v4M3 10h18M7 14h1m4 0h1m4 0h.1M7 17h1m4 0h1"/>',
  power: '<path d="M12 2v10m-5-7a9 9 0 1 0 10 0"/>',
  load: '<path d="M3 11a9 9 0 0 1 15.5-5L21 9M21 4v5h-5M21 13a9 9 0 0 1-15.5 5L3 15m0 5v-5h5"/>',
  attention: '<circle cx="12" cy="12" r="9"/><path d="M12 7v6m0 4h.01"/>',
  unknown: '<circle cx="12" cy="12" r="9"/><path d="M8 12h8"/>',
};

function scsiIcon(key) {
  return `<svg class="line-icon" viewBox="0 0 24 24" aria-hidden="true">${scsiIcons[key]}</svg>`;
}

// Missing counters must never be displayed as zero. Preserve the device's GB precision.
function scsiValue(value, isVolume = false) {
  if (value == null || !/^\d+(\.\d+)?$/.test(String(value).trim())) return null;
  const [whole, fraction] = String(value).trim().split('.');
  if (!isVolume && fraction !== undefined) return null;
  const integral = whole.length > 15 ? BigInt(whole).toLocaleString('zh-CN') : fmtCount(whole);
  return fraction === undefined ? integral : `${integral}.${fraction}`;
}

function scsiNumber(value, unit = '') {
  return value == null
    ? '<span class="scsi-missing" aria-label="未上报" title="未上报">—</span>'
    : esc(value) + (unit ? `<small>${unit}</small>` : '');
}

function scsiHeadline(key, label, value) {
  const number = scsiValue(value);
  const attention = number !== null && Number(value) > 0;
  return `<div class="scsi-stat scsi-${key}${attention ? ' has-count' : ''}">
    <dt><span class="scsi-symbol">${scsiIcon(number === null ? 'unknown' : attention ? 'attention' : key)}</span>${label}</dt>
    <dd>${scsiNumber(number, key === 'defects' ? '个' : '次')}</dd>
  </div>`;
}

function scsiMatrix(log, byMetric) {
  const rows = byMetric ? scsiMetrics : scsiDirections;
  const columns = byMetric ? scsiDirections : scsiMetrics;
  const heading = columns.map(([, label]) => `<th scope="col">${label}</th>`).join('');
  const body = rows.map(([key, label, short]) => {
    const cells = columns.map(([column]) => {
      const direction = byMetric ? column : key;
      const metric = byMetric ? key : column;
      const value = scsiValue(log[direction]?.[metric], metric === 'gigabytes_processed');
      return `<td${metric === 'total_errors_corrected' ? ' class="scsi-total"' : ''}>${scsiNumber(value)}</td>`;
    }).join('');
    return `<tr><th scope="row">${short ? `<span class="long-name">${label}</span><span class="short-name">${short}</span>` : label}</th>${cells}</tr>`;
  }).join('');
  return `<table class="scsi-matrix ${byMetric ? 'by-metric' : 'by-operation'}" aria-label="读取、写入和校验的纠错统计">
    <thead><tr><th scope="col">纠错统计</th>${heading}</tr></thead>
    <tbody>${body}</tbody>
  </table>`;
}

function scsiCycle(key, label, actual, design) {
  const used = scsiValue(actual);
  const limit = scsiValue(design);
  if (used === null && limit === null) return '';
  return `<div class="scsi-cycle">
    <dt>${scsiIcon(key)}${label}</dt>
    <dd>${scsiNumber(used, '次')}</dd>
    ${limit == null ? '' : `<dd class="scsi-design">设计值 <b>${esc(limit)}</b> 次</dd>`}
  </div>`;
}

export function renderScsi(disk) {
  const scsi = disk.scsi || {};
  const log = scsi.error_counter_log || {};
  const cycles = scsi.start_stop_cycle_counter || {};
  const date = [
    cycles.year_of_manufacture && `${cycles.year_of_manufacture} 年`,
    cycles.week_of_manufacture && `第 ${cycles.week_of_manufacture} 周`,
  ].filter(Boolean).join(' ');
  const head = `<header class="scsi-head">
    <h3 id="scsiTitle">SCSI 错误计数</h3>
    ${date ? `<span class="scsi-date">${scsiIcon('calendar')}<span>制造时间</span> ${esc(date)}</span>` : ''}
  </header>`;
  const hasSummary = scsiValue(scsi.grown_defect_list) != null ||
    scsiDirections.some(([key]) => scsiValue(log[key]?.total_uncorrected_errors) != null);
  const summary = hasSummary ? `<dl class="scsi-stats">
    ${scsiHeadline('defects', '已增长缺陷', scsi.grown_defect_list)}
    ${scsiDirections.map(([key, label]) => scsiHeadline(key, label + '未校正错误', log[key]?.total_uncorrected_errors)).join('')}
  </dl>` : '';
  const hasData = scsiDirections.some(([key]) => scsiMetrics.some(([field]) => log[key]?.[field] != null));
  // Both orientations use the same cells and native table headers. CSS exposes one at a time.
  const matrix = hasData ? `<div class="scsi-comparison">
    ${scsiMatrix(log, false)}${scsiMatrix(log, true)}
  </div>` : '';
  const activity = scsiCycle('power', '累计启停', cycles.accumulated_start_stop_cycles,
    cycles.specified_cycle_count_over_device_lifetime) +
    scsiCycle('load', '累计加载 / 卸载', cycles.accumulated_load_unload_cycles,
      cycles.specified_load_unload_count_over_device_lifetime);
  const footer = activity ? `<dl class="scsi-cycles">${activity}</dl>` : '';
  return head + (summary + matrix + footer || '<div class="empty-inline">此设备没有可显示的 SCSI 错误计数。</div>');
}
