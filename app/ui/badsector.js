import { $, state, esc, setText, fmtBytes, fmtCount, fmtDuration, api, toast } from './core.js';
import { testHeader, mountTestView, pickerIcon } from './picker.js';
import { confirmDialog, confirmDestructiveDialog } from './dialogs.js';
import { loadOverview } from './overview.js';

const BAD_UNIT = { cylinder: '柱面', sector: '扇区', mb: '容量(MB)' };
const BAD_CLASS = {
  excellent: '优秀', good: '良好', normal: '正常', fair: '一般',
  poor: '欠佳', serious: '严重', damaged: '损坏',
};
const BAD_STATUS = {
  running: '运行中', completed: '已完成', aborted: '已中止', failed: '失败',
};
const BLOCK_BIN_LABELS = {
  lt3: '<3ms', lt10: '<10ms', lt50: '<50ms',
  lt150: '<150ms', lt500: '<500ms', ge500: '>=500ms',
};
const BLOCK_ERROR_LABELS = {
  err: 'ERR', time: 'TIME', unc: 'UNC', idnf: 'IDNF', abrt: 'ABRT', amnf: 'AMNF',
};

function badUnitMax(unit, geo) {
  const g = geo || {};
  if (unit === 'sector') return Math.max(0, Number(g.total_sectors || 1) - 1);
  if (unit === 'mb') return Math.max(0, Number(g.total_mb || 1) - 1);
  return Math.max(0, Number(g.total_cylinders || 1) - 1);
}
function badUnitRange(unit, geo) {
  return `0–${fmtCount(badUnitMax(unit, geo))} ${BAD_UNIT[unit] || unit}`;
}
function badThresholdText(b) {
  const value = Number(b) > 0 ? Number(b) : 480;
  const bounds = [value / 5, value, value * 2, value * 3, value * 4, value * 6];
  return `DiskGenius 阶梯：优秀≤${bounds[0].toFixed(1)} / 良好≤${bounds[1].toFixed(1)} / 正常≤${bounds[2].toFixed(1)} / 一般≤${bounds[3].toFixed(1)} / 欠佳≤${bounds[4].toFixed(1)} / 严重≤${bounds[5].toFixed(1)} ms；损坏=读错误/超时（超过 6B 的成功慢读仍归严重）。`;
}
function badTargetCount(scan, includeSlow) {
  if (!scan) return 0;
  const details = Array.isArray(scan.details) ? scan.details : [];
  const threshold = Number(scan.slow_threshold_ms || 0);
  return details.filter((d) => d && d.repair !== 'repaired'
    && (d.bad === true || (includeSlow && threshold > 0 && Number(d.elapsed_ms || 0) >= threshold))).length;
}
function badDetailsHtml(details, truncated) {
  const list = Array.isArray(details) ? details : [];
  if (!list.length) return `<div class="empty-inline">没有发现坏道/慢磁道。</div>`;
  const shown = list.slice(0, 200);
  const rows = shown.map((d) => {
    const level = BAD_CLASS[d.class] || d.class || '--';
    const badSectors = Number(d.bad_sector_count || 0);
    const repair = d.repair === 'repaired' ? '已修复' : d.repair === 'failed' ? '修复失败' : '—';
    return `<tr>
      <td class="num">${esc(d.cylinder)}</td>
      <td class="mono">${esc(d.lba_start)}</td>
      <td class="num">${esc(d.sectors)}</td>
      <td class="num">${esc(Number(d.elapsed_ms || 0).toFixed(2))}</td>
      <td class="${d.bad ? 'st-failed' : ''}">${esc(level)}</td>
      <td class="num">${badSectors ? esc(fmtCount(badSectors)) : '—'}</td>
      <td class="${d.repair === 'failed' ? 'st-failed' : ''}">${esc(repair)}</td>
    </tr>`;
  }).join('');
  const more = list.length > shown.length || truncated
    ? `<div class="empty-inline">仅显示前 200 条异常柱面；完整结果请保存报表。</div>` : '';
  return `<div class="table-wrap"><table class="data-table bad-detail-table">
    <thead><tr><th scope="col" class="num">柱面</th><th scope="col">起始 LBA</th><th scope="col" class="num">扇区数</th><th scope="col" class="num">耗时 ms</th><th scope="col">级别</th><th scope="col" class="num">坏扇区</th><th scope="col">修复情况</th></tr></thead>
    <tbody>${rows}</tbody></table></div>${more}`;
}
function badSectorPolicyHtml(status, latest, targets) {
  const usage = status.usage || {};
  if (usage.blocked) {
    return `<div class="surface-policy danger"><strong>坏道修复已锁定</strong><span>${esc((usage.reasons || []).join('；') || '磁盘正在使用')}；只读检测仍可执行。</span></div>`;
  }
  if (!status.destructive_password_configured) {
    return `<div class="surface-policy warn"><strong>坏道修复需要破坏性测试口令</strong><span>请先到 <a href="#/settings">设置</a> 设置口令。检测只读，不需要口令。</span></div>`;
  }
  if (!latest) {
    return `<div class="surface-policy info"><strong>还没有检测结果</strong><span>先执行坏道检测；完成后可对损坏柱面写入 0 修复。</span></div>`;
  }
  if (!targets) {
    return `<div class="surface-policy info"><strong>没有可修复目标</strong><span>检测结果中没有损坏柱面${state.badsectorIncludeSlow ? '或达到阈值的慢磁道' : ''}。</span></div>`;
  }
  return `<div class="surface-policy danger"><strong>修复将覆盖原有数据</strong><span>将向 ${fmtCount(targets)} 个目标柱面写入全 0，并回读验证；会破坏这些柱面上的数据。</span></div>`;
}
function badSectorPanelHtml(status, disk) {
  const geo = status.geometry || {};
  const active = status.active || null;
  const other = status.other_active || null;
  const latest = status.latest || null;
  const cur = active || latest;
  const busy = state.badsectorBusy || state.blockreadBusy;
  const phase = cur ? String(cur.phase || 'detect') : 'detect';
  const unit = cur && cur.unit ? cur.unit : 'cylinder';
  const max = badUnitMax(unit, geo);
  const startValue = cur ? Number(cur.start_value ?? 0) : 0;
  const endValue = cur ? Number(cur.end_value ?? max) : max;
  const timeout = cur ? Number(cur.timeout_ms ?? 3000) : 3000;
  const defaultB = Number(status.default_b_ms || 480);
  const bValue = cur && Number(cur.b_ms) > 0 ? Number(cur.b_ms) : defaultB;
  const slowDefault = Math.round(bValue * 4);
  const slowMs = cur && Number(cur.slow_threshold_ms) > 0 ? Number(cur.slow_threshold_ms) : slowDefault;
  const thresholdText = badThresholdText(bValue);
  const accurate = Boolean(cur && cur.accurate);
  const preventSleep = cur ? Boolean(cur.prevent_sleep) : true;
  const counts = cur && cur.counts ? cur.counts : {};
  const targets = badTargetCount(latest, state.badsectorIncludeSlow);
  const blockActive = Boolean(state.blockread && (state.blockread.active || state.blockread.other_active));
  const locked = Boolean(active || other || busy || blockActive);
  const repairBlocked = !status.write_allowed || !targets || locked;
  const detectionPhase = phase === 'detect';
  const total = detectionPhase ? Number(cur?.total_cylinders || 0) : Number(cur?.repair_total_cylinders || 0);
  const done = detectionPhase ? Number(cur?.cylinders_done || 0) : Number(cur?.repair_cylinders_done || 0);
  const pct = total > 0 ? Math.max(0, Math.min(100, done / total * 100)) : (cur && cur.status === 'completed' ? 100 : 0);
  const statusLabel = `${BAD_STATUS[cur?.status] || '未检测'}${cur ? ` · ${phase === 'repair' ? '修复' : '检测'}` : ''}`;
  const unitOptions = Object.keys(BAD_UNIT).map((v) => `<option value="${v}"${v === unit ? ' selected' : ''}>${esc(BAD_UNIT[v])}</option>`).join('');
  const reportLink = latest
    ? `<a class="btn ghost small" href="/api/badsector/report?disk=${encodeURIComponent(disk.id)}">保存报表</a>`
    : `<button class="btn ghost small" type="button" disabled>保存报表</button>`;
  return `
    <section class="panel badsector-panel" id="badSectorPanel">
      <div class="panel-head">
        <div>
              <h3>${esc(disk.model || '坏道检测')}</h3>
          <p>${esc(disk.device || '')} · ${esc(fmtBytes(disk.size))} · 按柱面顺序读取、七档耗时分级；修复为写入全 0 后回读验证。</p>
        </div>
        <span class="panel-tag">BAD SECTOR</span>
      </div>
      ${badSectorPolicyHtml(status, latest, targets)}
      ${latest && !(Number(latest.b_ms) > 0) ? `<div class="surface-policy warn"><strong>这是旧版占位阈值结果</strong><span>旧算法使用 5/10/20/50/200/1000 ms，不能按 DiskGenius 阶梯解读；请重新检测。</span></div>` : ''}
      ${active ? `<div class="surface-policy info"><strong>${phase === 'repair' ? '坏道修复进行中' : '坏道检测进行中'}</strong><span>当前页面实时显示进度；停止会等待当前柱面完成。</span></div>` : ''}
      ${other ? `<div class="surface-policy warn"><strong>另一块硬盘正在执行坏道任务</strong><span>完成或停止后可在此盘启动检测/修复。</span></div>` : ''}
      ${blockActive ? '<div class="surface-policy info"><strong>LBA 块读进行中</strong><span>完成或停止块读后才能检测或修复。</span></div>' : ''}
      <div class="surface-controls bad-controls">
        <label class="surface-field"><span>范围单位</span><select id="badUnit">${unitOptions}</select></label>
        <label class="surface-field"><span>起始</span><input id="badStart" type="number" min="0" step="1" value="${esc(startValue)}"></label>
        <label class="surface-field"><span>结束</span><input id="badEnd" type="number" min="0" step="1" value="${esc(endValue)}"></label>
        </div>
      <details class="scan-notes scan-options" ${active ? '' : 'open'}>
        <summary>检测阈值与选项</summary>
        <div class="surface-controls bad-controls">
        <label class="surface-field"><span>基准 B（ms）</span><input id="badBMs" type="number" min="1" max="15000" step="1" value="${esc(bValue)}"></label>
        <label class="surface-field"><span>超时时间（ms）</span><input id="badTimeout" type="number" min="50" max="60000" step="1" value="${esc(timeout)}"></label>
        <label class="surface-field"><span>慢磁道阈值（ms，默认 4B）</span><input id="badSlowMs" type="number" min="0" max="60000" step="1" value="${esc(slowMs)}"></label>
        <label class="check-line bad-check"><input id="badAccurate" type="checkbox"${accurate ? ' checked' : ''}><span>报告准确扇区号（较慢）</span></label>
        <label class="check-line bad-check"><input id="badPreventSleep" type="checkbox"${preventSleep ? ' checked' : ''}><span>检测时阻止系统睡眠</span></label>
        <label class="check-line bad-check"><input id="badIncludeSlow" type="checkbox"${state.badsectorIncludeSlow ? ' checked' : ''}><span>修复时包括慢磁道</span></label>
      </div>
      </details>
      <p class="surface-hint" id="badRangeHint">范围 ${esc(badUnitRange(unit, geo))} · 按柱面读取；准确扇区号发现坏柱面时按 512B 复核。超时时间用于分级判定，Linux 同步读无法中断卡死的 I/O。</p>
      <p class="surface-hint" id="badThresholdHint">${esc(thresholdText)}</p>
      <div class="surface-actions bad-actions">
        <button class="btn primary small" id="badStartBtn" type="button" data-bad-action="start" ${locked ? 'disabled' : ''}>开始检测</button>
        <button class="btn ghost small" id="badStopBtn" type="button" data-bad-action="stop" ${active ? '' : 'disabled'}>停止</button>
        <button class="btn danger small" id="badRepairBtn" type="button" data-bad-action="repair" ${repairBlocked ? 'disabled' : ''}>尝试修复${targets ? ` (${fmtCount(targets)})` : ''}</button>
        ${reportLink}
        <button class="btn ghost small" id="badClearBtn" type="button" data-bad-action="clear" ${(active || other || busy || !latest) ? 'disabled' : ''}>复位</button>
      </div>
      <div class="surface-progress">
        <div class="surface-progress-head">
          <div><strong id="badStatusText">${esc(statusLabel)}</strong><span id="badProgressText">${done ? `${fmtCount(done)} / ${fmtCount(total || 0)}` : esc(cur?.message || '等待检测')}</span></div>
          <strong id="badPercent">${total > 0 ? `${pct.toFixed(1)}%` : (cur ? '--' : '--')}</strong>
        </div>
        <div class="surface-progress-track" role="progressbar" aria-label="检测进度" aria-valuenow="${pct.toFixed(1)}"><span id="badProgressFill" style="width:${pct.toFixed(2)}%"></span></div>
        <div class="surface-stats">
          ${['excellent', 'good', 'normal', 'fair', 'poor', 'serious', 'damaged'].map((key) => `<div><span>${esc(BAD_CLASS[key])}</span><strong id="badCount-${key}">${fmtCount(counts[key] || 0)}</strong></div>`).join('')}
        </div>
        <div class="surface-stats bad-speed-row">
          <div><span>读取速度</span><strong>${cur && Number(cur.speed_bps) > 0 ? `${(Number(cur.speed_bps) / 1e9).toFixed(2)} GB/s` : '--'}</strong></div>
          <div><span>当前柱面</span><strong>${cur && cur.current_cylinder !== null && cur.current_cylinder !== undefined ? esc(cur.current_cylinder) : '--'}</strong></div>
          <div><span>修复目标</span><strong>${fmtCount(targets)}</strong></div>
          <div><span>已修复 / 失败</span><strong>${fmtCount(cur?.repaired_count || 0)} / ${fmtCount(cur?.repair_failed_count || 0)}</strong></div>
        </div>
      </div>
      <div class="bad-details">
        <div class="subhead">异常柱面</div>
        ${badDetailsHtml(cur && cur.details, cur && cur.details_truncated)}
      </div>
    </section>`;
}
function blockReadDetailsHtml(details) {
  const list = Array.isArray(details) ? details : [];
  if (!list.length) return `<div class="empty-inline">没有异常块（ERR/TIME/>=500ms）。</div>`;
  const shown = list.slice(0, 200);
  const rows = shown.map((d) => `<tr>
    <td class="mono">${esc(d.lba)}</td>
    <td class="num">${esc(fmtCount(d.length || 0))}</td>
    <td class="num">${esc(Number(d.elapsed_ms || 0).toFixed(2))}</td>
    <td class="${d.type === 'ERR' || d.type === 'TIME' ? 'st-failed' : ''}">${esc(d.type || '')}</td>
    <td>${esc(BLOCK_BIN_LABELS[d.bin] || d.bin || '')}</td>
    <td class="mono">${esc((d.error || '').slice(0, 80))}</td>
  </tr>`).join('');
  return `<div class="table-wrap"><table class="data-table bad-detail-table">
    <thead><tr><th scope="col">LBA</th><th scope="col" class="num">字节</th><th scope="col" class="num">耗时 ms</th><th scope="col">类型</th><th scope="col">档位</th><th scope="col">错误</th></tr></thead>
    <tbody>${rows}</tbody></table></div>${list.length > shown.length ? `<div class="empty-inline">仅显示前 200 条异常块。</div>` : ''}`;
}
function blockReadPanelHtml(status, disk) {
  const geo = status.geometry || {};
  const active = status.active || null;
  const other = status.other_active || null;
  const latest = status.latest || null;
  const cur = active || latest;
  const busy = state.blockreadBusy || state.badsectorBusy;
  const dgActive = Boolean(state.badsector && (state.badsector.active || state.badsector.other_active));
  const startBlocked = Boolean(active || other || busy || dgActive);
  const totalSectors = Number(geo.total_sectors || cur?.total_sectors || 0);
  const startLba = active ? Number(active.start_lba ?? 0) : 0;
  const endLba = active ? Number(active.end_lba ?? Math.max(0, totalSectors - 1)) : Math.max(0, totalSectors - 1);
  const lastRange = latest && !active ? `上次结果 LBA ${fmtCount(latest.start_lba)}–${fmtCount(latest.end_lba)}；` : '';
  const timeoutMs = cur ? Number(cur.timeout_ms ?? 3000) : 3000;
  const blockSize = cur ? Number(cur.block_size ?? 131072) : 131072;
  const bins = (cur && cur.bins) || {};
  const errors = (cur && cur.errors) || {};
  const totalBlocks = Number(cur?.total_blocks || 0);
  const blocksDone = Number(cur?.blocks_done || 0);
  const totalBytes = Number(cur?.total_bytes || 0);
  const bytesDone = Number(cur?.bytes_done || 0);
  const pct = totalBlocks > 0 ? Math.max(0, Math.min(100, blocksDone / totalBlocks * 100)) : (cur?.status === 'completed' ? 100 : 0);
  const speed = Number(cur?.speed_bps || 0);
  const eta = Number(cur?.eta_seconds || 0);
  const statusLabel = `${BAD_STATUS[cur?.status] || '未测试'}${cur ? ' · LBA 块读' : ''}`;
  const reportLink = latest
    ? `<a class="btn ghost small" href="/api/blockread/report?disk=${encodeURIComponent(disk.id)}">保存报表</a>`
    : `<button class="btn ghost small" type="button" disabled>保存报表</button>`;
  return `
    <section class="panel blockread-panel" id="blockReadPanel">
      <div class="panel-head">
        <div>
              <h3>${esc(disk.model || 'LBA 块级读测')}</h3>
          <p>${esc(disk.device || '')} · ${esc(fmtBytes(disk.size))} · 128 KiB / 块、512B LBA、六档绝对延迟；只读，不写盘。</p>
        </div>
        <span class="panel-tag">BLOCK READ</span>
      </div>
      <div class="surface-policy info"><strong>只读块级读测</strong><span>128 KiB/块；统计 &lt;3 / &lt;10 / &lt;50 / &lt;150 / &lt;500 / &gt;=500ms；ERR/TIME 可检测，UNC/IDNF/ABRT/AMNF 需 SG_IO，目前显示 0。不会尝试修复。</span></div>
      ${active ? `<div class="surface-policy info"><strong>LBA 块级读测进行中</strong><span>停止会等待当前块完成；可在其他页面继续查看。</span></div>` : ''}
      ${other ? `<div class="surface-policy warn"><strong>另一块硬盘正在执行块级读测</strong><span>完成或停止后才能启动新的块级读测。</span></div>` : ''}
      ${dgActive ? `<div class="surface-policy warn"><strong>坏道柱面任务正在运行</strong><span>完成或停止后可启动块级读测。</span></div>` : ''}
      <div class="surface-controls bad-controls">
        <label class="surface-field"><span>起始 LBA（512B 扇区）</span><input id="blockStartLba" type="number" min="0" max="${Math.max(0, totalSectors - 1)}" step="1" value="${esc(startLba)}"></label>
        <label class="surface-field"><span>结束 LBA（含）</span><input id="blockEndLba" type="number" min="0" max="${Math.max(0, totalSectors - 1)}" step="1" value="${esc(endLba)}"></label>
        <label class="surface-field"><span>超时时间（ms）</span><input id="blockTimeout" type="number" min="50" max="60000" step="1" value="${esc(timeoutMs)}"></label>
        <label class="surface-field"><span>块大小（bytes）</span><input value="${esc(blockSize)}" disabled></label>
      </div>
      <p class="surface-hint" id="blockRangeHint">LBA 范围 ${esc(fmtCount(startLba))}–${esc(fmtCount(endLba))} / ${esc(fmtCount(totalSectors))} · 每块 ${esc(fmtCount(blockSize))} B（${esc((blockSize / 1024).toFixed(0))} KiB）；逻辑扇区 512B。${esc(lastRange)}新测试默认全盘，可手动改范围或点“全盘”。</p>
      <div class="surface-actions bad-actions">
        <button class="btn primary small" id="blockStartBtn" type="button" data-block-action="start" ${startBlocked ? 'disabled' : ''}>开始块读（只读）</button>
        <button class="btn ghost small" id="blockStopBtn" type="button" data-block-action="stop" ${active ? '' : 'disabled'}>停止</button>
        <button class="btn ghost small" id="blockFullBtn" type="button" data-block-action="full" ${startBlocked ? 'disabled' : ''}>全盘</button>
        ${reportLink}
        <button class="btn ghost small" id="blockClearBtn" type="button" data-block-action="clear" ${(active || other || busy || !latest) ? 'disabled' : ''}>复位</button>
      </div>
      <div class="surface-progress">
        <div class="surface-progress-head">
          <div><strong id="blockStatusText">${esc(statusLabel)}</strong><span id="blockProgressText">${cur ? `LBA ${fmtCount(cur.current_lba || startLba)} / ${fmtCount(totalSectors)} · ${fmtCount(blocksDone)} / ${fmtCount(totalBlocks)} 块` : '等待块级读测'}</span></div>
          <strong id="blockPercent">${totalBlocks > 0 ? `${pct.toFixed(1)}%` : '--'}</strong>
        </div>
        <div class="surface-progress-track" role="progressbar" aria-label="检测进度" aria-valuenow="${pct.toFixed(1)}"><span id="blockProgressFill" style="width:${pct.toFixed(2)}%"></span></div>
        <div class="surface-stats">
          ${Object.keys(BLOCK_BIN_LABELS).map((key) => `<div><span>${esc(BLOCK_BIN_LABELS[key])}</span><strong id="blockBin-${key}">${fmtCount(bins[key] || 0)}</strong></div>`).join('')}
        </div>
        <div class="surface-stats bad-speed-row">
          ${Object.keys(BLOCK_ERROR_LABELS).map((key) => `<div><span>${esc(BLOCK_ERROR_LABELS[key])}</span><strong id="blockErr-${key}" class="${Number(errors[key] || 0) ? 'st-failed' : ''}">${fmtCount(errors[key] || 0)}</strong></div>`).join('')}
        </div>
        <div class="surface-stats bad-speed-row">
          <div><span>读取速度</span><strong>${speed > 0 ? `${(speed / 1e6).toFixed(1)} MB/s` : '--'}</strong></div>
          <div><span>预计剩余</span><strong>${eta > 0 ? esc(fmtDuration(eta)) : '--'}</strong></div>
          <div><span>当前 LBA</span><strong>${cur && cur.current_lba !== null && cur.current_lba !== undefined ? esc(fmtCount(cur.current_lba)) : '--'}</strong></div>
          <div><span>已读 / 总量</span><strong>${fmtBytes(bytesDone)} / ${fmtBytes(totalBytes)}</strong></div>
        </div>
      </div>
      <div class="bad-details">
        <div class="subhead">异常块（ERR / TIME / &gt;=500ms）</div>
        ${blockReadDetailsHtml(cur && cur.details)}
      </div>
    </section>`;
}
function renderBadSectorPage() {
  const view = $('#viewBadSector');
  if (!view) return;
  const disks = (state.overview && state.overview.disks) || [];
  const selectedId = state.badsectorDiskId || state.diskId;
  const selected = disks.find((d) => d.id === selectedId);
  const isBlock = state.badMode === 'block';
  const modeData = isBlock ? state.blockread : state.badsector;
  const modeError = isBlock ? state.blockreadError : state.badsectorError;
  const head = testHeader(disks, selected, 'bad');
  const modeTabs = (disks.length && selected) ? `<div class="bad-mode-tabs" role="group" aria-label="坏道检测模式">
    <button class="bad-mode-tab${!isBlock ? ' active' : ''}" type="button" data-bad-mode="dg" aria-pressed="${!isBlock}">${pickerIcon('cylinder')}DiskGenius 柱面</button>
    <button class="bad-mode-tab${isBlock ? ' active' : ''}" type="button" data-bad-mode="block" aria-pressed="${isBlock}">${pickerIcon('block')}LBA 块读（128 KiB）</button>
  </div>` : '';
  let body;
  if (!state.overview && modeError) {
    body = `<section class="panel"><div class="empty-inline error-text">${esc(modeError)}</div></section>`;
  } else if (!state.overview) {
    body = `<section class="panel"><div class="empty-inline">正在读取硬盘列表…</div></section>`;
  } else if (!disks.length) {
    body = `<section class="panel"><div class="empty-state"><h3>没有发现可检测的硬盘</h3><p>请确认 NAS 已安装 smartmontools，并且应用以 root 身份运行。</p></div></section>`;
  } else if (modeError) {
    body = `<section class="panel"><div class="empty-inline">读取 ${esc(selected ? `${selected.device} · ${selected.model || ''}` : '硬盘')} ${isBlock ? '块级读测' : '坏道检测'}状态失败：${esc(modeError)}</div></section>`;
  } else if (!modeData) {
    body = `<section class="panel"><div class="empty-inline">正在读取 ${esc(selected ? `${selected.device} · ${selected.model || ''}` : '所选硬盘')} 的${isBlock ? '块级读测' : '坏道检测'}状态…</div></section>`;
  } else if (!selected) {
    body = `<section class="panel"><div class="empty-inline">请选择一块硬盘。</div></section>`;
  } else if (isBlock) {
    body = blockReadPanelHtml(state.blockread, selected);
  } else {
    body = badSectorPanelHtml(state.badsector, selected);
  }
  mountTestView(view, head + modeTabs + body);
  if (selected && (state.badsector || state.blockread)) {
    if (!isBlock && state.badsector) updateBadSectorButtons();
    startBadSectorPollingIfNeeded();
  } else {
    stopBadSectorPolling();
  }
}
export async function loadBadSectorPage(preferredId, silent) {
  const page = state.routeId;
  if (!state.overview) await loadOverview(false);
  if (page !== state.routeId) return;
  if (!state.overview) {
    state.badsectorDiskId = null;
    state.badsector = null;
    state.blockread = null;
    state.badsectorError = '无法读取硬盘列表';
    state.blockreadError = '无法读取硬盘列表';
    state.badsectorLoadingId = null;
    renderBadSectorPage();
    return;
  }
  const disks = (state.overview && state.overview.disks) || [];
  let selected = preferredId || state.badsectorDiskId || (disks[0] && disks[0].id) || null;
  // A stale link must never silently select a different disk.
  if (selected && !disks.some(d => d.id === selected)) selected = null;
  if (!selected) {
    state.badsectorDiskId = null;
    state.badsector = null;
    state.blockread = null;
    state.badsectorError = disks.length ? '目标硬盘不可用，请重新选择硬盘' : null;
    state.blockreadError = disks.length ? '目标硬盘不可用，请重新选择硬盘' : null;
    state.badsectorLoadingId = null;
    renderBadSectorPage();
    return;
  }
  state.badsectorDiskId = selected;
  state.badsectorLoadingId = selected;
  state.badsectorError = null;
  state.blockreadError = null;
  state.badsector = null;
  state.blockread = null;
  state.badsectorIncludeSlow = false;
  renderBadSectorPage();
  try {
    const [dg, br] = await Promise.all([
      api(`/api/badsector/status?disk=${encodeURIComponent(selected)}`),
      api(`/api/blockread/status?disk=${encodeURIComponent(selected)}`),
    ]);
    if (page !== state.routeId || state.badsectorDiskId !== selected) return;
    state.badsector = dg;
    state.blockread = br;
    renderBadSectorPage();
  } catch (err) {
    if (page !== state.routeId || state.badsectorDiskId !== selected) return;
    state.badsectorError = err.message;
    state.blockreadError = err.message;
    renderBadSectorPage();
    if (!silent) toast(err.message, 'error');
  } finally {
    if (page === state.routeId && state.badsectorLoadingId === selected) state.badsectorLoadingId = null;
  }
}
function updateBadSectorButtons() {
  const s = state.badsector;
  if (!s) return;
  const btn = $('#badRepairBtn');
  if (!btn) return;
  const targets = badTargetCount(s.latest, state.badsectorIncludeSlow);
  const active = Boolean(s.active || s.other_active || state.badsectorBusy || state.blockread?.active || state.blockread?.other_active || state.blockreadBusy);
  btn.disabled = active || !s.write_allowed || targets === 0;
  btn.textContent = `尝试修复${targets ? ` (${fmtCount(targets)})` : ''}`;
  if (targets === 0) btn.title = '没有可修复的坏道/慢磁道；请先检测';
  else if (!s.write_allowed) btn.title = '需要破坏性测试口令，且磁盘必须未挂载/未使用';
  else btn.title = '';
  const clear = $('#badClearBtn');
  if (clear) clear.disabled = active || !s.latest;
}
export function stopBadSectorPolling() {
  if (state.badsectorTimer) {
    clearInterval(state.badsectorTimer);
    state.badsectorTimer = null;
  }
}
function startBadSectorPollingIfNeeded() {
  const s = state.badsector;
  const b = state.blockread;
  const active = Boolean((s && (s.active || s.other_active)) || (b && (b.active || b.other_active)));
  if (active && state.view === 'badsector' && state.badsectorDiskId) {
    if (!state.badsectorTimer) state.badsectorTimer = setInterval(refreshBadSectorStatus, 1000);
  } else {
    stopBadSectorPolling();
  }
}
export async function refreshBadSectorStatus() {
  const page = state.routeId;
  if (document.hidden || state.blockreadBusy || state.badsectorBusy || state.badsectorLoadingId || !$('#modal').classList.contains('hidden')) return;
  if (state.badsectorLoading || state.view !== 'badsector' || !state.badsectorDiskId) return;
  const diskId = state.badsectorDiskId;
  state.badsectorLoading = true;
  try {
    const [dg, br] = await Promise.all([
      api(`/api/badsector/status?disk=${encodeURIComponent(diskId)}`),
      api(`/api/blockread/status?disk=${encodeURIComponent(diskId)}`),
    ]);
    if (page !== state.routeId || state.badsectorDiskId !== diskId || state.badsectorLoadingId || state.badsectorBusy || state.blockreadBusy) return;
    const sameTask = (old, next) => Boolean(old?.active) === Boolean(next.active)
      && Boolean(old?.other_active) === Boolean(next.other_active)
      && old?.write_allowed === next.write_allowed
      && old?.destructive_password_configured === next.destructive_password_configured
      && JSON.stringify(old?.usage) === JSON.stringify(next.usage);
    const stable = sameTask(state.badsector, dg) && sameTask(state.blockread, br);
    state.badsector = dg;
    state.blockread = br;
    const disk = state.overview?.disks.find(d => d.id === diskId);
    const view = $('#viewBadSector');
    // Update result regions only, preserving form edits, focus and picker position.
    if (stable && disk && $('.surface-progress', view)) {
      const next = document.createElement('template');
      next.innerHTML = state.badMode === 'block' ? blockReadPanelHtml(br, disk) : badSectorPanelHtml(dg, disk);
      for (const sel of ['.surface-progress', '.bad-details']) {
        const region = $(sel, view);
        const scroll = $('.table-wrap', region)?.scrollLeft || 0;
        region.replaceWith($(sel, next.content));
        if (scroll) $('.bad-details .table-wrap', view)?.scrollTo(scroll, 0);
      }
    } else renderBadSectorPage();
    startBadSectorPollingIfNeeded();
  } catch (e) {
    if (page === state.routeId) setText(state.badMode === 'block' ? '#blockStatusText' : '#badStatusText', '进度更新失败，正在重试…');
  } finally {
    state.badsectorLoading = false;
  }
}
async function startBadDetection() {
  const page = state.routeId;
  if (!state.badsector || state.badsectorBusy || state.blockreadBusy || state.blockread?.active || state.blockread?.other_active) return;
  const unit = ($('#badUnit') || {}).value || 'cylinder';
  const start = Number(($('#badStart') || {}).value);
  const end = Number(($('#badEnd') || {}).value);
  const timeout = Number(($('#badTimeout') || {}).value);
  const slowMs = Number(($('#badSlowMs') || {}).value);
  const bMs = Number(($('#badBMs') || {}).value);
  const accurate = Boolean(($('#badAccurate') || {}).checked);
  const preventSleep = Boolean(($('#badPreventSleep') || {}).checked);
  if (!Number.isFinite(bMs) || bMs < 1 || bMs > 15000) {
    toast('基准 B 必须在 1–15000 ms', 'error');
    return;
  }
  if (!Number.isInteger(start) || !Number.isInteger(end) || start < 0 || start > end) {
    toast('起始/结束范围无效', 'error');
    return;
  }
  if (!Number.isFinite(timeout) || timeout < 50 || timeout > 60000) {
    toast('超时时间必须在 50–60000 ms', 'error');
    return;
  }
  if (!Number.isFinite(slowMs) || slowMs < 0 || slowMs > 60000) {
    toast('慢磁道阈值必须在 0–60000 ms', 'error');
    return;
  }
  state.badsectorBusy = true;
  try {
    const res = await api('/api/badsector/start', {
      method: 'POST',
      body: JSON.stringify({
        disk: state.badsectorDiskId, unit, start, end,
        timeout_ms: timeout, accurate, prevent_sleep: preventSleep,
        slow_threshold_ms: slowMs, b_ms: bMs,
      }),
    });
    state.badsectorBusy = false;
    if (page !== state.routeId) {
      if (state.view === 'badsector') await loadBadSectorPage(state.badsectorDiskId, true);
      return;
    }
    if (res.status) state.badsector = res.status;
    renderBadSectorPage();
    startBadSectorPollingIfNeeded();
    toast('坏道检测已开始', 'success');
  } catch (err) {
    state.badsectorBusy = false;
    toast(err.message, 'error');
    renderBadSectorPage();
  }
}
async function stopBadDetection() {
  const page = state.routeId;
  if (!state.badsectorBusy) {
    try {
      await api('/api/badsector/stop', { method: 'POST', body: '{}' });
      toast('已请求停止，等待当前柱面完成', 'success');
    } catch (err) {
      toast(err.message, 'error');
    }
    if (page !== state.routeId) return;
    const status = await api(`/api/badsector/status?disk=${encodeURIComponent(state.badsectorDiskId)}`).catch(() => state.badsector);
    if (page !== state.routeId) return;
    state.badsector = status;
    renderBadSectorPage();
  }
}
async function startBadRepair() {
  const page = state.routeId;
  if (!state.badsector || state.badsectorBusy || state.blockreadBusy || state.blockread?.active || state.blockread?.other_active) return;
  const s = state.badsector;
  const targets = badTargetCount(s.latest, state.badsectorIncludeSlow);
  if (!targets) {
    toast('没有可修复的坏道/慢磁道', 'error');
    return;
  }
  if (!s.write_allowed) {
    toast('坏道修复需要破坏性测试口令，且磁盘必须未挂载/未使用', 'error');
    return;
  }
  const disk = ((state.overview || {}).disks || []).find((d) => d.id === state.badsectorDiskId) || {};
  const result = await confirmDestructiveDialog(
    '坏道修复 · 扇区清零',
    `设备：${disk.device || '--'}\n型号：${disk.model || '--'}\n目标：${fmtCount(targets)} 个损坏柱面${state.badsectorIncludeSlow ? '（含达到阈值的慢磁道）' : ''}\n\n修复会向这些柱面写入全 0 并回读验证。坏磁道附近及被清零的数据会丢失，可能破坏分区表。\n这不是数据恢复手段。`,
    '我确认坏道修复会向目标柱面写入全 0，破坏该区域的数据且无法恢复。',
    'ZERO',
    '输入口令并开始修复',
  );
  if (!result) return;
  state.badsectorBusy = true;
  try {
    const res = await api('/api/badsector/repair', {
      method: 'POST',
      body: JSON.stringify({
        disk: state.badsectorDiskId,
        include_slow: Boolean(state.badsectorIncludeSlow),
        password: result.password,
        confirm: result.confirm,
      }),
    });
    state.badsectorBusy = false;
    if (page !== state.routeId) {
      if (state.view === 'badsector') await loadBadSectorPage(state.badsectorDiskId, true);
      return;
    }
    if (res.status) state.badsector = res.status;
    renderBadSectorPage();
    startBadSectorPollingIfNeeded();
    toast('坏道修复已开始', 'success');
  } catch (err) {
    state.badsectorBusy = false;
    toast(err.message, 'error');
    renderBadSectorPage();
  }
}
async function clearBadScan() {
  const page = state.routeId;
  if (!state.badsector || state.badsectorBusy || state.blockreadBusy || state.blockread?.active || state.blockread?.other_active) return;
  const ok = await confirmDialog(
    '复位检测结果',
    '清空当前盘的坏道检测结果和修复标记？已经写入的数据不会恢复。',
    '清空结果',
    'danger',
  );
  if (!ok) return;
  try {
    await api('/api/badsector/clear', { method: 'POST', body: JSON.stringify({ disk: state.badsectorDiskId }) });
    if (page !== state.routeId) return;
    state.badsector = null;
    await loadBadSectorPage(state.badsectorDiskId);
  } catch (err) {
    toast(err.message, 'error');
  }
}
async function startBlockRead() {
  const page = state.routeId;
  if (!state.blockread || state.blockreadBusy || state.badsectorBusy || state.badsector?.active || state.badsector?.other_active) return;
  const start = Number(($('#blockStartLba') || {}).value);
  const end = Number(($('#blockEndLba') || {}).value);
  const timeout = Number(($('#blockTimeout') || {}).value);
  if (!Number.isInteger(start) || !Number.isInteger(end) || start < 0 || start > end) {
    toast('LBA 范围无效', 'error');
    return;
  }
  if (!Number.isFinite(timeout) || timeout < 50 || timeout > 60000) {
    toast('超时时间必须在 50–60000 ms', 'error');
    return;
  }
  state.blockreadBusy = true;
  try {
    const res = await api('/api/blockread/start', {
      method: 'POST',
      body: JSON.stringify({
        disk: state.badsectorDiskId, start_lba: start, end_lba: end,
        timeout_ms: timeout, block_size: 131072,
      }),
    });
    state.blockreadBusy = false;
    if (page !== state.routeId) {
      if (state.view === 'badsector') await loadBadSectorPage(state.badsectorDiskId, true);
      return;
    }
    if (res.status) state.blockread = res.status;
    renderBadSectorPage();
    startBadSectorPollingIfNeeded();
    toast('LBA 块级读测已开始（只读）', 'success');
  } catch (err) {
    state.blockreadBusy = false;
    toast(err.message, 'error');
    renderBadSectorPage();
  }
}
async function stopBlockRead() {
  const page = state.routeId;
  if (state.blockreadBusy) return;
  try {
    await api('/api/blockread/stop', { method: 'POST', body: '{}' });
    toast('已请求停止块级读测，等待当前块完成', 'success');
  } catch (err) {
    toast(err.message, 'error');
  }
  if (page !== state.routeId) return;
  const status = await api(`/api/blockread/status?disk=${encodeURIComponent(state.badsectorDiskId)}`).catch(() => state.blockread);
  if (page !== state.routeId) return;
  state.blockread = status;
  renderBadSectorPage();
}
async function clearBlockRead() {
  const page = state.routeId;
  if (!state.blockread || state.blockreadBusy || state.badsectorBusy || state.badsector?.active || state.badsector?.other_active) return;
  const ok = await confirmDialog(
    '复位块级读测结果',
    '清空当前盘的 LBA 块级读测结果？已经写入的数据不会恢复。',
    '清空结果',
    'danger',
  );
  if (!ok) return;
  try {
    await api('/api/blockread/clear', { method: 'POST', body: JSON.stringify({ disk: state.badsectorDiskId }) });
    if (page !== state.routeId) return;
    state.blockread = null;
    await loadBadSectorPage(state.badsectorDiskId);
  } catch (err) {
    toast(err.message, 'error');
  }
}
export async function onBadSectorClick(ev) {
  const target = ev.target;
  if (!target || !target.closest) return;
  const modeBtn = target.closest('[data-bad-mode]');
  if (modeBtn) {
    const mode = modeBtn.dataset.badMode === 'block' ? 'block' : 'dg';
    if (state.badMode !== mode) {
      state.badMode = mode;
      renderBadSectorPage();
      $('.bad-mode-tab.active')?.focus({preventScroll: true});
    }
    return;
  }
  const diskTab = target.closest('[data-bad-disk]');
  if (diskTab) {
    const id = diskTab.dataset.badDisk;
    if (id && id !== state.badsectorDiskId) location.hash = `#/badsector/${encodeURIComponent(id)}`;
    return;
  }
  const blockAction = target.closest('[data-block-action]');
  if (blockAction && !blockAction.disabled) {
    const kind = blockAction.dataset.blockAction;
    if (kind === 'start') await startBlockRead();
    else if (kind === 'stop') await stopBlockRead();
    else if (kind === 'full') {
      const geo = (state.blockread && state.blockread.geometry) || {};
      const start = $('#blockStartLba');
      const end = $('#blockEndLba');
      if (start) start.value = '0';
      if (end) end.value = String(Math.max(0, Number(geo.total_sectors || 1) - 1));
    } else if (kind === 'clear') await clearBlockRead();
    return;
  }
  const action = target.closest('[data-bad-action]');
  if (!action || action.disabled) return;
  const kind = action.dataset.badAction;
  if (kind === 'start') await startBadDetection();
  else if (kind === 'stop') await stopBadDetection();
  else if (kind === 'repair') await startBadRepair();
  else if (kind === 'clear') await clearBadScan();
}
export function onBadSectorChange(ev) {
  if (!ev.target) return;
  if (ev.target.id === 'badBMs') {
    const value = Number(ev.target.value);
    const hint = $('#badThresholdHint');
    if (hint && Number.isFinite(value)) hint.textContent = badThresholdText(value);
    const slow = $('#badSlowMs');
    if (slow && Number.isFinite(value) && value > 0) slow.value = String(Math.round(value * 4));
    return;
  }
  if (ev.target.id === 'badUnit') {
    const geo = (state.badsector && state.badsector.geometry) || {};
    const max = badUnitMax(ev.target.value, geo);
    const start = $('#badStart');
    const end = $('#badEnd');
    if (start) start.value = '0';
    if (end) end.value = String(max);
    const hint = $('#badRangeHint');
    if (hint) hint.textContent = `范围 ${badUnitRange(ev.target.value, geo)} · 按柱面读取；准确扇区号发现坏柱面时按 512B 复核。超时时间用于分级判定，Linux 同步读无法中断卡死的 I/O。`;
    return;
  }
  if (ev.target.id === 'badIncludeSlow') {
    state.badsectorIncludeSlow = Boolean(ev.target.checked);
    updateBadSectorButtons();
  }
}
