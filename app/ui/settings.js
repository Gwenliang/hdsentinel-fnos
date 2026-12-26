import { $, state, setText, api, toast, updateMonitorChip, applySettings } from './core.js';

function renderSettingsValues(s) {
  if (!s) return;
  $('#setInterval').value = s.interval;
  $('#setRetain').value = s.retain_days;
  $('#setRepeat').value = s.repeat_min;
  $('#setSnapshotAuto').value = String(s.snapshot_auto_hours ?? 6);
  if ($('#setSnapshotKeepDays')) $('#setSnapshotKeepDays').value = s.snapshot_keep_days ?? 180;
  if ($('#setSnapshotKeepMax')) $('#setSnapshotKeepMax').value = s.snapshot_keep_max ?? 500;
  $('#setAvoidSpinup').checked = Boolean(s.avoid_spinup);
  $('#setNotifyRecover').checked = Boolean(s.notify_recover);
  $('#setHealthWarn').value = s.health_warn;
  $('#setHealthCrit').value = s.health_crit;
  $('#setWarnHdd').value = s.temp_warn && s.temp_warn.hdd;
  $('#setCritHdd').value = s.temp_crit && s.temp_crit.hdd;
  $('#setWarnSsd').value = s.temp_warn && s.temp_warn.ssd;
  $('#setCritSsd').value = s.temp_crit && s.temp_crit.ssd;
  $('#setWarnNvme').value = s.temp_warn && s.temp_warn.nvme;
  $('#setCritNvme').value = s.temp_crit && s.temp_crit.nvme;
  $('#setWebhook').value = s.webhook_url || '';
  $('#setPushToken').value = '';
  $('#setPushToken').placeholder = s.pushplus_configured ? '已配置，留空保持不变' : '未配置';
  $('#pushTokenHint').textContent = s.pushplus_configured
    ? '已保存一个 Token。留空保持不变；要更换时直接输入新的 Token。'
    : '用于微信推送。推荐使用 PushPlus。';
  $('#clearPushRow').classList.toggle('hidden', !s.pushplus_configured);
  $('#setClearPush').checked = false;
  $('#setDestructivePass').value = '';
  $('#setDestructivePass').placeholder = s.destructive_password_configured ? '已设置，留空保持不变' : '未设置';
  $('#destructivePassHint').textContent = s.destructive_password_configured
    ? '已设置破坏性测试口令。留空保持不变；要更换时直接输入新口令。'
    : '仅写 / 刷新 / 修复表面测试需要它；监控、历史和只读测试都不需要口令。';
  $('#clearDestructiveRow').classList.toggle('hidden', !s.destructive_password_configured);
  $('#setClearDestructive').checked = false;
  $('#settingsStatus').textContent = '';
  $('#testNotifyResult').textContent = '';
}
export function renderSystemInfo() {
  const data = state.overview;
  if (!data) return;
  const sys = data.system || {};
  setText('#sysHostname', sys.hostname || '--');
  setText('#sysVersion', sys.version || '--');
  setText('#sysSmartctl', sys.smartctl ? `${sys.smartctl} · ${sys.smartctl_version || ''}` : '未找到');
  setText('#sysHdsentinel', sys.hdsentinel ? `${sys.hdsentinel} · ${sys.hdsentinel_version || ''}` : '未找到，健康度回退到本应用估算');
  setText('#sysDataDir', sys.data_dir || '--');
}
export async function loadSettingsData() {
  const revision = state.settingsRevision;
  const page = state.routeId;
  if (!state.settingsDirty && state.settings?.temp_warn) renderSettingsValues(state.settings);
  renderSystemInfo();
  try {
    const [settings, overview] = await Promise.all([
      api('/api/settings'),
      api('/api/overview'),
    ]);
    if (page !== state.routeId) return;
    state.overview = overview;
    state.overviewError = '';
    const current = revision === state.settingsRevision && !state.saving;
    applySettings(current ? settings.settings : state.settings);
    if (current && !state.settingsDirty) renderSettingsValues(state.settings);
    renderSystemInfo();
    updateMonitorChip();
  } catch (err) {
    toast(err.message, 'error');
  }
}
function collectSettings() {
  const payload = {
    interval: Number($('#setInterval').value),
    retain_days: Number($('#setRetain').value),
    repeat_min: Number($('#setRepeat').value),
    snapshot_auto_hours: Number($('#setSnapshotAuto').value),
    snapshot_keep_days: Number($('#setSnapshotKeepDays').value),
    snapshot_keep_max: Number($('#setSnapshotKeepMax').value),
    avoid_spinup: $('#setAvoidSpinup').checked,
    notify_recover: $('#setNotifyRecover').checked,
    health_warn: Number($('#setHealthWarn').value),
    health_crit: Number($('#setHealthCrit').value),
    temp_warn: {
      hdd: Number($('#setWarnHdd').value),
      ssd: Number($('#setWarnSsd').value),
      nvme: Number($('#setWarnNvme').value),
    },
    temp_crit: {
      hdd: Number($('#setCritHdd').value),
      ssd: Number($('#setCritSsd').value),
      nvme: Number($('#setCritNvme').value),
    },
    webhook_url: $('#setWebhook').value.trim(),
  };
  const token = $('#setPushToken').value.trim();
  if (token) payload.pushplus_token = token;
  if ($('#setClearPush').checked) payload.clear_pushplus = true;
  const password = $('#setDestructivePass').value;
  if (password) payload.destructive_password = password;
  if ($('#setClearDestructive').checked) payload.clear_destructive_password = true;
  return payload;
}
export async function saveSettings(showToast) {
  if (state.saving) { toast('正在保存设置，请稍后再试'); return null; }
  const form = $('#settingsForm');
  if (form && !form.reportValidity()) return null;
  const payload = collectSettings();
  state.saving = true;
  form.inert = true;
  const btn = $('#saveSettingsBtn');
  if (btn) btn.disabled = true;
  try {
    const res = await api('/api/settings', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    state.settingsDirty = false;
    applySettings(res.settings, true);
    renderSettingsValues(res.settings);
    if (showToast) toast('设置已保存', 'success');
    setText('#settingsStatus', '已保存');
    return { res };
  } catch (err) {
    toast(err.message, 'error');
    setText('#settingsStatus', '保存失败');
    return null;
  } finally {
    state.saving = false;
    form.inert = false;
    if (btn) btn.disabled = false;
  }
}
export async function testNotify() {
  const result = $('#testNotifyResult');
  if (result) result.textContent = '';
  const saved = await saveSettings(false);
  if (!saved) return;
  try {
    const res = await api('/api/test_notify', { method: 'POST', body: '{}' });
    if (res.ok) {
      if (result) result.textContent = '测试通知已发送。';
      toast('测试通知已发送', 'success');
    } else {
      if (result) result.textContent = `发送失败：${res.message || '未知错误'}`;
      toast('测试通知发送失败', 'error');
    }
  } catch (err) {
    if (result) result.textContent = `发送失败：${err.message}`;
    toast(err.message, 'error');
  }
}
