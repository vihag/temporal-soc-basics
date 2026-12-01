// SOC console: polls the API and renders. Plain JS, no framework.
let UI = `http://${location.hostname}:8233`;  // Temporal UI; port comes from /api/meta
let selected = new URLSearchParams(location.search).get('case');  // ?case=<id> preselects
let current = null, lastJson = '', draftView = null, recordsOpen = false, seen = false;

const $ = id => document.getElementById(id);
const val = id => $(id).value.trim();
const setv = (id, v) => { $(id).value = v; };
const esc = s => String(s ?? '').replace(/[&<>]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;'}[c]));
const badge = s => `<span class="badge ${esc(s).replace(/ /g, '_')}">${esc(s)}</span>`;
const time = iso => new Date(iso).toLocaleTimeString();
$('ui-link').href = UI;
fetch('/api/meta').then(r => r.json()).then(m => { UI = `http://${location.hostname}:${m.ui_port}`; $('ui-link').href = UI; });

async function api(url, body) {
  const r = await fetch(url, body === undefined ? {} : {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}

// ---- Case list ----
async function refreshList() {
  const cases = await api('/api/cases');
  $('empty').classList.toggle('hidden', cases.length > 0);
  cases.forEach(c => { if (c.deadline) deadlines[c.id] = new Date(c.deadline); });
  const listed = cases.some(c => c.id === selected);
  if (listed) seen = true;
  else if (selected && seen) clearSelection();  // it was listed and now isn't: e.g. after a reset
  $('rows').innerHTML = cases.map(c => `
    <tr class="${c.id === selected ? 'sel' : ''}" onclick="select('${c.id}')">
      <td>${esc(c.id)}</td><td>${badge(c.status)}${c.no_worker ? ' <span class="muted small" title="No worker to answer the query: stage comes from the CaseStatus search attribute">no worker</span>' : ''}</td><td>${c.drafts ?? ''}</td>
      <td>${c.status === 'PENDING_REVIEW' ? '<span class="countdown" data-case="' + c.id + '"></span>' : ''}</td></tr>`).join('');
  tick();
}
function select(id) { $('update-result').className = 'hidden'; selected = id; seen = false; lastJson = ''; draftView = null; refreshDetail(); refreshList(); }

// ---- Selected case ----
async function refreshDetail() {
  if (!selected) { showDetail(false); return; }
  let c;
  try { c = await api(`/api/cases/${selected}`); } catch { return; }
  showDetail(true);
  current = c;
  const json = JSON.stringify(c);
  if (json === lastJson) return;  // nothing changed: keep scroll position and open sections
  lastJson = json;
  const waiting = c.status === 'PENDING_REVIEW';
  document.querySelectorAll('.act').forEach(b => { b.disabled = !waiting; });
  const prefix = c.id.split('-')[1];
  const guide = {fp: 'benign', crit: 'critical', int: 'interactive', esc: 'escalation', bad: 'malformed'}[prefix];
  $('head').innerHTML = `
    <span class="head-title">${esc(c.id)}</span>${badge(c.status)}
    <div class="meta">
      <span>Severity: <b>${esc(c.severity || '?')}</b></span><span>Drafts: <b>${c.drafts ?? 0}</b></span>
      ${c.ticket_id ? `<span>Ticket: <b>${esc(c.ticket_id)}</b></span>` : ''}
      ${waiting ? `<span>Review timer: <span class="countdown" data-case="${c.id}"></span></span>` : ''}
      ${c.pdf ? `<a href="/${c.pdf}" target="_blank">PDF (draft ${c.drafts})</a>` : ''}
      <a href="${UI}/namespaces/default/workflows/${c.id}" target="_blank">Event history ↗</a>
      ${guide ? `<a href="#" onclick="openGuide('${guide}', false); return false">Guide</a>` : ''}
    </div>${c.note ? `<div class="meta">${esc(c.note)}</div>` : ''}`;
  $('inflight').innerHTML = c.pending.map(p => `
    <div class="inflight ${p.attempt > 1 ? 'retrying' : ''}">In flight: <b>${esc(p.activity)}</b>, attempt ${p.attempt}
    ${p.last_error ? `, last error: <i>${esc(p.last_error.split('\n')[0])}</i>` : ''}</div>`).join('');
  renderDraft(c);
  $('tools').innerHTML = (c.tools || []).map(t => `
    <details><summary>${esc(t.tool)} ${esc(t.arg)}: ${t.rows.length} results</summary>${table(t.rows)}</details>`).join('') || '<span class="muted">None yet. Use Widen or a MITRE lens.</span>';
  $('audit').innerHTML = (c.audit || []).map(a => `<li>${time(a.when)} <span class="who">${esc(a.who)}</span>: ${esc(a.what)}</li>`).join('');
  tick();
}
function showDetail(on) { $('detail').classList.toggle('hidden', !on); $('placeholder').classList.toggle('hidden', on); }

function renderDraft(c) {
  const h = c.history || [];
  if (!h.length) { $('draft-tabs').innerHTML = ''; $('draft').innerHTML = '<span class="muted">No draft yet.</span>'; return; }
  const n = draftView ?? h.length;
  $('draft-tabs').innerHTML = h.map(d => `<button class="${d.n === n ? 'on' : ''}" onclick="draftView=${d.n}; lastJson=''; refreshDetail()">Draft ${d.n}</button>`).join('');
  const d = h[n - 1], prev = new Set(n > 1 ? h[n - 2].text.split('\n') : []);
  $('draft').innerHTML = `<div class="round">Round ${d.n} · ${esc(d.label)}</div><div class="draft">` +
    d.text.split('\n').map(line => `<div class="${n > 1 && !prev.has(line) && line.trim() ? 'add' : ''}">${esc(line)}</div>`).join('') + '</div>';
}

function table(rows) {
  if (!rows.length) return '<span class="muted">No rows.</span>';
  const cols = Object.keys(rows[0]);
  return `<table class="tools"><tr>${cols.map(k => `<th>${esc(k)}</th>`).join('')}</tr>` +
    rows.map(r => `<tr>${cols.map(k => `<td>${esc(r[k])}</td>`).join('')}</tr>`).join('') + '</table>';
}

// Live countdown to the review timer (deadline comes from the workflow's query).
const deadlines = {};
function tick() {
  if (current?.review_deadline) deadlines[current.id] = new Date(current.review_deadline);
  document.querySelectorAll('.countdown').forEach(el => {
    const d = deadlines[el.dataset.case];
    if (!d) return;
    const s = Math.max(0, Math.round((d - Date.now()) / 1000));
    el.textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')} left`;
  });
}

// ---- Actions ----
// Reject / Rewrite / Widen / Lens are Signals: fire-and-forget, enabled only while a draft waits.
async function decide(decision, text = '') {
  if (decision !== 'APPROVE' && !text) { alert('Please fill in the field next to the button.'); return; }
  await api(`/api/cases/${selected}/signal`, {decision, text});
  if (decision === 'REWRITE') setv('feedback', '');
}
// Approve is an Update, always enabled on purpose: the workflow's validator decides and answers.
async function decideUpdate(decision) {
  const el = $('update-result');
  el.className = ''; el.textContent = 'Update sent, waiting for the workflow to answer…';
  try {
    el.textContent = 'Update result: ' + (await api(`/api/cases/${selected}/update`, {decision})).result;
  } catch (e) {
    el.className = 'err';
    el.textContent = (() => { try { return JSON.parse(e.message).detail; } catch { return e.message; } })();
  }
}

const SERVICES = [['mock-llm', 'LLM'], ['mock-splunk', 'Splunk'], ['mock-soar', 'SOAR'], ['postgres', 'Postgres'], ['worker', 'Worker']];
function renderChaos(status = {}) {
  const dot = s => `<span class="dot ${status[s] === 'running' ? '' : 'off'}"></span>`;
  $('chaos').innerHTML =
    SERVICES.map(([s, l]) => `<div class="lbl">${dot(s)}${l}</div>`).join('') + '<div class="lbl">SOAR glitch</div>' +
    SERVICES.map(([s]) => `<button onclick="chaos('${s}','start')">START</button>`).join('') +
    `<button onclick="api('/api/chaos/soar-lose-reply', {})" title="SOAR files the next ticket, then the reply is lost (502: retried)">lose next reply</button>` +
    SERVICES.map(([s]) => `<button onclick="chaos('${s}','stop')">STOP</button>`).join('') +
    `<button onclick="api('/api/chaos/soar-reject', {})" title="SOAR refuses the next ticket for good (422: non-retryable), so containment is rolled back">reject next ticket</button>`;
}
async function chaos(s, action) { await api(`/api/chaos/${s}/${action}`, {}); refreshServices(); }
async function refreshServices() { try { renderChaos(await api('/api/services')); } catch {} }

async function resetAll() {
  if (!confirm('End all cases and clear tickets, database and PDFs?')) return;
  await api('/api/reset', {});
  closeModal(); clearSelection(); $('update-result').className = 'hidden'; refreshList(); refreshServices();
}
function clearSelection() {
  selected = null; current = null; lastJson = ''; draftView = null;
  showDetail(false);
  history.replaceState(null, '', '/');
}

// ---- Modals: scenario guide, records ----
function openGuide(name, withStart = true) {
  const g = GUIDES[name];
  const bullets = (label, xs) => (xs || []).map(x => `<li><b>${label}:</b> ${x}</li>`).join('');
  $('modal-body').innerHTML = `<h2>${g.title}</h2><p>${g.summary}</p><p class="muted small">"Watch event history" means the Temporal UI (http://localhost:8233). Open the case's workflow from the case card with Event history ↗.</p>
    <div class="aha"><b>Without Temporal you would build:</b><ul>${g.without.map(x => `<li>${x}</li>`).join('')}</ul></div>` +
    g.runs.map(run => (run.name ? `<h3>${run.name}</h3>` : '') + '<ol class="stepper">' + run.steps.map(s => `
      <li><b>${s.click || 'Watch: ' + s.watch}</b><ul class="parts">${bullets('See', s.see)}${bullets('Watch event history', s.ui)}
        <li><b>Feature:</b> <span class="construct">${s.f}</span></li>${s.why ? bullets('Why it matters', [s.why]) : ''}</ul></li>`).join('') + '</ol>').join('') +
    (withStart ? `<button class="primary big" onclick="startScenario('${name}')">Start scenario</button>` : '');
  recordsOpen = false;
  $('modal').classList.remove('hidden');
}
async function startScenario(name) { closeModal(); const r = await api(`/api/scenario/${name}`, {}); select(r.id); }
function closeModal() { $('modal').classList.add('hidden'); recordsOpen = false; }

async function openRecords() { recordsOpen = true; $('modal').classList.remove('hidden'); renderRecords(); }
async function renderRecords() {
  if (!recordsOpen) return;
  const r = await api('/api/records');
  const tickets = Object.entries(r.tickets).map(([key, t]) => ({ticket: t.ticket_id, idempotency_key: key, requests_received: t.requests, pdf: t.pdf}));
  const contained = Object.values(r.containment).map(a => ({idempotency_key: a.key, action: a.action, target: a.target, state: a.state}));
  $('modal-body').innerHTML = `<h2>SOAR tickets</h2>
    <p class="muted">One row per idempotency key. "requests received" counts every submit, including Temporal's retries.</p>${table(tickets)}
    <h2 style="margin-top:16px">SOAR containment actions</h2>
    <p class="muted">Done before filing. "rolled back" = undone by the compensation when filing failed for good.</p>${table(contained)}
    <h2 style="margin-top:16px">App database (Postgres): cases</h2>
    <p class="muted">The SOC app's own system of record, written by the save_case activity (upsert by workflow id).</p>${table(r.db)}
    ${r.errors.map(e => `<p class="muted">⚠ ${esc(e)}</p>`).join('')}`;
}

setInterval(() => { refreshList().catch(() => {}); refreshDetail(); refreshServices(); renderRecords(); }, 1500);
setInterval(tick, 1000);
renderChaos(); refreshList(); refreshDetail(); refreshServices();
const open = new URLSearchParams(location.search).get('open');  // ?open=records or ?open=<scenario>
if (open === 'records') openRecords(); else if (GUIDES[open]) openGuide(open);
