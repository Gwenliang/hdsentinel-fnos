import { $, state, esc, setText, fmtBytes, fmtCount, fmtDate, fmtDuration, api, toast } from './core.js';
import { testHeader, mountTestView } from './picker.js';
import { confirmDialog, confirmDestructiveDialog } from './dialogs.js';
import { loadOverview } from './overview.js';

const SURFACE_MODE = {
  read: '只读测试',
  refresh: '读 + 写回 + 读',
  write: '写 + 读（破坏性）',
  repair: '磁盘修复（读取 + 扇区修复）',
  quick: '快速修复（仅上次坏块）',
};
const SURFACE_STATUS = {
  running: '正在测试',
  completed: '已完成',
  aborted: '已中止',
  failed: '失败',
};

const SURFACE_PATTERN = {
  zero: '全 0',
  one: '全 1',
  block: '块编号',
  random: '随机数据',
};
const SURFACE_ORDER = {
  sequential: '顺序',
  backward: '逆序',
  random: '随机',
  butterfly: '蝶形（首尾交替）',
};

function surfacePercent(test) {
  if (!test) return 0;
  const total = Number(test.bytes_total || 0);
  const done = Number(test.bytes_done || 0);
  if (total > 0) return Math.max(0, Math.min(100, (done / total) * 100));
  return Math.max(0, Math.min(100, Number(test.percent) || 0));
}
function surfaceSpeed(test) {
  if (!test) return 0;
  if (test.speed_bps !== undefined && test.speed_bps !== null) return Number(test.speed_bps) || 0;
  const done = Number(test.bytes_done || 0);
  const start = Number(test.start_ts || 0);
  const end = Number(test.end_ts || (Date.now() / 1000));
  return done / Math.max(0.001, end - start);
}
function surfaceStateText(test, active) {
  if (!test) return '尚无表面测试';
  const status = active ? '正在测试' : (SURFACE_STATUS[test.status] || test.status || '未知');
  const mode = SURFACE_MODE[test.mode] || test.mode || '';
  const pat = test.mode === 'write' && test.pattern ? ` · ${SURFACE_PATTERN[test.pattern] || test.pattern}` : '';
  return `${status}${mode ? ` · ${mode}` : ''}${pat}`;
}
function surfaceHistoryHtml(surface) {
  const list = (surface.history || []).filter((x) => x && x.status !== 'running');
  if (!list.length) return `<div class="empty-inline">还没有历史表面测试记录。</div>`;
  const rows = list.map((t) => `<tr>
    <td>${esc(fmtDate(t.start_ts))}</td>
    <td>${esc(SURFACE_MODE[t.mode] || t.mode || '--')}</td>
    <td>${esc(`${t.start_block ?? 0}–${t.end_block ?? 9999}`)}</td>
    <td title="${esc(t.message || '')}">${esc(SURFACE_STATUS[t.status] || t.status || '--')}</td>
    <td class="num">${fmtCount(t.errors)}</td>
    <td class="num">${fmtCount(t.bad_blocks)}</td>
    <td class="num">${t.max_temp === null || t.max_temp === undefined ? '--' : `${Math.round(Number(t.max_temp))}°C`}</td>
  </tr>`).join('');
  return `<div class="table-wrap"><table class="data-table">
    <thead><tr><th scope="col">时间</th><th scope="col">模式</th><th scope="col">块范围</th><th scope="col">状态</th><th scope="col" class="num">错误</th><th scope="col" class="num">坏块</th><th scope="col" class="num">最高温</th></tr></thead>
    <tbody>${rows}</tbody></table></div>`;
}
function surfaceCounts(blocks) {
  let good = 0;
  let repaired = 0;
  let bad = 0;
  let aborted = 0;
  const n = blocks && typeof blocks === 'string' ? Math.min(10000, blocks.length) : 0;
  for (let i = 0; i < n; i += 1) {
    const c = blocks.charCodeAt(i) - 48;
    if (c === 1) good += 1;
    else if (c === 2) repaired += 1;
    else if (c === 3) bad += 1;
    else if (c === 4) aborted += 1;
  }
  return { good, repaired, bad, aborted, untested: 10000 - good - repaired - bad - aborted };
}
function fmtClock(seconds) {
  const total = Math.max(0, Math.round(Number(seconds) || 0));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  const mm = String(m).padStart(2, '0');
  const ss = String(s).padStart(2, '0');
  return h > 0 ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
}
function surfaceGeometry() {
  const size = Number((state.disk || {}).size || 0);
  const totalSectors = Math.floor(size / 512);
  const blockSectors = Math.floor(totalSectors / 10000);
  const blockMiB = (blockSectors * 512) / (1024 * 1024);
  return { totalSectors, blockSectors, blockMiB };
}
function surfaceElapsed(shown, active) {
  if (!shown) return 0;
  const start = Number(shown.start_ts || 0);
  const end = active ? (Date.now() / 1000) : Number(shown.end_ts || shown.start_ts || 0);
  return Math.max(0, end - start);
}
function surfacePanelHtml() {
  const s = state.surface || {};
  const usage = s.usage || {};
  const active = s.active || null;
  const other = s.other_active || null;
  const latest = s.latest || null;
  const shown = active || latest;
  const passwordConfigured = Boolean(s.destructive_password_configured);
  const destructiveBlocked = Boolean(usage.blocked) || !passwordConfigured;
  const pct = surfacePercent(shown);
  const speed = surfaceSpeed(shown);
  const total = shown ? Number(shown.bytes_total || 0) : 0;
  const done = shown ? Number(shown.bytes_done || 0) : 0;
  const eta = active && speed > 0 && total > done ? (total - done) / speed : null;
  const mode = active ? active.mode : 'read';
  const pattern = active ? active.pattern : (latest ? latest.pattern : 'zero');
  const order = active ? active.order : (latest ? latest.order : 'sequential');
  const startBlock = active ? active.start_block : 0;
  const endBlock = active ? active.end_block : 9999;
  const disabledMode = (v) => v !== 'read' && destructiveBlocked;
  const blocks = shown && typeof shown.blocks === 'string' ? shown.blocks : '';
  const currentBlock = active && active.current_block !== null && active.current_block !== undefined
    ? Number(active.current_block) : null;
  const counts = surfaceCounts(blocks);
  const geom = surfaceGeometry();
  const elapsed = surfaceElapsed(shown, Boolean(active));
  const completed = counts.good + counts.repaired + counts.bad;
  const blockSizeText = `${fmtCount(geom.blockSectors)} 扇区（≈ ${geom.blockMiB.toFixed(2)} MB）`;

  let policy;
  if (usage.blocked) {
    const reasons = (usage.reasons || []).join('；') || '磁盘正在使用';
    policy = `<div class="surface-policy danger"><strong>写 / 刷新 / 修复测试已锁定</strong><span>${esc(reasons)}${passwordConfigured ? '' : '；另外，这些测试需要先在设置中设置破坏性测试口令。'} 只读测试仍可执行。</span></div>`;
  } else if (!passwordConfigured) {
    policy = `<div class="surface-policy warn"><strong>写 / 刷新 / 修复测试需要破坏性测试口令</strong><span>请先到 <a href="#/settings">设置</a> 设置口令。监控、历史和只读测试都不需要口令；写/修复测试会修改或销毁数据。</span></div>`;
  } else {
    policy = `<div class="surface-policy warn"><strong>写入和修复有数据丢失风险</strong><span>可以执行写/刷新/修复测试。写测试会永久销毁整盘数据与分区表；修复测试会修改坏扇区；开始时会再次要求输入破坏性测试口令。</span></div>`;
  }

  const modeOptions = [
    ['read', '只读测试（不写入）'],
    ['refresh', '读 + 写回 + 读（保留数据）'],
    ['write', '写 + 读（破坏性擦除）'],
    ['repair', '磁盘修复（读取 + 扇区修复）'],
    ['quick', '快速修复（仅上次坏块）'],
  ].map(([v, label]) => `<option value="${v}"${v === mode ? ' selected' : ''}${disabledMode(v) ? ' disabled' : ''}>${esc(label)}</option>`).join('');
  const patternOptions = [
    ['zero', '全 0'],
    ['one', '全 1'],
    ['block', '块编号 + 块内偏移'],
    ['random', '随机数据'],
  ].map(([v, label]) => `<option value="${v}"${v === pattern ? ' selected' : ''}>${esc(label)}</option>`).join('');
  const orderOptions = [
    ['sequential', '顺序'],
    ['backward', '逆序'],
    ['random', '随机'],
    ['butterfly', '蝶形（首尾交替）'],
  ].map(([v, label]) => `<option value="${v}"${v === order ? ' selected' : ''}>${esc(label)}</option>`).join('');

  return `
    <section class="panel surface-panel${active ? ' is-active' : ''}" id="surfacePanel">
      <div class="panel-head">
        <div>
              <h3>${esc((state.disk || {}).model || '表面测试')}</h3>
          <p>${esc((state.disk || {}).device || '')} · ${esc(fmtBytes((state.disk || {}).size))} · 直接读取物理硬盘，整盘划分为 10,000 块。</p>
        </div>
        <span class="panel-tag">10000 BLOCKS</span>
      </div>
      ${policy}
      ${active || other ? `<div class="surface-policy ${active ? 'info' : 'warn'}"><strong>${active ? '表面测试进行中' : '另一块硬盘正在表面测试'}</strong><span>${active ? '当前页面实时显示进度；可点击中止，等待当前块完成后停止。' : '完成或中止后才能开始新的表面测试。'}</span></div>` : ''}
      <div class="surface-controls">
        <label class="surface-field"><span>测试模式</span><select id="surfaceMode">${modeOptions}</select></label>
        <label class="surface-field"><span>写入图案</span><select id="surfacePattern">${patternOptions}</select></label>
        <label class="surface-field"><span>扇区顺序</span><select id="surfaceOrder">${orderOptions}</select></label>
        <label class="surface-field"><span>起始块（0–9999）</span><input id="surfaceStartBlock" type="number" min="0" max="9999" step="1" value="${esc(startBlock)}"></label>
        <label class="surface-field"><span>结束块（0–9999）</span><input id="surfaceEndBlock" type="number" min="0" max="9999" step="1" value="${esc(endBlock)}"></label>
        <div class="surface-actions">
          <button class="btn ghost small" id="surfaceFullBtn" type="button" data-surface-range="all">全盘</button>
          <button class="btn primary small" id="surfaceStartBtn" type="button" data-surface-action="start">开始只读测试</button>
          <button class="btn ghost small" id="surfaceAbortBtn" type="button" data-surface-action="abort" ${active ? '' : 'disabled'}>中止</button>
        </div>
      </div>
      <details class="scan-notes"><summary>区块范围、图例与修复说明</summary><p class="surface-hint">整盘共 10000 块（0.01% / 块）；起始/结束块默认自动填 0–9999，清空后会自动恢复默认。顺序模式下按行填充；最后一行未满表示已完成块数暂未满 100 的倍数，属于正常进度。蓝色格子是当前正在测试的块。磁盘修复会在读取失败时尝试向坏掉的 4K 扇区写入 0；快速修复只处理上次测试记录的坏块。写/刷新/修复测试只允许未挂载、未参与 RAID / LVM / 加密映射的整块物理盘。</p></details>
      <p class="surface-hint hidden" id="surfaceQuickNote"></p>
      <div class="surface-geometry">
        <span>扇区合计 <strong>${fmtCount(geom.totalSectors)}</strong></span>
        <span>区块合计 <strong>10,000</strong></span>
        <span>区块大小 <strong>${esc(blockSizeText)}</strong></span>
      </div>

      <div class="surface-progress">
        <div class="surface-progress-head">
          <div><strong id="surfaceStateText">${esc(surfaceStateText(shown, Boolean(active)))}</strong><span id="surfaceStateDetail">${shown ? esc(`${fmtBytes(done)} / ${fmtBytes(total)}`) : ''}</span></div>
          <strong id="surfacePercent">${shown ? `${pct.toFixed(1)}%` : '--'}</strong>
        </div>
        <div class="surface-progress-track" role="progressbar" aria-label="检测进度" aria-valuenow="${pct.toFixed(1)}"><span id="surfaceProgressFill" style="width:${pct.toFixed(2)}%"></span></div>
        <div class="surface-stats">
          <div><span>逻辑覆盖</span><strong id="surfaceDone">${shown ? `${fmtBytes(done)} / ${fmtBytes(total)}` : '--'}</strong></div>
          <div><span>速度（逻辑）</span><strong id="surfaceSpeed">${speed > 0 ? `${(speed / 1e6).toFixed(1)} MB/s` : '--'}</strong></div>
          <div><span>预计剩余</span><strong id="surfaceEta">${eta ? esc(fmtDuration(eta)) : '--'}</strong></div>
          <div><span>错误</span><strong id="surfaceErrors">${shown ? fmtCount(shown.errors) : '--'}</strong></div>
          <div><span>重试/修复</span><strong id="surfaceRepaired">${shown ? fmtCount(shown.repaired) : '--'}</strong></div>
          <div><span>坏块</span><strong id="surfaceBad">${shown ? fmtCount(shown.bad_blocks) : '--'}</strong></div>
          <div><span>最高温度</span><strong id="surfaceMaxTemp">${shown && shown.max_temp !== null && shown.max_temp !== undefined ? `${Math.round(Number(shown.max_temp))}°C` : '--'}</strong></div>
        </div>
        <div class="surface-map-wrap">
          <canvas id="surfaceMap" tabindex="0" aria-describedby="surfaceCellInfo" width="924" height="924" aria-label="10000 块表面图（每格 0.01%）"></canvas>
          <div class="surface-map-side">
            <div class="surface-side-block">
              <h4>信息</h4>
              <div class="surface-info-row"><span>扇区合计</span><strong id="surfaceTotalSectors2">${fmtCount(geom.totalSectors)}</strong></div>
              <div class="surface-info-row"><span>区块合计</span><strong>10,000</strong></div>
              <div class="surface-info-row"><span>区块大小</span><strong id="surfaceBlockSize">${esc(blockSizeText)}</strong></div>
            </div>
            <div class="surface-side-block">
              <h4>状态</h4>
              <div class="surface-status-row"><i class="s-dot testing"></i><span>正在测试</span><strong id="surfaceCountTesting">${currentBlock === null ? 0 : 1}</strong></div>
              <div class="surface-status-row"><i class="s-dot ok"></i><span>良好</span><strong id="surfaceCountGood">${fmtCount(counts.good)}</strong></div>
              <div class="surface-status-row"><i class="s-dot repaired"></i><span>重试后正常</span><strong id="surfaceCountRepaired">${fmtCount(counts.repaired)}</strong></div>
              <div class="surface-status-row"><i class="s-dot bad"></i><span>损坏</span><strong id="surfaceCountBad">${fmtCount(counts.bad)}</strong></div>
              <div class="surface-status-row"><i class="s-dot aborted"></i><span>中止 / 未完成</span><strong id="surfaceCountAborted">${fmtCount(counts.aborted)}</strong></div>
              <div class="surface-status-row"><i class="s-dot untested"></i><span>未测试</span><strong id="surfaceCountUntested">${fmtCount(counts.untested)}</strong></div>
            </div>
            <div class="surface-side-block">
              <h4>进度</h4>
              <div class="surface-info-row"><span>遍</span><strong>1</strong></div>
              <div class="surface-info-row"><span>测试</span><strong id="surfaceBlockProgress">${fmtCount(completed)} / 10,000</strong></div>
              <div class="surface-info-row"><span>时间</span><strong id="surfaceElapsed">${esc(fmtClock(elapsed))}</strong></div>
              <div class="surface-info-row"><span>预计</span><strong id="surfaceEta2">${eta ? esc(fmtDuration(eta)) : '--'}</strong></div>
            </div>
            <div id="surfaceCellInfo" role="status" class="surface-cell-info">蓝色标记当前块。点按或悬停查看位置，方向键逐格移动。</div>
          </div>
        </div>
      </div>

      <div class="surface-history">
        <div class="subhead">测试记录</div>
        ${surfaceHistoryHtml(s)}
      </div>
    </section>`;
}
export function drawSurfaceMap(blocks) {
  const canvas = $('#surfaceMap');
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  if (!ctx) return;
  const n = 100;
  const scale = Math.max(1, Math.min(2, window.devicePixelRatio || 1));
  const target = Math.round(924 * scale);
  if (canvas.width !== target || canvas.height !== target) {
    canvas.width = target;
    canvas.height = target;
  }
  const pad = 12 * scale;
  const cell = 9 * scale;
  const gap = 1 * scale;
  const css = getComputedStyle(document.documentElement);
  const palette = [
    (css.getPropertyValue('--card-3') || '').trim() || '#e2e8f0',
    (css.getPropertyValue('--ok') || '').trim() || '#10b981',
    (css.getPropertyValue('--warn') || '').trim() || '#f59e0b',
    (css.getPropertyValue('--crit') || '').trim() || '#ef4444',
    (css.getPropertyValue('--standby') || '').trim() || '#94a3b8',
    (css.getPropertyValue('--primary') || '').trim() || '#2563eb',
  ];
  const data = typeof blocks === 'string' && blocks.length >= 10000 ? blocks : '';
  const active = state.surface && state.surface.active;
  const rawCurrent = active ? active.current_block : null;
  const currentBlock = rawCurrent === null || rawCurrent === undefined ? -1 : Number(rawCurrent);
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  for (let i = 0; i < 10000; i += 1) {
    const code = data ? data.charCodeAt(i) - 48 : 0;
    const isCurrent = i === currentBlock && code === 0;
    ctx.fillStyle = isCurrent ? palette[5] : (palette[code] || palette[0]);
    ctx.fillRect(
      pad + (i % n) * cell,
      pad + Math.floor(i / n) * cell,
      Math.max(1, cell - gap),
      Math.max(1, cell - gap),
    );
  }
  const info = $('#surfaceCellInfo');
  const hint = '蓝色标记当前块。点按或悬停查看位置，方向键逐格移动。';
  const labels = { 0: '未测试', 1: '正常', 2: '重试后正常', 3: '损坏', 4: '中止/未完成' };
  canvas.onpointermove = canvas.onclick = (ev) => {
    const rect = canvas.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const x = ((ev.clientX - rect.left) / rect.width) * canvas.width;
    const y = ((ev.clientY - rect.top) / rect.height) * canvas.height;
    const col = Math.floor((x - pad) / cell);
    const row = Math.floor((y - pad) / cell);
    if (col < 0 || col >= n || row < 0 || row >= n) {
      if (info) info.textContent = '蓝色标记当前块。点按或悬停查看位置，方向键逐格移动。';
      return;
    }
    inspect(row * n + col);
  };
  function inspect(idx) {
    canvas.dataset.index = idx;
    const code = data ? data.charCodeAt(idx) - 48 : 0;
    const geom = surfaceGeometry();
    const start = Math.floor((geom.totalSectors * idx) / 10000);
    const end = Math.floor((geom.totalSectors * (idx + 1)) / 10000) - 1;
    const mb = Math.floor((start * 512) / (1024 * 1024));
    if (info) {
      info.textContent = `区块: ${idx}  ·  扇区: ${fmtCount(start)} - ${fmtCount(Math.max(start, end))}  ·  ${mb.toLocaleString('zh-CN')} MB  ·  ${idx === currentBlock ? '正在测试' : labels[code] || '未测试'}`;
    }
  };
  if (canvas.dataset.index) inspect(Number(canvas.dataset.index));
  canvas.onkeydown = (ev) => {
    const delta = {ArrowLeft:-1, ArrowRight:1, ArrowUp:-100, ArrowDown:100}[ev.key];
    if (!delta) return;
    ev.preventDefault();
    inspect(Math.max(0, Math.min(9999, Number(canvas.dataset.index || 0) + delta)));
  };
  canvas.onmouseleave = () => {
    if (document.activeElement === canvas) return;
    delete canvas.dataset.index;
    if (info) info.textContent = hint;
  };
}
export function updateSurfaceControls() {
  const s = state.surface || {};
  const usage = s.usage || {};
  const active = s.active;
  const other = s.other_active;
  const modeSel = $('#surfaceMode');
  if (!modeSel) return;
  const patternSel = $('#surfacePattern');
  const orderSel = $('#surfaceOrder');
  const startSel = $('#surfaceStartBlock');
  const endSel = $('#surfaceEndBlock');
  const startBtn = $('#surfaceStartBtn');
  const abortBtn = $('#surfaceAbortBtn');
  const fullBtn = $('#surfaceFullBtn');
  const busy = state.surfaceBusy;
  if (startSel && startSel.value === '') startSel.value = '0';
  if (endSel && endSel.value === '') endSel.value = '9999';
  for (const opt of modeSel.options) {
    if (opt.value !== 'read') {
      opt.disabled = Boolean(usage.blocked) || !s.destructive_password_configured;
    }
  }
  if (modeSel.selectedOptions[0] && modeSel.selectedOptions[0].disabled) modeSel.value = 'read';
  const mode = modeSel.value || 'read';
  const blocked = Boolean(usage.blocked) || !s.destructive_password_configured;
  const disabled = Boolean(active || other || busy);
  const latestBad = surfaceCounts((s.latest && s.latest.blocks) || '').bad;
  const quickBlocked = mode === 'quick' && latestBad === 0;
  const quickNote = $('#surfaceQuickNote');
  if (quickNote) {
    if (mode === 'quick') {
      quickNote.textContent = latestBad === 0
        ? '上次表面测试没有坏块，快速修复不可用。'
        : `快速修复将处理上次表面测试记录的 ${latestBad} 个坏块。`;
      quickNote.classList.remove('hidden');
    } else {
      quickNote.textContent = '';
      quickNote.classList.add('hidden');
    }
  }
  modeSel.disabled = disabled;
  if (patternSel) patternSel.disabled = disabled || mode !== 'write';
  if (orderSel) orderSel.disabled = disabled;
  if (startSel) startSel.disabled = disabled || mode === 'quick';
  if (endSel) endSel.disabled = disabled || mode === 'quick';
  if (startBtn) {
    startBtn.disabled = disabled || (mode !== 'read' && blocked) || quickBlocked;
    startBtn.textContent = mode === 'write' ? '开始写+读测试'
      : mode === 'refresh' ? '开始写回测试'
        : mode === 'repair' ? '开始磁盘修复'
          : mode === 'quick' ? '开始快速修复' : '开始只读测试';
    startBtn.className = mode === 'read' ? 'btn primary small' : 'btn danger small';
    startBtn.title = quickBlocked ? '上次表面测试没有坏块，无法快速修复' : '';
  }
  if (abortBtn) abortBtn.disabled = busy || !active;
  if (fullBtn) fullBtn.disabled = disabled || mode === 'quick';
}
function updateSurfaceUI(data) {
  state.surface = data;
  const active = data && data.active;
  const shown = active || (data && data.latest);
  const pct = surfacePercent(shown);
  const speed = surfaceSpeed(shown);
  const total = shown ? Number(shown.bytes_total || 0) : 0;
  const done = shown ? Number(shown.bytes_done || 0) : 0;
  const eta = active && speed > 0 && total > done ? (total - done) / speed : null;
  const blocks = shown && typeof shown.blocks === 'string' ? shown.blocks : '';
  const counts = surfaceCounts(blocks);
  const geom = surfaceGeometry();
  const elapsed = surfaceElapsed(shown, Boolean(active));
  const completed = counts.good + counts.repaired + counts.bad;
  const blockSizeText = `${fmtCount(geom.blockSectors)} 扇区（≈ ${geom.blockMiB.toFixed(2)} MB）`;
  setText('#surfaceStateText', surfaceStateText(shown, Boolean(active)));
  if ($('#surfaceStateDetail')) setText('#surfaceStateDetail', shown ? `${fmtBytes(done)} / ${fmtBytes(total)}` : '');
  setText('#surfacePercent', shown ? `${pct.toFixed(1)}%` : '--');
  const fill = $('#surfaceProgressFill');
  if (fill) {
    fill.style.width = `${pct.toFixed(2)}%`;
    fill.parentElement.setAttribute('aria-valuenow', pct.toFixed(1));
  }
  setText('#surfaceDone', shown ? `${fmtBytes(done)} / ${fmtBytes(total)}` : '--');
  setText('#surfaceSpeed', speed > 0 ? `${(speed / 1e6).toFixed(1)} MB/s` : '--');
  setText('#surfaceEta', eta ? fmtDuration(eta) : '--');
  setText('#surfaceEta2', eta ? fmtDuration(eta) : '--');
  const currentBlock = active && active.current_block !== null && active.current_block !== undefined
    ? Number(active.current_block) : null;
  setText('#surfaceCountTesting', currentBlock === null ? '0' : '1');
  setText('#surfaceErrors', shown ? fmtCount(shown.errors) : '--');
  setText('#surfaceRepaired', shown ? fmtCount(shown.repaired) : '--');
  setText('#surfaceBad', shown ? fmtCount(shown.bad_blocks) : '--');
  setText('#surfaceMaxTemp', shown && shown.max_temp !== null && shown.max_temp !== undefined ? `${Math.round(Number(shown.max_temp))}°C` : '--');
  setText('#surfaceTotalSectors2', fmtCount(geom.totalSectors));
  setText('#surfaceBlockSize', blockSizeText);
  setText('#surfaceCountGood', fmtCount(counts.good));
  setText('#surfaceCountRepaired', fmtCount(counts.repaired));
  setText('#surfaceCountBad', fmtCount(counts.bad));
  setText('#surfaceCountAborted', fmtCount(counts.aborted));
  setText('#surfaceCountUntested', fmtCount(counts.untested));
  setText('#surfaceBlockProgress', `${fmtCount(completed)} / 10,000`);
  setText('#surfaceElapsed', fmtClock(elapsed));
  drawSurfaceMap(blocks);
  updateSurfaceControls();
}
export function stopSurfacePolling() {
  if (state.surfaceTimer) {
    clearInterval(state.surfaceTimer);
    state.surfaceTimer = null;
  }
}
function startSurfacePollingIfNeeded() {
  const s = state.surface;
  const active = Boolean(s && (s.active || s.other_active));
  if (active && state.view === 'surface' && state.surfaceDiskId) {
    if (!state.surfaceTimer) state.surfaceTimer = setInterval(refreshSurfaceStatus, 1000);
  } else {
    stopSurfacePolling();
  }
}
export async function refreshSurfaceStatus() {
  const page = state.routeId;
  if (document.hidden || state.surfaceBusy || state.surfaceLoadingId || !$('#modal').classList.contains('hidden')) return;
  if (state.surfaceLoading || state.view !== 'surface' || !state.surfaceDiskId) return;
  const diskId = state.surfaceDiskId;
  state.surfaceLoading = true;
  try {
    const data = await api(`/api/surface/status?disk=${encodeURIComponent(diskId)}`);
    if (page !== state.routeId || state.surfaceDiskId !== diskId || state.surfaceLoadingId || state.surfaceBusy) return;
    const previous = state.surface || {};
    const policyChanged = Boolean(previous.active) !== Boolean(data.active)
      || Boolean(previous.other_active) !== Boolean(data.other_active)
      || previous.destructive_password_configured !== data.destructive_password_configured
      || JSON.stringify(previous.usage) !== JSON.stringify(data.usage);
    state.surface = data;
    if (policyChanged) {
      renderSurfacePage();
    } else {
      updateSurfaceUI(data);
    }
    startSurfacePollingIfNeeded();
  } catch (e) {
    if (page === state.routeId) setText('#surfaceStateText', '进度更新失败，正在重试…');
  } finally {
    state.surfaceLoading = false;
  }
}

