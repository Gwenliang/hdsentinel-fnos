import { $, state, esc, setText, fmtRelative, fmtDate, api, toast, showMessage } from './core.js';

const LEVEL = { info: '信息', warn: '注意', crit: '危险' };

function notifyText(event) {
  if (!event.notify) return '';
  if (event.notified && event.notify_error) return `推送失败：${event.notify_error}`;
  if (event.notified) return '已推送';
  if (event.notify_error) return `推送失败，等待重试：${event.notify_error}`;
  return '等待推送';
}
const categories = {
  fault: '故障', recovery: '恢复', temperature: '温度', selftest: '自检',
  status: '状态变化', disk_removed: '硬盘移除', snapshot: '快照', other: '其他',
};

function category(event) {
  if (event.kind === 'fault_recover' || event.kind === 'recover' ||
      (event.kind === 'status' && event.level === 'info' && /恢复|(?:注意|危险)\s*→\s*良好/.test(event.title))) return 'recovery';
  if (event.kind === 'status_repeat') return 'status';
  return Object.prototype.hasOwnProperty.call(categories, event.kind) ? event.kind : 'other';
}

function eventItem(event, compact) {
  const type = category(event);
  const level = ['info', 'warn', 'crit'].includes(event.level) ? event.level : 'info';
  const badge = LEVEL[level] || '信息';
  const notify = notifyText(event);
  const msg = !compact && event.message ? `<p class="event-msg">${esc(event.message)}</p>` : '';
  const meta = [];
  const disk = state.overview?.disks?.find(d => d.id === event.disk_id);
  if (event.disk_id) meta.push(`<span title="${esc(event.disk_id)}">${esc(disk?.device || String(event.disk_id).slice(0, 8))}</span>`);
  meta.push(`<span>${esc(fmtDate(event.ts))}</span>`);
  if (notify) meta.push(`<span class="${event.notify_error ? 'push-failed' : ''}">${esc(notify)}</span>`);
  return `
    <div class="event-item level-${level} type-${type}">
      <span class="event-dot"></span>
      <div class="event-main">
        <div class="event-head">
          <span class="event-kind">${categories[type]}</span><strong class="event-title">${esc(event.title || event.message || '事件')}</strong>
          <time class="event-time" title="${esc(fmtDate(event.ts, true))}">${esc(fmtRelative(event.ts))}</time>
        </div>
        ${msg}
        <div class="event-meta"><span class="event-badge">${esc(badge)}</span>${meta.join('')}</div>
      </div>
    </div>`;
}
function renderEventList(events, el, compact) {
  if (!el) return;
  if (!events || !events.length) {
    el.innerHTML = `<div class="empty-inline">还没有事件记录。状态变化、温度越线和自检结果会出现在这里。</div>`;
    return;
  }
  el.innerHTML = events.map((e) => eventItem(e, compact)).join('');
}
let eventLog = [];
export function filterEvents() {
  const match = $('#eventFilter').value;
  const visible = eventLog.filter(event => match === 'all' || category(event) === match);
  setText('#eventCount', `显示 ${visible.length} / ${eventLog.length} 条近期记录`);
  if (!visible.length && eventLog.length) showMessage($('#eventsList'), '没有匹配的事件。');
  else renderEventList(visible, $('#eventsList'), false);
}

export async function loadEvents(silent) {
  if (state.loadingEvents) return;
  state.loadingEvents = true;
  if (!eventLog.length && !silent) showMessage($('#eventsList'), '正在读取事件…');
  try {
    const data = await api('/api/events?limit=200');
    eventLog = data.events || [];
    filterEvents();
  } catch (err) {
    if (!eventLog.length) showMessage($('#eventsList'), err.message, true);
    else if (!silent) toast(err.message, 'error');
  } finally {
    state.loadingEvents = false;
  }
}
let loadingRecent = false;
export async function loadRecentEvents() {
  if (loadingRecent) return;
  loadingRecent = true;
  try {
    const data = await api('/api/events?limit=5');
    renderEventList(data.events || [], $('#recentEvents'), true);
  } catch (err) {
    if (!$('#recentEvents').childElementCount) showMessage($('#recentEvents'), '暂时无法读取最近事件', true);
  } finally { loadingRecent = false; }
}
