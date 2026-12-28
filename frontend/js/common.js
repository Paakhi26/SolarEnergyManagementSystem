/* SolarSure Live - shared client.
 *
 * Gets live snapshots from the backend and works out whether the ESP32 is connected.
 *
 * Browsers allow only ~6 open streams per site, and this dashboard opens each section in
 * its own tab. So ONE tab (elected with the Web Locks API) holds the Server-Sent-Events
 * stream and shares each snapshot with the other tabs via BroadcastChannel. If those APIs
 * are missing (e.g. plain-HTTP LAN address) every tab simply polls /api/snapshot instead.
 */
const SS = (() => {
  const S = { config: null, snap: null, offset: 0, lastMsg: 0, serverOk: false, lastId: null, leader: false };
  const updaters = [], readers = [];
  const $ = (id) => document.getElementById(id);

  /* ---------- formatting ---------- */
  function power(kw) {                       // kW number -> {v, u} (W below 1 kW so small PV setups stay readable)
    if (kw === null || kw === undefined || isNaN(kw)) return { v: '--', u: 'kW' };
    const a = Math.abs(kw);
    if (a >= 1) return { v: kw.toFixed(2), u: 'kW' };
    const w = kw * 1000;
    return { v: Math.abs(w) >= 10 ? w.toFixed(0) : w.toFixed(1), u: 'W' };
  }
  const powerText = (kw) => { const p = power(kw); return p.v === '--' ? '--' : `${p.v} ${p.u}`; };
  function ago(s) {
    if (s === null || s === undefined) return '--';
    s = Math.max(0, Math.round(s));
    if (s < 60) return `${s}s ago`;
    if (s < 3600) return `${Math.floor(s / 60)}m ${s % 60}s ago`;
    if (s < 86400) return `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m ago`;
    return `${Math.floor(s / 86400)}d ago`;
  }
  function dur(s) {
    if (s === null || s === undefined) return '--';
    s = Math.round(s);
    const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
    return d ? `${d}d ${h}h` : h ? `${h}h ${m}m` : m ? `${m}m ${s % 60}s` : `${s}s`;
  }
  const clock = (ms) => new Date(ms).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  const clockSec = (ms) => new Date(ms).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
  function bars(rssi) {
    if (rssi === null || rssi === undefined) return '<span class="bars"><i></i><i></i><i></i><i></i></span>';
    const n = rssi >= -55 ? 4 : rssi >= -67 ? 3 : rssi >= -75 ? 2 : 1;
    const cls = n >= 3 ? '' : n === 2 ? 'mid' : 'low';
    return `<span class="bars ${cls}">${[1, 2, 3, 4].map((i) => `<i class="${i <= n ? 'on' : ''}"></i>`).join('')}</span>`;
  }
  const esc = (t) => String(t ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  /* ---------- connection state ---------- */
  // link: 'server_down' (browser can't reach the dashboard server) | 'waiting' (never heard from the ESP32)
  //       'online' | 'offline' (heard from it before, but not recently)
  function view() {
    const snap = S.snap;
    if (!snap) return { link: 'server_down', age: null, st: {}, latest: null, rooms: {}, snap: null };
    const st = snap.status;
    const now = Date.now() / 1000 + S.offset;
    const serverDown = !S.serverOk || Date.now() - S.lastMsg > 7000;
    let link, age = null;
    if (st.last_seen) age = Math.max(0, now - st.last_seen);
    if (serverDown) link = 'server_down';
    else if (!st.last_seen) link = 'waiting';
    else link = age <= st.stale_after_s ? 'online' : 'offline';
    return { link, age, st, latest: snap.latest, rooms: snap.rooms || {}, snap };
  }
  const LABELS = {
    online: 'ESP32 CONNECTED', offline: 'ESP32 DISCONNECTED',
    waiting: 'WAITING FOR ESP32', server_down: 'SERVER UNREACHABLE',
  };
  const label = (link) => LABELS[link];

  function emit() {
    const v = view();
    updaters.forEach((f) => { try { f(v); } catch (e) { console.error(e); } });
    document.querySelectorAll('[data-conn-chip]').forEach((el) => {
      el.className = `pill s-${v.link}`;
      el.innerHTML = `<span class="dot"></span>${LABELS[v.link]}`;
    });
  }

  function receive(snap) {
    S.snap = snap;
    S.offset = snap.server_time - Date.now() / 1000;
    S.lastMsg = Date.now();
    S.serverOk = true;
    const l = snap.latest;
    if (l && l.id !== S.lastId) {
      const first = S.lastId === null;
      S.lastId = l.id;
      if (!first) readers.forEach((f) => { try { f(l, view()); } catch (e) { console.error(e); } });
    }
    emit();
  }

  /* ---------- transport ---------- */
  const bc = 'BroadcastChannel' in window ? new BroadcastChannel('solarsure-live') : null;
  if (bc) bc.onmessage = (e) => {
    if (S.leader) return;
    if (e.data.t === 'state') receive(e.data.snap);
    else if (e.data.t === 'down') { S.serverOk = false; emit(); }
  };

  function startStream() {
    S.leader = true;
    const es = new EventSource('/api/stream');
    es.addEventListener('state', (e) => {
      const snap = JSON.parse(e.data);
      receive(snap);
      if (bc) bc.postMessage({ t: 'state', snap });
    });
    es.onerror = () => { S.serverOk = false; if (bc) bc.postMessage({ t: 'down' }); emit(); };
  }

  function startPolling() {
    const tick = async () => {
      try { receive(await (await fetch('/api/snapshot', { cache: 'no-store' })).json()); }
      catch (e) { S.serverOk = false; emit(); }
    };
    tick(); setInterval(tick, 2000);
  }

  function start() {
    fetch('/api/config').then((r) => r.json()).then((c) => { S.config = c; emit(); }).catch(() => {});
    fetch('/api/snapshot', { cache: 'no-store' }).then((r) => r.json()).then(receive).catch(() => {}); // instant first paint
    if (window.EventSource && navigator.locks && bc) {
      navigator.locks.request('solarsure-live-stream', () => { startStream(); return new Promise(() => {}); });
    } else {
      startPolling();
    }
    setInterval(emit, 1000);   // keeps "x seconds ago" and the stale/offline switch accurate
  }

  return {
    $, S, power, powerText, ago, dur, clock, clockSec, bars, esc, label, view, start,
    onUpdate: (f) => updaters.push(f),
    onReading: (f) => readers.push(f),
    get config() { return S.config; },
  };
})();

/* Shared navigation: each section opens in its own tab (as in the previous dashboard). */
document.addEventListener('click', (e) => {
  const b = e.target.closest('[data-go]');
  if (!b) return;
  const paths = { overview: '/', twin: '/house-twin', loads: '/panel/loads', analytics: '/panel/analytics', health: '/panel/health' };
  if (paths[b.dataset.go]) window.open(paths[b.dataset.go], '_blank', 'noopener');
});

/* Shared Chart.js defaults (dark theme) + live power chart helper. */
function makePowerChart(canvas) {
  const mk = (label, color, fill, dash) => ({
    label, data: [], borderColor: color, backgroundColor: color + '22', fill, tension: 0.25,
    pointRadius: 0, pointHoverRadius: 4, borderWidth: 2, borderDash: dash || [], spanGaps: false, parsing: false,
  });
  const chart = new Chart(canvas, {
    type: 'line',
    data: { datasets: [mk('Solar generation', '#55d6e8', true), mk('Building load', '#719cff', true), mk('Grid import', '#ffbd69', false, [5, 4]), mk('Grid export', '#55d6a0', false, [2, 3])] },
    options: {
      responsive: true, maintainAspectRatio: false, animation: false, interaction: { mode: 'index', intersect: false },
      plugins: {
        legend: { labels: { color: '#b8c9dc', boxWidth: 10, font: { size: 11 } } },
        tooltip: { callbacks: {
          title: (it) => new Date(it[0].parsed.x).toLocaleString([], { hour: '2-digit', minute: '2-digit', second: '2-digit', day: 'numeric', month: 'short' }),
          label: (c) => `${c.dataset.label}: ${SS.powerText(c.parsed.y)}`,
        } },
      },
      scales: {
        x: { type: 'linear', ticks: { color: '#91a6bf', maxTicksLimit: 8, callback: (v) => SS.clock(v) }, grid: { color: '#20364c' } },
        y: { beginAtZero: true, title: { display: true, text: 'Power (kW)', color: '#91a6bf' }, ticks: { color: '#91a6bf' }, grid: { color: '#20364c' } },
      },
    },
  });
  return chart;
}

/* Fills the chart from /api/history and keeps it live. Returns controller {setRange, push}. */
function livePowerChart(canvas, selectEl, hintEl) {
  const chart = makePowerChart(canvas);
  let range = selectEl ? selectEl.value : 'today';
  const WINDOW = { '15m': 900, '1h': 3600 };
  const MIN_GAP = { '1h': 5000, today: 20000 };   // ms between plotted live points
  const keys = ['solar_kw', 'load_kw', 'grid_import_kw', 'grid_export_kw'];

  function setUnits() {
    let max = 0;
    chart.data.datasets.forEach((d) => d.data.forEach((p) => { if (p.y !== null && p.y > max) max = p.y; }));
    const w = max > 0 && max < 1;
    chart.options.scales.y.title.text = w ? 'Power (W)' : 'Power (kW)';
    chart.options.scales.y.ticks.callback = (v) => (w ? +(v * 1000).toFixed(0) : +v.toFixed(2));
  }
  function withGaps(points, bucketMs) {
    return points.reduce((out, p, i) => {
      if (i && p.x - points[i - 1].x > bucketMs * 4) out.push({ x: points[i - 1].x + bucketMs * 2, y: null });
      out.push(p); return out;
    }, []);
  }
  async function load() {
    try {
      const h = await (await fetch(`/api/history?range=${range}`, { cache: 'no-store' })).json();
      chart.data.datasets.forEach((d, i) => {
        d.data = withGaps(h.points.map((p) => ({ x: p[0], y: p[i + 1] })), h.bucket_s * 1000);
      });
      const empty = !h.points.length, nowMs = h.now * 1000;
      chart.options.scales.x.min = range === 'today' ? new Date().setHours(0, 0, 0, 0) : empty ? h.since * 1000 : undefined;
      chart.options.scales.x.max = empty ? (range === 'today' ? new Date().setHours(23, 59, 59, 0) : nowMs) : undefined;
      setUnits(); chart.update('none');
      if (hintEl) hintEl.textContent = h.points.length ? `${h.points.length} points · averaged per ${h.bucket_s}s` : 'No readings recorded in this period yet.';
    } catch (e) { if (hintEl) hintEl.textContent = 'Could not load history.'; }
  }
  function push(l) {
    if (range === '24h' || range === '7d') return;      // long ranges refresh on a timer instead
    const x = l.ts * 1000, win = WINDOW[range];
    const lastX = chart.data.datasets[0].data.length ? chart.data.datasets[0].data[chart.data.datasets[0].data.length - 1].x : 0;
    if (x - lastX < (MIN_GAP[range] || 0)) return;          // thin out raw points on longer ranges
    chart.options.scales.x.min = range === 'today' ? new Date().setHours(0, 0, 0, 0) : undefined;
    chart.options.scales.x.max = undefined;
    if (hintEl) hintEl.textContent = 'Live · chart updates as readings arrive';
    chart.data.datasets.forEach((d, i) => {
      const y = l[keys[i]];
      const last = d.data[d.data.length - 1];
      if (last && x - last.x > 12000 && last.y !== null) d.data.push({ x: last.x + 6000, y: null });   // break line over a disconnect
      d.data.push({ x, y: y === undefined ? null : y });
      if (win) while (d.data.length && d.data[0].x < x - win * 1000) d.data.shift();
    });
    setUnits(); chart.update('none');
  }
  if (selectEl) selectEl.onchange = () => { range = selectEl.value; load(); };
  setInterval(() => { if (range === '24h' || range === '7d') load(); }, 60000);
  load();
  return { chart, push, reload: load };
}


/* Model-backed solar forecast charts (15-minute resolution). */
function initSolarMLCharts() {
  const predictionCanvas = document.getElementById('solarPredictionChart');
  const actualCanvas = document.getElementById('solarActualChart');
  if (!predictionCanvas || !actualCanvas || typeof Chart === 'undefined') return;

  const axisStyle = {
    x: { type: 'linear', ticks: { color: '#91a6bf', maxTicksLimit: 7,
      callback: (v) => new Date(v).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) },
      grid: { color: '#20364c' } },
    y: { beginAtZero: true, title: { display: true, text: 'Solar output (kW)', color: '#91a6bf' },
      ticks: { color: '#91a6bf' }, grid: { color: '#20364c' } }
  };
  const tooltip = { callbacks: {
    title: (items) => items.length ? new Date(items[0].parsed.x).toLocaleString() : '',
    label: (c) => `${c.dataset.label}: ${Number(c.parsed.y || 0).toFixed(3)} kW`
  }};
  const predictionChart = new Chart(predictionCanvas, {
    type: 'bar',
    data: { datasets: [{
      label: 'Predicted solar output', data: [], parsing: false,
      backgroundColor: '#55d6e888', borderColor: '#55d6e8', borderWidth: 1,
      barPercentage: 0.82, categoryPercentage: 0.9
    }] },
    options: { responsive: true, maintainAspectRatio: false, animation: false,
      plugins: { legend: { labels: { color: '#b8c9dc', boxWidth: 10 } }, tooltip },
      scales: axisStyle }
  });
  const actualChart = new Chart(actualCanvas, {
    type: 'line',
    data: { datasets: [
      { label: 'Predicted', data: [], parsing: false, borderColor: '#55d6e8',
        backgroundColor: '#55d6e822', borderWidth: 2, pointRadius: 0, tension: 0.25, spanGaps: false },
      { label: 'Actual', data: [], parsing: false, borderColor: '#ffbd69',
        backgroundColor: '#ffbd6922', borderWidth: 2, pointRadius: 2, tension: 0.25, spanGaps: false }
    ] },
    options: { responsive: true, maintainAspectRatio: false, animation: false,
      interaction: { mode: 'index', intersect: false },
      plugins: { legend: { labels: { color: '#b8c9dc', boxWidth: 10 } }, tooltip },
      scales: axisStyle }
  });

  async function refresh() {
    const predictionHint = document.getElementById('solarPredictionHint');
    const actualHint = document.getElementById('solarActualHint');
    try {
      const response = await fetch('/api/solar-forecast', { cache: 'no-store' });
      const data = await response.json();
      if (!response.ok || !data.available) throw new Error(data.error || 'Model forecast unavailable');
      predictionChart.data.datasets[0].data = data.prediction;
      predictionChart.options.scales.x.min = data.prediction.length ? data.prediction[0].x - 450000 : undefined;
      predictionChart.options.scales.x.max = data.prediction.length ? data.prediction[data.prediction.length - 1].x + 450000 : undefined;
      predictionChart.update('none');

      actualChart.data.datasets[0].data = data.predicted_series;
      actualChart.data.datasets[1].data = data.actual_series;
      actualChart.update('none');

      const cap = Number(data.rated_capacity_kw || 0).toFixed(2);
      const model = data.model || 'ML model';
      predictionHint.textContent = `${model} · next 2 hours · 15-minute steps · capacity scale ${cap} kW`;
      actualHint.textContent = `Predicted curve is shown ahead of live readings; actual values appear as ESP32 data is received. ${data.weather_inputs}.`;
    } catch (err) {
      predictionHint.textContent = `Forecast unavailable: ${err.message}`;
      actualHint.textContent = 'Check that the model file and Python dependencies are installed.';
    }
  }
  refresh();
  setInterval(refresh, 60000);
}