export async function loadSurfacePage(preferredId, silent) {
  const page = state.routeId;
  if (!state.overview) await loadOverview(false);
  if (page !== state.routeId) return;
  if (!state.overview) {
    state.surfaceDiskId = null;
    state.disk = null;
    state.surface = null;
    state.surfaceError = '无法读取硬盘列表';
    state.surfaceLoadingId = null;
    renderSurfacePage();
    return;
  }
  const disks = (state.overview && state.overview.disks) || [];
  let selected = preferredId || state.surfaceDiskId || (disks[0] && disks[0].id) || null;
  // A stale link must never silently select a different disk.
  if (selected && !disks.some(d => d.id === selected)) selected = null;
  if (!selected) {
    state.surfaceDiskId = null;
    state.diskId = preferredId || null;
    state.disk = null;
    state.surface = null;
    state.surfaceError = disks.length ? '目标硬盘不可用，请重新选择硬盘' : null;
    state.surfaceLoadingId = null;
    renderSurfacePage();
    return;
  }
  state.surfaceDiskId = selected;
  state.diskId = selected;
  state.surfaceLoadingId = selected;
  state.surfaceError = null;
  state.disk = null;
  state.surface = null;
  renderSurfacePage();
  try {
    const [detail, surface] = await Promise.all([
      api(`/api/disk/${encodeURIComponent(selected)}`),
      api(`/api/surface/status?disk=${encodeURIComponent(selected)}`),
    ]);
    if (page !== state.routeId || state.surfaceDiskId !== selected) return;
    state.disk = detail.disk;
    state.surface = surface;
    renderSurfacePage();
  } catch (err) {
    if (page !== state.routeId || state.surfaceDiskId !== selected) return;
    state.surfaceError = err.message;
    renderSurfacePage();
    if (!silent) toast(err.message, 'error');
  } finally {
    if (page === state.routeId && state.surfaceLoadingId === selected) state.surfaceLoadingId = null;
  }
}

