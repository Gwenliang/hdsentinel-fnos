import { $, $$, state, esc, fmtTemp, fmtHealth, fmtDate, fmtAxis } from './core.js';

const chartGeom = {};

function chartData(key) {
  return state.history
    .filter((p) => p && p[key] !== null && p[key] !== undefined && Number.isFinite(Number(p[key])))
    .map((p) => ({ t: Number(p.t), v: Number(p[key]) }))
    .sort((a, b) => a.t - b.t);
}
function buildChart(key, title, unit, colorVar) {
  const data = chartData(key);
  if (!data.length) {
    return `<div class="chart-empty">暂无${esc(title)}历史数据<br><span style="color:var(--faint);font-size:11px">后台采样后会在这里出现趋势曲线</span></div>`;
  }
  if (data.length === 1) {
    return `<div class="chart-empty">已采集 1 个采样点<br><span style="color:var(--faint);font-size:11px">等待下一次采样后绘制曲线</span></div>`;
  }
  const W = 720, H = 220, L = 48, R = 16, T = 14, B = 30;
  const plotW = W - L - R;
  const plotH = H - T - B;
  const t0 = data[0].t;
  let t1 = data[data.length - 1].t;
  if (t1 <= t0) t1 = t0 + 1;
  let minV = Infinity, maxV = -Infinity;
  for (const point of data) {
    minV = Math.min(minV, point.v);
    maxV = Math.max(maxV, point.v);
  }
  if (key === 'health') {
    minV = 0; maxV = 100;
  } else {
    minV = Math.floor((minV - 5) / 5) * 5;
    maxV = Math.ceil((maxV + 5) / 5) * 5;
    if (minV < 0) minV = 0;
    if (maxV - minV < 10) maxV = minV + 10;
  }
  const xOf = (t) => L + ((t - t0) / (t1 - t0)) * plotW;
  const yOf = (v) => T + (1 - (v - minV) / (maxV - minV)) * plotH;
  const xy = data.map((d) => ({ t: d.t, v: d.v, x: xOf(d.t), y: yOf(d.v) }));
  const line = xy.map((p, i) => `${i ? 'L' : 'M'}${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(' ');
  const area = `${line} L${xy[xy.length - 1].x.toFixed(1)} ${(T + plotH).toFixed(1)} L${xy[0].x.toFixed(1)} ${(T + plotH).toFixed(1)} Z`;

  let grid = '';
  for (let i = 0; i <= 3; i += 1) {
    const y = T + (plotH * i) / 3;
    const v = maxV - ((maxV - minV) * i) / 3;
    grid += `<line class="chart-grid-line" x1="${L}" y1="${y.toFixed(1)}" x2="${W - R}" y2="${y.toFixed(1)}"/>`;
    grid += `<text class="chart-axis-text" x="${L - 8}" y="${(y + 3).toFixed(1)}" text-anchor="end">${Math.round(v)}</text>`;
  }
  const xticks = [0, 0.5, 1];
  xticks.forEach((f) => {
    const x = L + plotW * f;
    const tx = t0 + (t1 - t0) * f;
    const anchor = f === 0 ? 'start' : f === 1 ? 'end' : 'middle';
    grid += `<text class="chart-axis-text" x="${x.toFixed(1)}" y="${H - 8}" text-anchor="${anchor}">${fmtAxis(tx, state.historyHours)}</text>`;
  });
  const last = xy[xy.length - 1];
  const dots = `<circle class="chart-dot" cx="${last.x.toFixed(1)}" cy="${last.y.toFixed(1)}" r="3.2"/>`;
  const svg = `<svg class="chart-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(title)}历史趋势" data-chart="${key}">
    <defs>
      <linearGradient id="grad-${key}" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0" style="stop-color:${colorVar};stop-opacity:.18"/>
        <stop offset="1" style="stop-color:${colorVar};stop-opacity:0"/>
      </linearGradient>
    </defs>
    ${grid}
    <path class="chart-area" d="${area}" fill="url(#grad-${key})" style="opacity:1"/>
    <path class="chart-line" d="${line}" style="--chart-color:${colorVar}"/>
    ${dots}
  </svg><div class="chart-tip"></div>`;
  chartGeom[key] = { xy, t0, t1, W, H, L, T, plotW, plotH, unit, label: title };
  return svg;
}
export function chartsHtml() {
  Object.keys(chartGeom).forEach((k) => { delete chartGeom[k]; });
  const latestTemp = chartData('temp').slice(-1)[0];
  const latestHealth = chartData('health').slice(-1)[0];
  const tempValue = latestTemp ? `${esc(fmtTemp(latestTemp.v))}<small>°C</small>` : '--';
  const healthValue = latestHealth ? `${esc(fmtHealth(latestHealth.v))}<small>%</small>` : '--';
  return `
    <div class="chart-card">
      <div class="chart-head"><div><div class="chart-title">温度</div><div class="chart-value">${tempValue}</div></div><span class="chart-title">°C</span></div>
      <div class="chart-wrap">${buildChart('temp', '温度', '°C', 'var(--warn)')}</div>
    </div>
    <div class="chart-card">
      <div class="chart-head"><div><div class="chart-title">健康度</div><div class="chart-value">${healthValue}</div></div><span class="chart-title">%</span></div>
      <div class="chart-wrap">${buildChart('health', '健康度', '%', 'var(--ok)')}</div>
    </div>`;
}
export function bindChartHovers() {
  $$('.chart-svg').forEach((svg) => {
    const key = svg.dataset.chart;
    const geom = chartGeom[key];
    const tip = svg.parentElement && svg.parentElement.querySelector('.chart-tip');
    if (!geom || !tip) return;
    const move = (ev) => {
      const rect = svg.getBoundingClientRect();
      if (!rect.width) return;
      const mx = ((ev.clientX - rect.left) / rect.width) * geom.W;
      let best = geom.xy[0];
      for (let i = 1; i < geom.xy.length; i += 1) {
        if (Math.abs(geom.xy[i].x - mx) < Math.abs(best.x - mx)) best = geom.xy[i];
      }
      const val = key === 'health' ? `${Math.round(best.v)}%` : `${Math.round(best.v)}°C`;
      tip.textContent = `${fmtDate(best.t)} · ${val}`;
      tip.style.left = `${(best.x / geom.W) * 100}%`;
      tip.style.top = `${(best.y / geom.H) * 100}%`;
      tip.classList.add('show');
    };
    const leave = () => tip.classList.remove('show');
    svg.addEventListener('mousemove', move);
    svg.addEventListener('mouseleave', leave);
    svg.addEventListener('touchstart', (ev) => {
      if (ev.touches && ev.touches[0]) {
        const touch = ev.touches[0];
        move({ clientX: touch.clientX });
      }
    }, { passive: true });
  });
}
