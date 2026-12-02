// ---- where it happened: the map view ---------------------------------------
// The evidence panel's second view, for one specific day. It adds no data: the
// day's events at their GDELT locations, the chokepoint regions, the supply
// paths and the ship counts all come from what the answer already holds (plus
// /api/map for the places). It puts them in one picture, so a reader sees at a
// glance whether the day's news sits on a route that matters.
//
// Drawn by hand in SVG, equirectangular: the outline is Natural Earth 1:110m,
// precomputed in degrees (scripts/build_world_outline.py). No map library and no
// tile service — the deployed service cannot assume one is reachable.
// Shares globals with app.js: $, css, esc, cy, showDetail, hideTip.

const MAP = {
  view: 'graph',        // 'graph' | 'map'
  world: null,          // {land, borders} SVG paths in degrees
  day: null,            // {date, graph, paths, traffic} from /api/event
  data: null,           // /api/map for MAP.day
  dataFor: '',          // the request MAP.data answers
  cx: 50, cy: 22, k: 6, // centre lon/lat, pixels per degree
  w: 0, h: 0,
};
const SVGNS = 'http://www.w3.org/2000/svg';

function mapEl(tag, attrs = {}, parent) {
  const e = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (parent) parent.appendChild(e);
  return e;
}

const proj = (lng, lat) => [(lng - MAP.cx) * MAP.k + MAP.w / 2, (MAP.cy - lat) * MAP.k + MAP.h / 2];

// ---- the switch ---------------------------------------------------------------
function setGraphView(next) {
  MAP.view = next;
  document.querySelectorAll('#views button').forEach((b) =>
    b.classList.toggle('on', b.dataset.view === next));
  $('graphView').classList.toggle('hidden', next !== 'graph');
  $('mapView').classList.toggle('hidden', next !== 'map');
  hideTip();
  if (next === 'map') loadMap();
  else if (cy) layout();   // drawn while hidden, it was laid out at zero size
}

// One specific day only: a class of events spans many days and places, and a
// map of all of them says nothing a reader can use.
function mapSetMode(m) {
  $('views').classList.toggle('hidden', m !== 'event');
  if (m !== 'event' && MAP.view === 'map') setGraphView('graph');
}

// Called by askEvent with the answer, before the map is necessarily open.
function mapDay(day) {
  MAP.day = day;
  if (MAP.view === 'map') loadMap();
}

async function loadMap() {
  const host = $('map');
  if (!MAP.day) { mapMessage('Ask about one specific day to see where it happened.'); return; }
  const keys = [...new Set((MAP.day.graph || []).map((p) => p.event))];
  const want = `${MAP.day.date}|${keys.join(',')}`;
  try {
    if (!MAP.world) MAP.world = await fetch('static/vendor/world-110m.json').then((r) => r.json());
    if (MAP.dataFor !== want) {
      mapMessage('Loading the map…');
      const qs = new URLSearchParams({ date: MAP.day.date, events: keys.join(',') });
      const d = await fetch('api/map?' + qs).then((r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        return r.json();
      });
      // A newer question may have arrived while this one was loading.
      if (`${MAP.day.date}|${keys.join(',')}` !== want) return;
      MAP.data = d;
      MAP.dataFor = want;
      mapFit();
    }
    drawMap();
  } catch (e) {
    mapMessage(`Could not load the map: ${e.message || e}`);
  }
  host.focus({ preventScroll: true });
}

function mapMessage(text) {
  const host = $('map');
  host.querySelector('svg')?.remove();
  let m = host.querySelector('.mapmsg');
  if (!m) { m = document.createElement('p'); m.className = 'mapmsg'; host.appendChild(m); }
  m.textContent = text;
}

// ---- what to draw ---------------------------------------------------------------
// Chokepoints the day reached, with their goods and the countries at each end.
function mapPaths() {
  const out = [];
  const cps = new Map((MAP.data?.chokepoints || []).map((c) => [c.key, c]));
  const pts = MAP.data?.countries || {};
  for (const p of MAP.day?.paths || []) {
    const cp = cps.get(p.chokepointKey);
    if (!cp || !cp.box) continue;
    const mid = [(cp.box.lng[0] + cp.box.lng[1]) / 2, (cp.box.lat[0] + cp.box.lat[1]) / 2];
    const ends = new Map();   // country -> {kind, lines[]}
    for (const g of p.goods || []) {
      for (const [list, kind] of [[g.importers, 'imp'], [g.producers, 'prod']]) {
        for (const c of list || []) {
          if (!pts[c.country]) continue;
          const e = ends.get(c.country) || { kind, lines: [] };
          if (kind === 'imp') e.kind = 'imp';
          const share = c.share != null ? `${Math.round(c.share * 100)}% `
            : c.lo != null ? `${Math.round(c.lo * 100)}–${Math.round(c.hi * 100)}% ` : '';
          e.lines.push(`${g.good}: ${share}${c.measure || ''}`.trim());
          ends.set(c.country, e);
        }
      }
    }
    out.push({ key: p.chokepointKey, name: p.chokepoint, events: p.events, mid, ends });
  }
  return out;
}

