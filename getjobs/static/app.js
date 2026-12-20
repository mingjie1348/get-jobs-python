/* Minimal browser glue. All pages and APIs are rendered/served by Python. */
(async function () {
  const $ = (s) => document.querySelector(s);
  const toast = (msg) => {
    const el = $('#toast');
    el.textContent = msg;
    el.classList.add('show');
    setTimeout(() => el.classList.remove('show'), 2600);
  };
  const api = async (path, opts = {}) => {
    const r = await fetch(path, {
      headers: { 'Content-Type': 'application/json' },
      ...opts
    });
    return r.json();
  };
  const post = (p, data) => api(p, { method: 'POST', body: JSON.stringify(data || {}) });
  const put = (p, data) => api(p, { method: 'PUT', body: JSON.stringify(data || {}) });

  try {
    const h = await api('/api/health');
    $('#health-pill').textContent = (h.status === 'UP') ? '● 服务正常 · Python' : '● 服务异常';
    $('#health-pill').classList.add('ok');
  } catch (e) { $('#health-pill').textContent = '● 服务不可达'; }

  const envForm = $('#env-form');
  if (envForm) envForm.addEventListener('submit', async (e) => {
    e.preventDefault();
    for (const el of envForm.querySelectorAll('input[name]')) {
      await put('/api/config/' + el.name, { value: el.value });
    }
    toast('环境配置已保存');
  });

  const aiForm = $('#ai-form');
  if (aiForm) aiForm.addEventListener('submit', async (e) => {
    e.preventDefault();
    const d = new FormData(aiForm);
    await post('/api/ai/config', { introduce: d.get('introduce'), prompt: d.get('prompt') });
    toast('AI 配置已保存');
  });
  const aiTest = $('#ai-test');
  if (aiTest) aiTest.addEventListener('click', async () => {
    const res = await api('/api/ai/chat?q=' + encodeURIComponent($('#ai-q').value));
    $('#ai-result').textContent = JSON.stringify(res, null, 2);
  });

  const cfgForm = $('#cfg-form');
  if (cfgForm) cfgForm.addEventListener('submit', async (e) => {
    e.preventDefault();
    const data = {};
    for (const el of cfgForm.querySelectorAll('input[name]')) data[el.name] = el.value;
    const res = await put('/api/' + cfgForm.dataset.platform + '/config', data);
    toast(res.message || '配置已保存');
  });

  document.addEventListener('click', async (e) => {
    const btn = e.target.closest('[data-action]');
    if (!btn) return;
    const p = btn.dataset.platform;
    const action = btn.dataset.action;
    let res;
    if (action === 'start') res = await post('/api/' + p + '/start');
    else if (action === 'stop') res = await post('/api/' + p + '/stop');
    else if (action === 'status') res = await api('/api/' + p + '/status');
    else if (action === 'logout') res = await post('/api/' + p + '/logout');
    else if (action === 'verify') res = await post('/api/' + p + '/login');
    else if (action === 'verify-finish') res = await post('/api/' + p + '/login-finish');
    else if (action === 'qr-login') res = await post('/api/' + p + '/qr-login');
    else if (action === 'qr-cancel') res = await post('/api/' + p + '/qr-login/cancel');
    else if (action === 'save-cookie') {
      res = await post('/api/' + p + '/save-cookie', { cookie: $('#cookie-input').value });
      if ($('#cookie-input')) $('#cookie-input').value = $('#cookie-input').value;
    }
    if (res) {
      toast(res.message || '完成');
      if (action === 'qr-login' || action === 'qr-cancel') {
        applyQr(res.data || {});
        if (action === 'qr-login') startQrPolling();
      } else applyStatus(res.data || {});
    }
  });

  function applyQr(d) {
    const box = $('#qr-state'), img = $('#qr-image'), link = $('#qr-link');
    if (!box) return;
    box.textContent = '扫码状态：' + (d.state || 'idle') + ' · ' + (d.message || '') +
      (d.expires_at ? '\n过期时间：' + d.expires_at : '');
    if (!img) return;
    if (d.qr_base64) {
      img.src = d.qr_base64; img.hidden = false;
      if (link) { link.href = d.qr_base64; link.hidden = false; }
    } else if (d.qr_url && d.state === 'ready') {
      img.src = d.qr_url; img.hidden = false;
      if (link) { link.href = d.qr_url; link.hidden = false; }
    } else { img.hidden = true; if (link) link.hidden = true; }
  }
  let qrTimer = null;
  function startQrPolling() {
    const seg = location.pathname.split('/').filter(Boolean)[0];
    if (!seg || !$('#qr-state')) return;
    if (qrTimer) clearInterval(qrTimer);
    qrTimer = setInterval(async () => {
      try {
        const r = await api('/api/' + seg + '/qr-login');
        const d = r.data || {};
        applyQr(d);
        if (['logged_in', 'expired', 'error', 'cancelled'].includes(d.state)) clearInterval(qrTimer);
      } catch (e) {}
    }, 2500);
  }

  document.querySelectorAll('.chip[data-type]').forEach((chip) => {
    chip.addEventListener('click', async () => {
      const p = location.pathname.split('/').filter(Boolean)[0];
      const res = await api('/api/' + p + '/config/options/' + chip.dataset.type);
      $('#option-result').textContent = JSON.stringify(res.data, null, 2);
    });
  });

  function applyStatus(s) {
    if (!$('#st-status')) return;
    if (s.status) $('#st-status').textContent = s.status;
    if (s.message) $('#st-message').textContent = s.message;
    if (s.scanned !== undefined) $('#st-scanned').textContent = s.scanned;
  }
  window.__applyStatus = applyStatus;

  if ($('#status-box') && typeof EventSource !== 'undefined') {
    const p = location.pathname.split('/').filter(Boolean)[0];
    const es = new EventSource('/api/' + p + '/stream');
    es.onmessage = (ev) => { try { applyStatus(JSON.parse(ev.data)); } catch (e) {} };
    es.addEventListener('progress', (ev) => { try { applyStatus(JSON.parse(ev.data)); } catch (e) {} });
    es.addEventListener('status', (ev) => { try { applyStatus(JSON.parse(ev.data)); } catch (e) {} });
    es.addEventListener('login', (ev) => {
      try {
        const d = JSON.parse(ev.data);
        const box = $('#verify-session');
        if (box && d.platform === p) box.textContent = '会话状态：' + d.state + ' · ' + (d.message || '');
      } catch (e) {}
    });
    es.addEventListener('qrlogin', (ev) => {
      try { const d = JSON.parse(ev.data); if (d.platform === p) applyQr(d); } catch (e) {}
    });
  }

  // Load the current verification session state once on page open.
  (async () => {
    const seg = location.pathname.split('/').filter(Boolean)[0];
    const box = $('#verify-session');
    if (!box || !seg) return;
    try {
      const r = await api('/api/' + seg + '/login-status');
      const s = (r.data && r.data.session) || {};
      box.textContent = '会话状态：' + (s.state || 'idle') + ' · ' + (s.message || '');
      if (s.state === 'waiting_user') box.textContent += '\n（请在 WSLg 桌面完成验证）';
    } catch (e) {}
    if ($('#qr-state')) {
      try {
        const q = await api('/api/' + seg + '/qr-login');
        const d = q.data || {};
        applyQr(d);
        if (['ready', 'scanned', 'starting'].includes(d.state)) startQrPolling();
      } catch (e) {}
    }
  })();
})();
