import { esc, fmtCount } from './core.js';

// Attribute numbers vary by firmware. Match the reported meaning, never an ID alone.
function counterType(name) {
  const key = String(name || '').toLowerCase().replace(/[\s_-]/g, '');
  if (/^(?:numberof)?unsafeshutdown(?:s|count|cnt|ct)?$/.test(key)) return 'unsafe';
  if (/^(?:numberof)?(?:unexpected|unexpect|unsafe)power(?:loss|off)(?:es|s|count|cnt|ct|events)?$/.test(key)) return 'loss';
  if (/^(?:poweroffretract|emergencyretract(?:cycle)?)(?:s|count|cnt|ct)?$/.test(key)) return 'retract';
  if (key === 'numberofhighpriorityunloadevents') return 'unload';
  return null;
}

function countValue(value) {
  if (typeof value === 'string' && /^(?:\d+|\d{1,3}(?:,\d{3})+)$/.test(value.trim())) {
    value = Number(value.replace(/,/g, ''));
  }
  return Number.isSafeInteger(value) && value >= 0 ? value : null;
}

export function shutdownAttributeHelp(name) {
  const type = counterType(name);
  if (type === 'unsafe') return '设备记录的不安全关机次数。';
  if (type === 'loss') return '设备记录的意外断电次数，在设备信息中作为不安全关机的计数来源。';
  if (type === 'retract' || type === 'unload') return '磁头回缩可能由断电或硬盘保护机制触发，仅作参考，不能据此确定不安全关机次数。';
  return '';
}

export function shutdownReading(disk, report = '') {
  const counters = new Map();
  function add(name, value, source) {
    const type = counterType(name);
    const count = countValue(value);
    if (type && count !== null && !counters.has(type)) {
      counters.set(type, { count, source, name });
    }
  }

  for (const attr of disk.attributes || []) {
    add(attr.name, attr.raw ?? attr.raw_string, `SMART ${attr.id}`);
  }
  for (const [name, value] of Object.entries(disk.raw || {})) {
    add(name.replace(/^(scsi|ata)_/i, ''), value, 'SMART 日志');
  }
  // Reuse the current disk's existing smartctl -x output, without another device read.
  for (const line of report.split(/\r?\n/)) {
    const labeled = line.match(/^\s*([A-Za-z _-]+):\s*([\d,]+)\s*$/);
    if (labeled) add(labeled[1], labeled[2], '完整报告');
    const statistic = line.match(/^\s*0x[\da-f]+\s+0x[\da-f]+\s+\d+\s+([\d,]+)\s+[A-Z-]+\s+([A-Za-z _-]+)\s*$/i);
    if (statistic) add(statistic[2], statistic[1], '设备统计');
  }

  // Multiple labels can describe the same events. Never add counts together.
  const direct = counters.get('unsafe') || counters.get('loss');
  if (direct) {
    const origin = counters.has('unsafe') ? '不安全关机' : '意外断电';
    return {
      count: direct.count,
      note: `${direct.source} · ${origin}`,
      help: `读取 ${direct.name} 的累计次数。该值由硬盘固件记录，统计范围取决于设备。`,
    };
  }
  const reference = counters.get('retract') || counters.get('unload');
  return {
    count: null,
    note: reference ? `${reference.source} · 磁头回缩 ${fmtCount(reference.count)} 次（参考）` : '',
    help: reference ? shutdownAttributeHelp(reference.name)
      : '当前硬盘没有提供独立的不安全关机或意外断电计数。通电、启停和加载卸载次数不能用于推算。',
  };
}

export function renderShutdown(disk, report) {
  const row = document.getElementById('hddShutdown');
  if (!row || disk?.kind !== 'hdd') return;
  const { count, note, help } = shutdownReading(disk, report);
  row.title = help;
  row.innerHTML = `<span>不安全关机次数</span>
    <strong>${count === null ? '未上报' : `${fmtCount(count)} 次`}</strong>
    ${note ? `<small class="shutdown-source">${esc(note)}</small>` : ''}
    <small class="spec-desc">${esc(help)}</small>`;
}
