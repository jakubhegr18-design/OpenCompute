"""Small dependency-free Coordinator dashboard."""

from __future__ import annotations

from fastapi.responses import HTMLResponse


def dashboard_response() -> HTMLResponse:
    """Return the local dashboard shell.

    The admin credential is entered by the operator and kept only in the
    browser session; it is never embedded in the page or sent to the server
    except in Authorization headers for existing admin API calls.
    """
    return HTMLResponse(_DASHBOARD_HTML)


_DASHBOARD_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>OpenCompute Coordinator</title>
  <style>
    :root { color-scheme: dark; font-family: system-ui, sans-serif; }
    body { margin: 0; background: #10141c; color: #e8edf5; }
    main { max-width: 1100px; margin: auto; padding: 2rem; }
    h1 { margin-top: 0; }
    .bar, .card { background: #192130; border: 1px solid #2d3b50; border-radius: 12px; padding: 1rem; }
    .bar { display: flex; gap: .75rem; flex-wrap: wrap; align-items: end; }
    label { display: grid; gap: .35rem; font-size: .85rem; color: #aebbd0; }
    input, button { border: 1px solid #41536d; border-radius: 7px; padding: .6rem .7rem; font: inherit; }
    input { background: #0e131b; color: #fff; min-width: 260px; }
    button { background: #2a77d4; color: #fff; cursor: pointer; }
    button.secondary { background: #273448; }
    #message { min-height: 1.4rem; margin: 1rem 0; color: #9cc7ff; }
    .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 1rem; }
    .metric { font-size: 2rem; font-weight: 700; }
    .muted { color: #aebbd0; }
    table { width: 100%; border-collapse: collapse; margin-top: 1rem; }
    th, td { text-align: left; padding: .65rem; border-bottom: 1px solid #2d3b50; }
    .online { color: #70df9a; } .offline { color: #ff9a9a; }
    @media (max-width: 600px) { main { padding: 1rem; } input { min-width: 0; width: 100%; } }
  </style>
</head>
<body>
<main>
  <h1>OpenCompute</h1>
  <p class="muted">Coordinator status and worker overview. Routing remains advisory.</p>
  <section class="bar">
    <label>Admin credential
      <input id="admin" type="password" autocomplete="off" placeholder="oc_admin_…">
    </label>
    <button id="load">Load workers</button>
    <button id="clear" class="secondary">Clear</button>
  </section>
  <div id="message" role="status"></div>
  <section class="grid">
    <div class="card"><div class="muted">Total workers</div><div id="total" class="metric">—</div></div>
    <div class="card"><div class="muted">Online</div><div id="online" class="metric">—</div></div>
    <div class="card"><div class="muted">Offline</div><div id="offline" class="metric">—</div></div>
  </section>
  <section class="card" style="margin-top:1rem">
    <h2>Workers</h2>
    <div id="workers" class="muted">Enter the admin credential to load workers.</div>
  </section>
</main>
<script>
const $ = (id) => document.getElementById(id);
function show(message, error = false) { $('message').textContent = message; $('message').style.color = error ? '#ff9a9a' : '#9cc7ff'; }
function render(workers) {
  const online = workers.filter(w => w.status === 'online').length;
  $('total').textContent = workers.length; $('online').textContent = online; $('offline').textContent = workers.length - online;
  if (!workers.length) { $('workers').textContent = 'No workers registered.'; return; }
  const rows = workers.map(w => `<tr><td>${escapeHtml(w.worker_id)}</td><td>${escapeHtml(w.display_name)}</td><td class="${w.status}">${escapeHtml(w.status)}</td><td>${w.simulated ? 'simulated' : 'real'}</td><td>${escapeHtml(w.last_seen_at)}</td></tr>`).join('');
  $('workers').innerHTML = `<table><thead><tr><th>ID</th><th>Name</th><th>Status</th><th>Type</th><th>Last seen</th></tr></thead><tbody>${rows}</tbody></table>`;
}
function escapeHtml(value) { return String(value).replace(/[&<>'"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[c])); }
async function loadWorkers() {
  const credential = $('admin').value.trim();
  if (!credential) { show('Enter the admin credential.', true); return; }
  show('Loading…');
  try {
    const response = await fetch('/api/v1/workers', { headers: { Authorization: `Bearer ${credential}` }, cache: 'no-store' });
    if (!response.ok) throw new Error(`Coordinator returned HTTP ${response.status}`);
    render(await response.json()); show('Updated just now.');
  } catch (error) { show(error.message, true); }
}
$('load').addEventListener('click', loadWorkers);
$('clear').addEventListener('click', () => { $('admin').value = ''; $('workers').textContent = 'Credential cleared.'; $('total').textContent = $('online').textContent = $('offline').textContent = '—'; show(''); });
</script>
</body>
</html>"""
