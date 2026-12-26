import { $, $$, esc, fmtBytes } from './core.js';

const pickerPaths = {
  surface: '<path d="M3 8V5q0-2 2-2h3m8 0h3q2 0 2 2v3m0 8v3q0 2-2 2h-3m-8 0H5q-2 0-2-2v-3M2 12h20"/><path d="M7 8h10M7 16h10"/>',
  bad: '<circle cx="10" cy="10" r="7"/><path d="m15 15 6 6M6 10h2l1.5-3 2 6 1.5-3h1"/>',
  link: '<path d="M5 12h14m-6-6 6 6-6 6"/>',
  check: '<path d="m5 12 4.5 4.5L19 7"/>',
  prev: '<path d="m15 6-6 6 6 6"/>',
  next: '<path d="m9 6 6 6-6 6"/>',
  cylinder: '<ellipse cx="12" cy="5.5" rx="8" ry="3"/><path d="M4 5.5v13c0 4 16 4 16 0v-13M4 12c0 4 16 4 16 0"/>',
  block: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
};

export function pickerIcon(name) {
  return `<svg class="line-icon" viewBox="0 0 24 24" aria-hidden="true">${pickerPaths[name]}</svg>`;
}

function driveChoice(disk, selected, page) {
  const kind = ['nvme', 'ssd', 'hdd'].includes(disk.kind) ? disk.kind : 'hdd';
  const model = disk.model || '未知硬盘';
  const path = disk.device || disk.path || '未知路径';
  const capacity = fmtBytes(disk.size);
  const protocol = disk.protocol === 'NVME' ? 'NVMe' : disk.protocol;
  const type = {nvme:'NVMe', ssd:'SSD', hdd:'HDD'}[kind];
  const media = protocol && protocol !== type ? `${protocol} · ${type}` : type;
  const serial = disk.serial ? `SN ${disk.serial}` : '';
  const label = [model, path, capacity, media, serial].filter(Boolean).join('，');
  return `<button class="surface-disk-tab${selected ? ' active' : ''}" type="button"
    data-${page}-disk="${esc(disk.id)}" aria-pressed="${selected}" title="${esc(label)}" aria-label="${esc(label)}">
    <span class="picker-top">
      <img class="picker-art" src="/images/drive-${kind}.svg" width="54" height="42" alt="" draggable="false">
      <span class="picker-id">
        <span class="picker-capacity">${esc(capacity)}</span>
        <span class="surface-disk-device">${esc(path)}</span>
      </span>
      <span class="picker-selection" aria-hidden="true">
        <span class="picker-action">${selected ? '已选中' : '点按选择'}</span>
        <span class="picker-check">${pickerIcon('check')}</span>
      </span>
    </span>
    <strong class="picker-model">${esc(model)}</strong>
    <span class="picker-meta"><span>${esc(media)}</span>${serial ? `<span class="picker-serial">${esc(serial)}</span>` : ''}</span>
  </button>`;
}

export function testHeader(disks, selected, page) {
  const surface = page === 'surface';
  const title = surface ? '表面测试' : '坏道检测';
  const note = surface
    ? '只读测试无需口令。写入、刷新或修复会改写数据，需验证口令。'
    : '柱面检测和 LBA 块读均为只读操作。仅柱面模式支持写零修复。';
  const link = selected
    ? `<a class="btn ghost picker-detail" href="#/disk/${encodeURIComponent(selected.id)}" title="查看 ${esc(selected.device || selected.model || '当前硬盘')} 详情" aria-label="查看硬盘详情">
        <span><span class="hide-sm">查看</span>硬盘详情</span>${pickerIcon('link')}</a>`
    : '';
  const choices = disks.map(d => driveChoice(d, d.id === selected?.id, page)).join('');
  return `<div class="test-header">
    <div class="test-heading">
      <span class="test-mark">${pickerIcon(page)}</span>
      <h2>${title}</h2>
      <p>${note}</p>
      <div class="picker-tools">
        <div class="picker-arrows" hidden>
          <button type="button" data-scroll-picker="-1" aria-label="向左浏览硬盘">${pickerIcon('prev')}</button>
          <span class="picker-position" aria-label="浏览位置"></span>
          <button type="button" data-scroll-picker="1" aria-label="向右浏览硬盘">${pickerIcon('next')}</button>
        </div>
        ${link}
      </div>
    </div>
    ${disks.length ? `<div class="surface-disk-picker" role="group" aria-label="选择${title}的目标硬盘">${choices}</div>` : ''}
  </div>`;
}

function cardStep(strip) {
  return strip.children.length < 2 ? 0 : strip.children[1].offsetLeft - strip.children[0].offsetLeft;
}

function updatePickerArrows(strip) {
  const arrows = $('.picker-arrows', strip.parentElement);
  const limit = strip.scrollWidth - strip.clientWidth;
  arrows.hidden = limit <= 1;
  if (arrows.hidden) return;
  const step = cardStep(strip);
  if (step) {
    const start = Math.max(0, Math.round(strip.scrollLeft / step));
    const total = strip.children.length;
    const end = Math.min(total, start + Math.max(1, Math.round(strip.clientWidth / step)));
    const range = end > start + 1 ? `${start + 1}–${end}` : end;
    const position = $('.picker-position', arrows);
    const text = `${range} / ${total}`;
    if (position.textContent !== text) position.textContent = text;
  }
  arrows.firstElementChild.disabled = strip.scrollLeft <= 1;
  arrows.lastElementChild.disabled = strip.scrollLeft >= limit - 1;
}

function centerChoice(strip, choice) {
  const step = cardStep(strip);
  if (choice && step) {
    const slots = Math.max(1, Math.round(strip.clientWidth / step));
    const index = Array.from(strip.children).indexOf(choice);
    const first = Math.max(0, index - Math.floor((slots - 1) / 2));
    strip.scrollLeft = first * step;
  }
  updatePickerArrows(strip);
}

export function alignPicker() {
  const strip = $('.view:not(.hidden) .surface-disk-picker');
  if (strip) centerChoice(strip, $('.active', strip));
}

// Scrolling and keyboard focus never change the target. Only activating a button switches disks.
export function mountTestView(view, html) {
  const hadFocus = document.activeElement?.closest('.surface-disk-tab')?.closest('.view') === view;
  view.innerHTML = html;
  const strip = $('.surface-disk-picker', view);
  if (!strip) return;
  const active = $('.active', strip);
  centerChoice(strip, active);
  if (hadFocus) active?.focus({preventScroll: true});
  strip.addEventListener('scroll', () => updatePickerArrows(strip), {passive:true});
  $('.picker-arrows', view).addEventListener('click', event => {
    const control = event.target.closest('[data-scroll-picker]');
    if (!control || control.disabled) return;
    const step = cardStep(strip);
    if (step) strip.scrollBy({left: step * Number(control.dataset.scrollPicker), behavior: 'auto'});
  });
  strip.addEventListener('keydown', event => {
    const options = $$('.surface-disk-tab', strip);
    const current = options.indexOf(event.target);
    const index = { ArrowLeft:current-1, ArrowRight:current+1, Home:0, End:options.length-1 }[event.key];
    if (typeof index !== 'number' || !options[index]) return;
    event.preventDefault();
    options[index].focus({preventScroll: true});
    centerChoice(strip, options[index]);
  });
}
