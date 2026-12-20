(() => {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const TOKEN_KEY = 'vidsum_token';
  const MODE_KEY = 'vidsum_mode';
  const STAGES = {
    queued: 'En file d’attente…',
    extracting: 'Recherche des sous-titres…',
    downloading: 'Téléchargement de l’audio…',
    transcribing: 'Transcription de l’audio, cela peut prendre quelques minutes…',
    summarizing: 'Rédaction du résumé…',
  };
  const METHOD_LABELS = { 'sous-titres': 'sous-titres', whisper: 'transcription audio' };
  const FALLBACK_MODES = [
    { id: 'analyse', label: 'Analyse', emoji: '✨' },
    { id: 'summary', label: 'Résumé direct', emoji: '📝' },
    { id: 'short', label: 'Résumé court', emoji: '⚡' },
    { id: 'keypoints', label: 'Points clés', emoji: '📌' },
    { id: 'translate', label: 'Traduction', emoji: '🌍' },
  ];

  let modes = FALLBACK_MODES;
  let currentMode = 'keypoints';
  let busy = false;
  let lastSummary = '';

  const store = {
    get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* stockage indisponible */ } },
  };
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  async function api(path, options = {}, allowPrompt = true) {
    const headers = { 'Content-Type': 'application/json' };
    const token = store.get(TOKEN_KEY);
    if (token) headers['X-App-Token'] = token;
    const res = await fetch(path, { ...options, headers, cache: 'no-store' });
    if (res.status === 401 && allowPrompt) {
      const value = window.prompt('Code d’accès VidSum :');
      if (value && value.trim()) {
        store.set(TOKEN_KEY, value.trim());
        return api(path, options, false);
      }
    }
    let data = null;
    try { data = await res.json(); } catch (e) { /* réponse non JSON */ }
    if (!res.ok) {
      const detail = data && data.detail;
      throw new Error(typeof detail === 'string' ? detail : `Erreur du serveur (${res.status}).`);
    }
    return data;
  }

  function escapeHtml(s) {
    return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  }

  function inline(s) {
    return escapeHtml(s)
      .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
      .replace(/(^|[^*])\*(?!\s)([^*]+?)\*(?!\*)/g, '$1<em>$2</em>');
  }

  function md(src) {
    let html = '';
    let list = null;
    let para = [];
    const flushP = () => { if (para.length) { html += `<p>${inline(para.join(' '))}</p>`; para = []; } };
    const flushL = () => { if (list) { html += `</${list}>`; list = null; } };
    for (const raw of src.split(/\r?\n/)) {
      const line = raw.trim();
      let m;
      if (!line) { flushP(); flushL(); continue; }
      if ((m = line.match(/^(#{1,4})\s+(.*)$/))) {
        flushP(); flushL();
        const level = Math.min(m[1].length + 2, 5);
        html += `<h${level}>${inline(m[2])}</h${level}>`;
        continue;
      }
      if ((m = line.match(/^[-*•]\s+(.*)$/))) {
        flushP();
        if (list !== 'ul') { flushL(); html += '<ul>'; list = 'ul'; }
        html += `<li>${inline(m[1])}</li>`;
        continue;
      }
      if ((m = line.match(/^\d+[.)]\s+(.*)$/))) {
        flushP();
        if (list !== 'ol') { flushL(); html += '<ol>'; list = 'ol'; }
        html += `<li>${inline(m[1])}</li>`;
        continue;
      }
      flushL();
      para.push(line);
    }
    flushP(); flushL();
    return html;
  }

  function renderModes() {
    const box = $('modes');
    box.innerHTML = '';
    modes.forEach((m) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'chip';
      b.setAttribute('role', 'radio');
      b.setAttribute('aria-checked', String(m.id === currentMode));
      b.textContent = `${m.emoji} ${m.label}`;
      b.addEventListener('click', () => { currentMode = m.id; store.set(MODE_KEY, m.id); renderModes(); });
      box.appendChild(b);
    });
  }

  function showError(msg) { const el = $('error'); el.textContent = msg; el.hidden = false; }
  function hideError() { $('error').hidden = true; }
  function setProgress(msg) { const p = $('progress'); p.textContent = msg; p.hidden = !msg; }
  function setBusy(on) {
    busy = on;
    const btn = $('btn-go');
    btn.classList.toggle('is-busy', on);
    btn.textContent = on ? 'Résumé en cours…' : 'Résumer';
    if (!on) setProgress('');
  }
  const formatMinutes = (m) => (m < 1 ? 'moins d’1 min' : `${Math.round(m)} min`);

  function renderResult(r) {
    lastSummary = r.summary || '';
    $('res-title').textContent = r.title || 'Résumé';
    const mode = modes.find((m) => m.id === r.mode);
    const bits = [
      r.platform,
      mode ? mode.label : null,
      METHOD_LABELS[r.method] || r.method,
      r.minutes_saved ? `${formatMinutes(r.minutes_saved)} gagnées` : null,
    ].filter(Boolean);
    $('res-meta').textContent = bits.join(', ');
    $('res-body').innerHTML = md(lastSummary);
    const box = $('result');
    box.hidden = false;
    box.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  async function poll(jobId) {
    const started = Date.now();
    let failures = 0;
    for (;;) {
      await sleep(2000);
      let job;
      try {
        job = await api(`api/jobs/${encodeURIComponent(jobId)}`);
        failures = 0;
      } catch (e) {
        if (e instanceof TypeError && ++failures < 10) continue;
        throw e;
      }
      if (job.status === 'done') return job.result;
      if (job.status === 'error') throw new Error(job.error || 'Le traitement a échoué.');
      setProgress(STAGES[job.stage] || 'Traitement…');
      if (Date.now() - started > 45 * 60 * 1000) throw new Error('Le traitement prend trop de temps. Réessayez plus tard.');
    }
  }

  async function run() {
    if (busy) return;
    hideError();
    const url = $('url').value.trim();
    if (!url) { showError('Collez d’abord un lien vidéo.'); $('url').focus(); return; }
    if (!/^https?:\/\/\S+$/i.test(url)) { showError('Ce lien n’est pas valide : il doit commencer par http:// ou https://.'); return; }
    setBusy(true);
    setProgress('Envoi…');
    try {
      const { job_id: jobId } = await api('api/jobs', { method: 'POST', body: JSON.stringify({ url, mode: currentMode }) });
      const result = await poll(jobId);
      renderResult(result);
      loadStats();
    } catch (e) {
      showError(e instanceof TypeError ? 'Connexion au serveur impossible. Vérifiez votre réseau.' : (e.message || 'Erreur inconnue.'));
    } finally {
      setBusy(false);
    }
  }

  async function loadStats() {
    try {
      const s = await api('api/stats');
      $('st-videos').textContent = s.videos;
      $('st-minutes').textContent = s.minutes;
      $('st-platforms').textContent = s.platforms;
    } catch (e) { /* stats non bloquantes */ }
  }

  async function loadHistory() {
    const list = $('history-list');
    const note = (text) => {
      list.innerHTML = '';
      const li = document.createElement('li');
      li.className = 'empty';
      li.textContent = text;
      list.appendChild(li);
    };
    note('Chargement…');
    try {
      const items = await api('api/history');
      if (!items.length) { note('Aucune vidéo résumée pour l’instant. Collez un lien pour commencer.'); return; }
      list.innerHTML = '';
      items.forEach((it) => {
        const li = document.createElement('li');
        const b = document.createElement('button');
        b.type = 'button';
        b.className = 'hist-item';
        const t = document.createElement('span');
        t.className = 'hist-title';
        t.textContent = it.title || it.url;
        const m = document.createElement('span');
        m.className = 'hist-meta';
        const mode = modes.find((x) => x.id === it.mode);
        const date = new Date(it.created_at * 1000).toLocaleDateString('fr-FR', { day: 'numeric', month: 'short' });
        m.textContent = [it.platform, mode ? `${mode.emoji} ${mode.label}` : it.mode, date].filter(Boolean).join(', ');
        b.append(t, m);
        b.addEventListener('click', () => renderResult(it));
        li.appendChild(b);
        list.appendChild(li);
      });
    } catch (e) {
      note(e.message);
    }
  }

  function togglePanel(id) {
    const el = $(id);
    const show = el.hidden;
    ['history', 'tips'].forEach((p) => { $(p).hidden = true; });
    el.hidden = !show;
    if (show) {
      if (id === 'history') loadHistory();
      el.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  }

  async function copySummary() {
    const btn = $('btn-copy');
    try {
      await navigator.clipboard.writeText(lastSummary);
      btn.textContent = 'Copié';
    } catch (e) {
      btn.textContent = 'Échec';
    }
    setTimeout(() => { btn.textContent = 'Copier'; }, 1500);
  }

  async function paste() {
    try {
      const text = await navigator.clipboard.readText();
      if (text) { $('url').value = text.trim(); hideError(); }
    } catch (e) {
      $('url').focus();
    }
  }

  async function init() {
    $('btn-go').addEventListener('click', run);
    $('url').addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); run(); } });
    $('btn-history').addEventListener('click', () => togglePanel('history'));
    $('btn-tips').addEventListener('click', () => togglePanel('tips'));
    $('btn-copy').addEventListener('click', copySummary);
    $('btn-paste').addEventListener('click', paste);
    const shared = new URLSearchParams(location.search).get('url');
    if (shared) {
      $('url').value = shared;
      // nettoie le ?url= de l'URL pour ne pas re-déclencher au rechargement
      try {
        const u = new URL(location.href);
        u.searchParams.delete('url');
        history.replaceState(null, '', u);
      } catch (e) { /* ignore */ }
      // lance automatiquement le résumé (flux « Partager → résumé »)
      run();
    }
    const savedMode = store.get(MODE_KEY);
    if (savedMode && FALLBACK_MODES.some((m) => m.id === savedMode)) currentMode = savedMode;
    renderModes();
    try {
      const m = await api('api/modes');
      if (Array.isArray(m) && m.length) { modes = m; renderModes(); }
    } catch (e) { /* modes par défaut */ }
    await loadStats();
  }

  init();
})();
