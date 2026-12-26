import { $$, api, state, fmtTemp } from './core.js';

const cache = new Map();
const refreshMs = 5 * 60 * 1000;
const day = 24 * 3600;

// Use a fixed 24-hour window. Missing readings should not create a fictitious slope.
function plot(points) {
  const end = Date.now() / 1000;
  const start = end - day;
  const samples = points.filter(p => p && p.t >= start && p.t <= end + 60)
    .sort((a, b) => a.t - b.t);
  const temps = samples.filter(p => p.temp != null && Number.isFinite(+p.temp)).map(p => +p.temp);
  if (temps.length < 2) return { html: '—', title: '过去 24 小时内的温度样本不足' };
  const min = Math.min(...temps);
  const max = Math.max(...temps);
  const mid = (min + max) / 2;
  const span = Math.max(8, max - min);
  const gap = Math.max(900, 3 * Number(state.settings?.interval || 60));
  const segments = [];
  let segment, previous;
  for (const p of samples) {
    if (p.temp == null || !Number.isFinite(+p.temp)) { segment = null; continue; }
    if (!segment || p.t - previous > gap) {
      segment = [];
      segments.push(segment);
    }
    const x = (2 + Math.min(1, (p.t - start) / day) * 126).toFixed(1);
    const y = (17 - ((p.temp - mid) / span) * 26).toFixed(1);
    segment.push({x, y});
    previous = p.t;
  }
  const paths = segments.map(seg => {
    const first = seg[0], last = seg[seg.length - 1];
    if (seg.length === 1) return `<circle cx="${first.x}" cy="${first.y}" r="1.5"/>`;
    const d = 'M' + seg.map(p => `${p.x} ${p.y}`).join(' L');
    return `<path class="temp-area" d="${d} L${last.x} 33 L${first.x} 33 Z"/><path class="temp-line" d="${d}"/>`;
  }).join('');
  const tail = segments[segments.length - 1];
  const last = tail[tail.length - 1];
  const title = `24 小时温度 · 最低 ${fmtTemp(min)} °C，最高 ${fmtTemp(max)} °C`;
  const html = `<svg viewBox="0 0 130 34" preserveAspectRatio="none" aria-hidden="true">${paths}
    <circle cx="${last.x}" cy="${last.y}" r="3"/></svg>`;
  return {html, title};
}

function draw(element, data) {
  if (!element.isConnected || element.dataset.updated === String(data.time)) return;
  element.innerHTML = data.html;
  element.title = data.title;
  element.setAttribute('aria-label', data.title);
  element.dataset.updated = String(data.time);
}

async function loadTrend(element) {
  const id = element.closest('.disk-card').dataset.id;
  let entry = cache.get(id);
  if (!entry || Date.now() - entry.time > refreshMs) {
    const time = Date.now();
    const promise = api(`/api/history/${encodeURIComponent(id)}?hours=24`)
      .then(data => plot(data.points || []))
      .catch(() => ({html:'—', title:'暂时无法读取温度历史'}));
    entry = {promise, time};
    cache.set(id, entry);
  }
  draw(element, { ...await entry.promise, time: entry.time });
}

// Do not request history for off-screen disks or the narrow list layout.
const observer = typeof IntersectionObserver === 'undefined' ? null : new IntersectionObserver(entries => {
  for (const {target, isIntersecting} of entries) {
    if (isIntersecting && !document.hidden && state.view === 'dashboard') loadTrend(target);
  }
});

export function updateTrends(grid) {
  if (!observer) return;
  observer.disconnect();
  const ids = new Set((state.overview.disks || []).map(d => d.id));
  for (const id of cache.keys()) if (!ids.has(id)) cache.delete(id);
  for (const element of $$('.drive-trend', grid)) observer.observe(element);
}