function renderSurfacePage() {
  const view = $('#viewSurface');
  if (!view) return;
  const disks = (state.overview && state.overview.disks) || [];
  const selectedId = state.surfaceDiskId || state.diskId;
  const selected = disks.find((d) => d.id === selectedId);
  const head = testHeader(disks, selected, 'surface');
  let body;
  if (state.surfaceError) {
    body = `<section class="panel"><div class="empty-inline">读取 ${esc(selected ? `${selected.device} · ${selected.model || ''}` : '硬盘列表')} 表面测试状态失败：${esc(state.surfaceError)}</div></section>`;
  } else if (!state.overview) {
    body = `<section class="panel"><div class="empty-inline">正在读取硬盘列表…</div></section>`;
  } else if (!disks.length) {
    body = `<section class="panel"><div class="empty-state"><h3>没有发现可测试的硬盘</h3><p>请确认 NAS 已安装 smartmontools，并且应用以 root 身份运行。</p></div></section>`;
  } else if (!state.disk || !state.surface) {
    body = `<section class="panel"><div class="empty-inline">正在读取 ${esc(selected ? `${selected.device} · ${selected.model || ''}` : '所选硬盘')} 的表面测试状态…</div></section>`;
  } else {
    body = surfacePanelHtml();
  }
  mountTestView(view, head + body);
  if (state.disk && state.surface) {
    const surf = state.surface || {};
    drawSurfaceMap((surf.active || surf.latest || {}).blocks);
    updateSurfaceControls();
    startSurfacePollingIfNeeded();
  } else {
    stopSurfacePolling();
  }
}