function mapFit() {
  const host = $('map');
  MAP.w = host.clientWidth; MAP.h = host.clientHeight;
  const xs = [], ys = [];
  const take = (lng, lat) => { xs.push(lng); ys.push(lat); };
  for (const p of mapPaths()) {
    const cp = MAP.data.chokepoints.find((c) => c.key === p.key);
    take(cp.box.lng[0], cp.box.lat[0]); take(cp.box.lng[1], cp.box.lat[1]);
    // Countries a long way round (the US, from the Gulf) would shrink the region
    // to a dot: leave them out of the fit, and their lines run off the edge.
    for (const name of p.ends.keys()) {
      const c = MAP.data.countries[name];
      if (Math.abs(c.lng - p.mid[0]) <= 90) take(c.lng, c.lat);
    }
  }
  for (const e of MAP.data.events || []) take(e.lng, e.lat);
  if (xs.length < 2) for (const l of (MAP.data.locations || []).slice(0, 12)) take(l.lng, l.lat);
  if (!xs.length) { take(-170, -55); take(170, 75); }
  let [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  const padX = Math.max(4, (x1 - x0) * 0.12), padY = Math.max(4, (y1 - y0) * 0.15);
  x0 -= padX; x1 += padX; y0 -= padY; y1 += padY;
  MAP.cx = (x0 + x1) / 2; MAP.cy = (y0 + y1) / 2;
  MAP.k = Math.min(MAP.w / (x1 - x0), MAP.h / (y1 - y0), 60);
}

// ---- drawing --------------------------------------------------------------------
function drawMap() {
  const host = $('map');
  if (!MAP.data || !MAP.world) return;
  host.querySelector('.mapmsg')?.remove();
  MAP.w = host.clientWidth; MAP.h = host.clientHeight;
  host.querySelector('svg')?.remove();
  const svg = mapEl('svg', { width: MAP.w, height: MAP.h, class: 'mapsvg', role: 'img',
                             'aria-label': `Map of ${MAP.day.date}: events, chokepoints and supply paths` });
  host.prepend(svg);
  PLACED = [];

  const [ox, oy] = proj(0, 0);
  const base = mapEl('g', { transform: `translate(${ox} ${oy}) scale(${MAP.k})` }, svg);
  mapEl('path', { d: MAP.world.land, class: 'land' }, base);
  mapEl('path', { d: MAP.world.borders, class: 'borders' }, base);

  const paths = mapPaths();
  const traffic = new Map((MAP.day.traffic || []).map((t) => [t.chokepoint, t]));
  const touched = new Set(paths.map((p) => p.key));

  // Chokepoint regions: the boxes the exposure graph uses to decide an event is "there".
  const gBox = mapEl('g', {}, svg);
  for (const c of MAP.data.chokepoints || []) {
    if (!c.box) continue;
    const [x0, y0] = proj(c.box.lng[0], c.box.lat[1]);
    const [x1, y1] = proj(c.box.lng[1], c.box.lat[0]);
    const r = mapEl('rect', { x: x0, y: y0, width: Math.max(3, x1 - x0), height: Math.max(3, y1 - y0),
                              class: 'cp' + (touched.has(c.key) ? ' on' : '') }, gBox);
    const t = traffic.get(c.key);
    const p = paths.find((q) => q.key === c.key);
    mapHover(r, `<b>${esc(c.name)}</b>`
      + (p ? `${p.events} of the day's events located here` : '<span class="dim">no events located here that day</span>')
      + (t ? `<br>${t.nTanker} tanker${t.nTanker === 1 ? '' : 's'}, ${t.nTotal} ships in all that day <span class="dim">(IMF PortWatch)</span>` : ''));
  }

  // A country inside a chokepoint box (Saudi Arabia, Qatar: the producers) keeps
  // its dot and its tooltip but not a label, which would sit on the box's own.
  const inBox = (lng, lat) => (MAP.data.chokepoints || []).some((c) => touched.has(c.key) && c.box
    && lng >= c.box.lng[0] && lng <= c.box.lng[1] && lat >= c.box.lat[0] && lat <= c.box.lat[1]);

  // Supply paths: chokepoint -> the countries that depend on what passes through it.
  const gFlow = mapEl('g', {}, svg);
  for (const p of paths) {
    const [ax, ay] = proj(...p.mid);
    for (const [name, e] of p.ends) {
      const pt = MAP.data.countries[name];
      const [bx, by] = proj(pt.lng, pt.lat);
      const [mx, my] = [(ax + bx) / 2, (ay + by) / 2];
      const len = Math.hypot(bx - ax, by - ay) || 1;
      const bend = Math.min(80, len * 0.18);
      const cx = mx - ((by - ay) / len) * bend, cyy = my + ((bx - ax) / len) * bend;
      const line = mapEl('path', { d: `M${ax} ${ay}Q${cx} ${cyy} ${bx} ${by}`, class: `flow ${e.kind}` }, gFlow);
      const tip = `<b>${esc(p.name)} → ${esc(name)}</b>${e.lines.map((l) => esc(l)).join('<br>')}`
        + `<br><span class="dim">published figures: why this market is worth watching, not evidence it moved</span>`;
      mapHover(line, tip);
      const dot = mapEl('circle', { cx: bx, cy: by, r: 3.5, class: `end ${e.kind}` }, gFlow);
      mapHover(dot, tip);
      // Producers (Saudi Arabia, Qatar) sit on the day's biggest dots: tooltip only.
      if (e.kind === 'prod' || inBox(pt.lng, pt.lat)) continue;
      const lab = mapEl('text', { x: bx + 6, y: by + 4, class: 'clab' }, gFlow);
      lab.textContent = name;
      unclash(lab);
    }
  }

  // The day's events by place. Area tracks coverage; red when most were conflict.
  const gLoc = mapEl('g', {}, svg);
  const locs = MAP.data.locations || [];
  const maxM = Math.max(1, ...locs.map((l) => l.mentions || 0));
  for (const l of [...locs].reverse()) {         // biggest drawn last, on top
    const [x, y] = proj(l.lng, l.lat);
    if (x < -20 || y < -20 || x > MAP.w + 20 || y > MAP.h + 20) continue;
    const r = 2.5 + 13 * Math.sqrt((l.mentions || 0) / maxM);
    const c = mapEl('circle', { cx: x, cy: y, r,
                                class: 'loc' + (l.conflict * 2 > l.events ? ' conflict' : '') }, gLoc);
    mapHover(c, `<b>${esc(l.name)}</b>${l.events.toLocaleString()} events · `
      + `${(l.mentions || 0).toLocaleString()} mentions`
      + `<br>${Math.round((100 * l.conflict) / l.events)}% conflictual`
      + (l.key === l.country ? '<br><span class="dim">named only the country: placed at its centre</span>' : ''));
  }

  // The evidence graph's events: the same ones, ringed, and clickable through.
  const gEv = mapEl('g', {}, svg);
  for (const e of MAP.data.events || []) {
    const [x, y] = proj(e.lng, e.lat);
    const ring = mapEl('circle', { cx: x, cy: y, r: 9, class: 'evring' + (e.conflict ? ' conflict' : '') }, gEv);
    mapHover(ring, `<b>${esc(e.name)}</b>${Number(e.mentions || 0).toLocaleString()} mentions`
      + '<br><span class="dim">in the evidence graph — click for its detail</span>');
    ring.addEventListener('click', () => {
      const node = cy && cy.getElementById('e:' + e.event);
      if (node && node.length) { hideTip(); showDetail(node); }
    });
  }

  // Region names last, so nothing draws over them. Below each box, not above:
  // above Bab el-Mandeb is Saudi Arabia, where the day's biggest dots are.
  for (const c of MAP.data.chokepoints || []) {
    if (!c.box || !touched.has(c.key)) continue;
    const [x, y] = proj(c.box.lng[0], c.box.lat[0]);
    const t = traffic.get(c.key);
    const lab = mapEl('text', { x, y: y + 14, class: 'cplab' }, svg);
    lab.textContent = (c.name.split(' & ')[0].split(' (')[0])
      + (t ? ` · ${t.nTanker} tanker${t.nTanker === 1 ? '' : 's'}` : '');
  }

  const n = locs.length;
  $('mapNote').textContent = `${MAP.day.date}: the ${n === MAP.data.limit ? `${n} best-covered` : n} `
    + 'places in that day\'s events, by GDELT\'s location for each. Boxes are the chokepoint '
    + 'regions; lines run to the countries that depend on what passes through them.';
}

// Nudge a label until it clears the ones already placed (South Korea and
// Japan sit a few degrees apart and their names ran together).
let PLACED = [];
function unclash(t) {
  const y0 = +t.getAttribute('y');
  const clear = () => {
    const b = t.getBBox();
    return !PLACED.some((q) => b.x < q.x + q.width && q.x < b.x + b.width
                               && b.y < q.y + q.height && q.y < b.y + b.height);
  };
  // Up first, then down, closest first: the label stays beside its own dot.
  for (const dy of [0, -13, 13, -26, 26]) {
    t.setAttribute('y', y0 + dy);
    if (clear()) break;
  }
  PLACED.push(t.getBBox());
}

// ---- hover --------------------------------------------------------------------
function mapHover(el, html) {
  el.addEventListener('mouseenter', (ev) => mapTip(html, ev));
  el.addEventListener('mousemove', (ev) => mapTip(html, ev));
  el.addEventListener('mouseleave', hideTip);
}

function mapTip(html, ev) {
  const t = $('tip');
  t.innerHTML = html;
  t.classList.remove('hidden');
  const panel = t.offsetParent.getBoundingClientRect();
  const x = ev.clientX - panel.left, y = ev.clientY - panel.top;
  t.style.left = `${Math.min(x + 14, panel.width - t.offsetWidth - 8)}px`;
  t.style.top = `${Math.max(6, y + 12)}px`;
}

// ---- zoom and pan -----------------------------------------------------------------
function mapZoom(f, px = MAP.w / 2, py = MAP.h / 2) {
  const lng = MAP.cx + (px - MAP.w / 2) / MAP.k, lat = MAP.cy - (py - MAP.h / 2) / MAP.k;
  MAP.k = Math.min(Math.max(MAP.k * f, 1.2), 120);
  MAP.cx = lng - (px - MAP.w / 2) / MAP.k;
  MAP.cy = lat + (py - MAP.h / 2) / MAP.k;
  drawMap();
}

function initMap() {
  const host = $('map');
  if (!host) return;
  document.querySelectorAll('#views button').forEach((b) =>
    b.addEventListener('click', () => setGraphView(b.dataset.view)));
  host.addEventListener('wheel', (e) => {
    if (!MAP.data) return;
    e.preventDefault();
    const r = host.getBoundingClientRect();
    mapZoom(Math.exp(-e.deltaY * 0.0015), e.clientX - r.left, e.clientY - r.top);
  }, { passive: false });
  let drag = null;
  host.addEventListener('pointerdown', (e) => {
    if (!MAP.data || e.button !== 0 || e.target.closest('.mapctl')) return;
    drag = { x: e.clientX, y: e.clientY, cx: MAP.cx, cy: MAP.cy, moved: false };
  });
  window.addEventListener('pointermove', (e) => {
    if (!drag) return;
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    if (!drag.moved && Math.hypot(dx, dy) < 4) return;   // a click, not a drag
    if (!drag.moved) { drag.moved = true; host.classList.add('panning'); hideTip(); }
    MAP.cx = drag.cx - dx / MAP.k; MAP.cy = drag.cy + dy / MAP.k;
    drawMap();
  });
  window.addEventListener('pointerup', () => { drag = null; host.classList.remove('panning'); });
  host.addEventListener('dblclick', (e) => {
    if (e.target.closest('.mapctl')) return;
    mapFit(); drawMap();
  });
  host.addEventListener('keydown', (e) => {
    if (!MAP.data) return;
    const step = 60 / MAP.k;
    const keys = { ArrowLeft: () => { MAP.cx -= step; }, ArrowRight: () => { MAP.cx += step; },
                   ArrowUp: () => { MAP.cy += step; }, ArrowDown: () => { MAP.cy -= step; },
                   '+': () => mapZoom(1.4), '=': () => mapZoom(1.4), '-': () => mapZoom(1 / 1.4),
                   '0': () => mapFit() };
    if (!keys[e.key]) return;
    e.preventDefault();
    keys[e.key](); drawMap();
  });
  $('mapIn').addEventListener('click', () => mapZoom(1.4));
  $('mapOut').addEventListener('click', () => mapZoom(1 / 1.4));
  $('mapFit').addEventListener('click', () => { mapFit(); drawMap(); });
  // The splitter and the window both change the map's size: keep the centre and
  // the scale, redraw at the new size.
  new ResizeObserver(() => { if (MAP.view === 'map' && MAP.data) drawMap(); }).observe(host);
}
