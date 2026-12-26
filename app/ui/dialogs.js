import { $, $$, esc } from './core.js';

// One focus scope for all three confirmation flows.
let opener;
function openDialog(modal) {
  opener = document.activeElement;
  $('.app-shell').inert = true;
  modal.classList.remove('hidden');
  modal.addEventListener('keydown', wrapFocus);
  ($('input', modal) || $('#modalCancel')).focus();
}
function wrapFocus(event) {
  if (event.key !== 'Tab') return;
  const fields = $$('button:enabled, input:enabled', event.currentTarget);
  const first = fields[0], last = fields[fields.length - 1];
  if (document.activeElement === (event.shiftKey ? first : last)) {
    event.preventDefault();
    (event.shiftKey ? last : first).focus();
  }
}
function closeDialog(modal) {
  modal.classList.add('hidden');
  modal.removeEventListener('keydown', wrapFocus);
  $('#modalBody').replaceChildren();
  $('.app-shell').inert = false;
  if (opener?.isConnected) opener.focus({preventScroll:true});
  opener = null;
}

export function confirmDialog(title, body, okText, okClass) {
  return new Promise((resolve) => {
    const modal = $('#modal');
    const ok = $('#modalOk');
    const cancel = $('#modalCancel');
    $('#modalTitle').textContent = title;
    $('#modalBody').textContent = body;
    ok.textContent = okText || '确定';
    ok.className = `btn ${okClass || 'danger'}`;
    ok.disabled = false;
    const finish = (value) => {
      closeDialog(modal);
      ok.removeEventListener('click', onOk);
      cancel.removeEventListener('click', onCancel);
      document.removeEventListener('keydown', onKey);
      resolve(value);
    };
    const onOk = () => finish(true);
    const onCancel = () => finish(false);
    const onKey = (ev) => { if (ev.key === 'Escape') finish(false); };
    ok.addEventListener('click', onOk);
    cancel.addEventListener('click', onCancel);
    document.addEventListener('keydown', onKey);
    openDialog(modal);
  });
}

function confirmTypedDialog(title, body, required, okText, danger) {
  return new Promise((resolve) => {
    const modal = $('#modal');
    const ok = $('#modalOk');
    const cancel = $('#modalCancel');
    const bodyEl = $('#modalBody');
    $('#modalTitle').textContent = title;
    bodyEl.innerHTML = `
      <p class="modal-text"></p>
      <label class="typed-label" for="modalTypedInput">确认文本</label>
      <input id="modalTypedInput" class="modal-input" type="text" autocomplete="off" spellcheck="false" autocapitalize="characters">
      <p class="typed-hint">请输入 <code>${esc(required)}</code> 后确认</p>`;
    bodyEl.querySelector('.modal-text').textContent = body;
    const input = $('#modalTypedInput');
    ok.textContent = okText || '确定';
    ok.className = `btn ${danger === false ? 'primary' : 'danger'}`;
    ok.disabled = true;
    const finish = (value) => {
      closeDialog(modal);
      ok.disabled = false;
      ok.removeEventListener('click', onOk);
      cancel.removeEventListener('click', onCancel);
      input.removeEventListener('input', onInput);
      document.removeEventListener('keydown', onKey);
      resolve(value);
    };
    const onOk = () => finish(true);
    const onCancel = () => finish(false);
    const onInput = () => { ok.disabled = input.value.trim() !== required; };
    const onKey = (ev) => { if (ev.key === 'Escape') finish(false); };
    ok.addEventListener('click', onOk);
    cancel.addEventListener('click', onCancel);
    input.addEventListener('input', onInput);
    document.addEventListener('keydown', onKey);
    openDialog(modal);
  });
}

export function confirmDestructiveDialog(title, body, ackText, confirmWord, okText) {
  return new Promise((resolve) => {
    const modal = $('#modal');
    const ok = $('#modalOk');
    const cancel = $('#modalCancel');
    const bodyEl = $('#modalBody');
    $('#modalTitle').textContent = title;
    bodyEl.innerHTML = `
      <p class="modal-text"></p>
      <label class="typed-label" for="modalDestructivePass">破坏性测试口令</label>
      <input id="modalDestructivePass" class="modal-input" type="password" autocomplete="current-password">
      <label class="check-line modal-check" for="modalDestructiveAck">
        <input id="modalDestructiveAck" type="checkbox">
        <span></span>
      </label>
      <p class="typed-hint">口令验证通过后才会开始；提交后仍会由服务器校验。</p>`;
    bodyEl.querySelector('.modal-text').textContent = body;
    bodyEl.querySelector('.modal-check span').textContent = ackText;
    const input = $('#modalDestructivePass');
    const ack = $('#modalDestructiveAck');
    ok.textContent = okText || '确认开始';
    ok.className = 'btn danger';
    ok.disabled = true;
    const update = () => { ok.disabled = input.value === '' || !ack.checked; };
    const finish = (value) => {
      closeDialog(modal);
      ok.disabled = false;
      ok.removeEventListener('click', onOk);
      cancel.removeEventListener('click', onCancel);
      input.removeEventListener('input', update);
      ack.removeEventListener('change', update);
      document.removeEventListener('keydown', onKey);
      resolve(value);
    };
    const onOk = () => finish({ password: input.value, confirm: confirmWord });
    const onCancel = () => finish(null);
    const onKey = (ev) => { if (ev.key === 'Escape') finish(null); };
    ok.addEventListener('click', onOk);
    cancel.addEventListener('click', onCancel);
    input.addEventListener('input', update);
    ack.addEventListener('change', update);
    document.addEventListener('keydown', onKey);
    openDialog(modal);
  });
}