export async function startSurfaceTest() {
  if (!state.disk || state.surfaceBusy) return;
  const s = state.surface || {};
  const usage = s.usage || {};
  const mode = ($('#surfaceMode') || {}).value || 'read';
  const pattern = ($('#surfacePattern') || {}).value || 'zero';
  const order = ($('#surfaceOrder') || {}).value || 'sequential';
  const startInput = $('#surfaceStartBlock') || {};
  const endInput = $('#surfaceEndBlock') || {};
  const startBlock = startInput.value === '' ? 0 : Number(startInput.value);
  const endBlock = endInput.value === '' ? 9999 : Number(endInput.value);
  if (startInput) startInput.value = String(startBlock);
  if (endInput) endInput.value = String(endBlock);
  if (!Number.isInteger(startBlock) || !Number.isInteger(endBlock)
      || startBlock < 0 || endBlock > 9999 || startBlock > endBlock) {
    toast('块范围必须是 0–9999，且起始块不能大于结束块', 'error');
    return;
  }
  if (mode !== 'read') {
    if (!s.destructive_password_configured) {
      toast('写 / 刷新 / 修复测试需要先在设置中设置破坏性测试口令', 'error');
      return;
    }
    if (usage.blocked) {
      toast(`磁盘正在使用，禁止写入/修复测试：${(usage.reasons || []).join('；')}`, 'error');
      return;
    }
  }
  const d = state.disk;
  const latestBad = surfaceCounts((s.latest && s.latest.blocks) || '').bad;
  if (mode === 'quick' && latestBad === 0) {
    toast('上次表面测试没有坏块，无法快速修复', 'error');
    return;
  }
  const rangeText = mode === 'quick'
    ? `上次测试记录的 ${latestBad} 个坏块`
    : `block ${startBlock}–${endBlock}（约 ${((endBlock - startBlock + 1) / 100).toFixed(2)}% 数据区）`;
  let confirmText = '';
  let password = '';
  if (mode === 'write') {
    const result = await confirmDestructiveDialog(
      '写 + 读表面测试 · 永久擦除',
      `设备：${d.device}\n型号：${d.model}\n范围：${rangeText}\n\n此操作会永久销毁该盘上的所有数据和分区表，无法撤销。\n请确认该盘已备份、未挂载、未参与 RAID / LVM / 加密映射。`,
      '我确认该盘上的全部数据和分区表会被破坏，且无法恢复。',
      'ERASE',
      '输入口令并开始擦除',
    );
    if (!result) return;
    confirmText = result.confirm;
    password = result.password;
  } else if (mode === 'refresh') {
    const result = await confirmDestructiveDialog(
      '读 + 写回 + 读 · 刷新数据区',
      `设备：${d.device}\n型号：${d.model}\n范围：${rangeText}\n\n此模式会读取原始数据再写回，正常情况下保留数据；如果中途断电、死机或遇到坏道，数据可能损坏。`,
      '我确认写回过程中断可能损坏该盘数据，并已做好备份。',
      'REFRESH',
      '输入口令并开始写回',
    );
    if (!result) return;
    confirmText = result.confirm;
    password = result.password;
  } else if (mode === 'repair') {
    const result = await confirmDestructiveDialog(
      '磁盘修复 · 读取 + 扇区修复',
      `设备：${d.device}\n型号：${d.model}\n范围：${rangeText}\n\n此模式先逐块读取；遇到无法读取的 4K 扇区时，会向该扇区写入全 0 尝试修复。\n被修复扇区的原有数据会丢失，无法恢复。请确认该盘已备份。`,
      '我确认修复会向坏扇区写入 0，相关数据会丢失且无法恢复。',
      'REPAIR',
      '输入口令并开始修复',
    );
    if (!result) return;
    confirmText = result.confirm;
    password = result.password;
  } else if (mode === 'quick') {
    const result = await confirmDestructiveDialog(
      '快速修复 · 仅处理上次坏块',
      `设备：${d.device}\n型号：${d.model}\n目标：${rangeText}\n\n只处理上次表面测试记录的坏块；对不可读的 4K 扇区写入全 0 尝试修复，\n相关数据会丢失，无法恢复。`,
      '我确认快速修复会写入坏扇区，相关数据会丢失且无法恢复。',
      'REPAIR',
      '输入口令并开始快速修复',
    );
    if (!result) return;
    confirmText = result.confirm;
    password = result.password;
  } else {
    const ok = await confirmDialog(
      '只读表面测试',
      `设备：${d.device}\n型号：${d.model}\n范围：${rangeText}\n\n将以只读方式扫描数据区，不写入任何数据。耗时取决于磁盘容量和速度。`,
      '开始只读测试',
      'primary',
    );
    if (!ok) return;
  }
  state.surfaceBusy = true;
  updateSurfaceControls();
  try {
    const res = await api('/api/surface/start', {
      method: 'POST',
      body: JSON.stringify({
        disk: d.id,
        mode,
        pattern,
        order,
        start_block: startBlock,
        end_block: endBlock,
        confirm: confirmText,
        password,
      }),
    });
    state.surfaceBusy = false;
    if (state.view !== 'surface' || state.surfaceDiskId !== d.id) {
      if (state.view === 'surface') await refreshSurfaceStatus();
      return;
    }
    state.surface = res.status;
    renderSurfacePage();
    startSurfacePollingIfNeeded();
    toast('表面测试已开始', 'success');
  } catch (err) {
    state.surfaceBusy = false;
    updateSurfaceControls();
    toast(err.message, 'error');
  }
}

export async function abortSurfaceTest() {
  if (!state.disk || state.surfaceBusy) return;
  const ok = await confirmDialog(
    '中止表面测试',
    '将等待当前块完成后停止；已经写入的数据不会恢复。确认中止？',
    '中止测试',
    'danger',
  );
  if (!ok) return;
  state.surfaceBusy = true;
  updateSurfaceControls();
  try {
    await api('/api/surface/abort', { method: 'POST', body: '{}' });
    toast('已请求中止，等待当前块完成', 'success');
    state.surfaceBusy = false;
    await refreshSurfaceStatus();
  } catch (err) {
    state.surfaceBusy = false;
    updateSurfaceControls();
    toast(err.message, 'error');
  }
}
