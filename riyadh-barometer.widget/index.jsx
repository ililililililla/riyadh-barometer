// Riyadh Barometer: Furlan Marri watch for the desktop (Übersicht widget)
// Blued hands show the real time; the red hand reads data.json (WAIT / PREPARE / OPEN).
// Click the watch to open / close the signals tab. When data.json changes (after a news check),
// the needle sweeps to its new position, a dot appears on the watch, macOS shows a notification,
// and the changed signals are marked NEW in the tab until you open it.
// Click and hold, then drag, to move the watch anywhere on the screen; it remembers the spot.

import { run } from "uebersicht";

// ---- settings you may change ------------------------------------------
const SIZE = 300;                 // width of the watch in pixels
// centred on screen; for a corner use e.g. "right: 60px; bottom: 60px;"
// starting position; once you drag the watch, the dragged position wins (drag it back to move it again)
const POSITION = "left: 50%; top: 50%; transform: translate(-50%, -50%);";
const NOTIFY = true;              // macOS notification when the signals change
// ------------------------------------------------------------------------

const DIR = "riyadh-barometer.widget";
const A = `${DIR}/assets/`;
// geometry of the photo layers (pixels in the asset images)
const M = {"cx": 334.2, "cy": 325.6, "w": 708, "h": 668, "hour_ang": 304.24774169921875,
           "min_ang": 57.75665283203125, "zone_start": -135.0, "zone_end": 135.0};
const HEIGHT = Math.round(SIZE * M.h / M.w);

// fetch.sh downloads the shared data.json (if remote.env is configured) and prints it
export const command = `sh "${DIR}/fetch.sh"`;
export const refreshFrequency = 10000;   // 10 s: keeps the minute hand moving, picks up new data

export const className = `
  ${POSITION}
  width: ${SIZE}px;
  height: ${HEIGHT}px;
  font-family: -apple-system, "Helvetica Neue", sans-serif;
  -webkit-font-smoothing: antialiased;
`;

// ---------------------------------------------------------------- scoring
const PTS = { met: 1, partial: 0.5, not_met: 0, unknown: 0 };
function score(D) {
  if (!D) return 0;
  const raw = D.signals.reduce((s, x) => s + (PTS[x.status] || 0), 0) / D.signals.length * 100;
  return D.redflags.some(f => f.status === "active") ? Math.min(raw, 10) : raw;
}
const zone = s => (s < 40 ? "WAIT" : s < 75 ? "PREPARE" : "OPEN");

// ------------------------------------------- change tracking (survives restarts)
const KEY = "riyadhBarometer.v1";
const load = () => { try { return JSON.parse(localStorage.getItem(KEY)) || null; } catch (e) { return null; } };
const save = v => { try { localStorage.setItem(KEY, JSON.stringify(v)); } catch (e) {} };
const snapshot = D => {
  const s = {};
  D.signals.forEach(x => { s["s:" + x.id] = x.status; });
  D.redflags.forEach(x => { s["f:" + x.name] = x.status; });
  return s;
};
const esc = t => String(t).replace(/[\\"']/g, "").replace(/[\r\n]+/g, " ");
function notify(title, msg) {
  if (!NOTIFY) return;
  run(`osascript -e 'display notification "${esc(msg)}" with title "${esc(title)}" sound name "Glass"'`).catch(() => {});
}

const POS_KEY = "riyadhBarometer.pos";
const loadPos = () => { try { return JSON.parse(localStorage.getItem(POS_KEY)) || { x: 0, y: 0 }; } catch (e) { return { x: 0, y: 0 }; } };
// keep the whole watch on screen (offsets are measured from the starting position)
function clampPos(x, y, box) {
  const W = window.innerWidth, H = window.innerHeight;
  return { x: Math.min(Math.max(x, -box.left), W - box.right),
           y: Math.min(Math.max(y, -box.top), H - box.bottom) };
}

export const initialState = (() => {
  const st = load();
  return { data: null, open: false, unseen: (st && st.unseen) || {}, moved: (st && st.moved) || 0,
           pos: loadPos(), dragging: false };
})();

// press: if the mouse moves more than a few pixels it is a drag, otherwise a click
function pressWatch(e, state, dispatch) {
  if (e.button !== 0) return;
  e.preventDefault();
  const sx = e.clientX, sy = e.clientY, start = state.pos || { x: 0, y: 0 };
  const r = e.currentTarget.getBoundingClientRect();
  // screen box of the watch at its *base* position (current box minus current offset)
  const box = { left: r.left - start.x, top: r.top - start.y, right: r.right - start.x, bottom: r.bottom - start.y };
  let dragging = false, last = start;
  const move = ev => {
    const dx = ev.clientX - sx, dy = ev.clientY - sy;
    if (!dragging && Math.hypot(dx, dy) < 5) return;
    if (!dragging) { dragging = true; dispatch({ type: "DRAG_START" }); }
    last = clampPos(start.x + dx, start.y + dy, box);
    dispatch({ type: "MOVE", pos: last });
  };
  const up = () => {
    window.removeEventListener("mousemove", move);
    window.removeEventListener("mouseup", up);
    if (dragging) { try { localStorage.setItem(POS_KEY, JSON.stringify(last)); } catch (err) {} dispatch({ type: "DROP" }); }
    else dispatch({ type: "TOGGLE" });
  };
  window.addEventListener("mousemove", move);
  window.addEventListener("mouseup", up);
}

export const updateState = (event, prev) => {
  if (event.type === "TOGGLE") {
    const open = !prev.open;
    if (open) { const st = load() || {}; st.unseen = {}; st.moved = 0; save(st); return { ...prev, open, unseen: {}, moved: 0 }; }
    return { ...prev, open };
  }
  if (event.type === "CLOSE") return { ...prev, open: false };
  if (event.type === "DRAG_START") return { ...prev, dragging: true };
  if (event.type === "MOVE") return { ...prev, pos: event.pos };
  if (event.type === "DROP") return { ...prev, dragging: false };
  if (event.type !== "UB/COMMAND_RAN") return prev;

  let D = null;
  try { D = JSON.parse(event.output); } catch (e) { return { ...prev, error: true }; }
  const now = snapshot(D), sc = score(D);
  const st = load();
  if (!st || !st.seen) { save({ seen: now, score: sc, unseen: {}, moved: 0 }); return { ...prev, data: D, error: false }; }

  const changed = Object.keys(now).filter(k => st.seen[k] !== now[k]);
  if (!changed.length) return { ...prev, data: D, error: false };

  const unseen = { ...(st.unseen || {}) };
  changed.forEach(k => { unseen[k] = { from: (unseen[k] && unseen[k].from) || st.seen[k] || "new", to: now[k] }; });
  const delta = sc - (st.score || 0);
  const moved = delta > 0.01 ? 1 : delta < -0.01 ? -1 : (st.moved || 0);
  save({ seen: now, score: sc, unseen, moved });

  const met = D.signals.filter(x => x.status === "met").length;
  const head = delta > 0.01 ? `Needle moved toward OPEN (${Math.round(st.score)}% → ${Math.round(sc)}%)`
             : delta < -0.01 ? `Needle moved back toward WAIT (${Math.round(st.score)}% → ${Math.round(sc)}%)`
             : `${changed.length} signal${changed.length > 1 ? "s" : ""} changed`;
  notify("Riyadh barometer: " + zone(sc), `${head}. ${met}/6 signals met. Click the watch for details.`);
  return { ...prev, data: D, unseen, moved, error: false };
};

// ---------------------------------------------------------------- styles
// Furlan Marri look (from furlanmarri.com editorial pages): white, near-black #010101, hairlines,
// wide uppercase headings, plain sans body with bold emphasis. FM's own fonts (Henderson Sans, Aeonik) are
// licensed to their website, so open-licence lookalikes ship with the widget: Lexend Exa, Hanken Grotesk (SIL OFL).
const BG = "#ffffff", FG = "#010101", SOFT = "rgba(1,1,1,.74)", FAINT = "rgba(1,1,1,.52)",
      LINE = "rgba(1,1,1,.12)";
const CAPS = `"FM Caps", "Lexend Exa", "Helvetica Neue", sans-serif`;
const SANS = `"FM Sans", "Hanken Grotesk", "Helvetica Neue", sans-serif`;
const STATUS = {
  met:     { c: "#2b7a4b", label: "Met" },
  partial: { c: "#9a6a00", label: "Partial" },
  not_met: { c: "#c42e3a", label: "Not met" },
  unknown: { c: "rgba(1,1,1,.5)", label: "Unknown" },
  active:  { c: "#c42e3a", label: "Active" },
  clear:   { c: "#2b7a4b", label: "Clear" },
};
const ZONE_C = { WAIT: "#de3543", PREPARE: "#d9a23a", OPEN: "#3a9461" };
const ZONE_NAME = { WAIT: "Wait", PREPARE: "Prepare", OPEN: "Open" };

const PAD = 120;   // transparent margin around the watch that holds the shadow
const layer = { position: "absolute", left: 0, top: 0, width: "100%", height: "100%" };
const origin = `${M.cx / M.w * 100}% ${M.cy / M.h * 100}%`;
const castShadow = (blur, dy, op) => ({ ...layer, filter: `brightness(0) blur(${blur}px)`,
  opacity: op, transform: `translateY(${dy}px)`, pointerEvents: "none" });
const handShadow = { ...layer, filter: "drop-shadow(1px 2px 1.2px rgba(20,24,34,.38))", pointerEvents: "none" };

const face = (fam, file, w) => `@font-face{font-family:"${fam}";font-weight:${w};font-display:block;
  src:url("${A}fonts/${file}-latin.woff2") format("woff2");unicode-range:U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD}
@font-face{font-family:"${fam}";font-weight:${w};font-display:block;src:url("${A}fonts/${file}-latin-ext.woff2") format("woff2");
  unicode-range:U+0100-02AF,U+0304,U+0308,U+0329,U+1E00-1E9F,U+1EF2-1EFF,U+2020,U+20A0-20AB,U+20AD-20C0,U+2113,U+2C60-2C7F,U+A720-A7FF}`;

const css = `
${face("FM Caps", "lexend-exa", "100 900")}
${face("FM Sans", "hanken-grotesk", "100 900")}
@keyframes rbPulse { 0%{box-shadow:0 0 0 0 rgba(var(--rb),.65)} 70%{box-shadow:0 0 0 12px rgba(var(--rb),0)} 100%{box-shadow:0 0 0 0 rgba(var(--rb),0)} }
@keyframes rbIn { from{opacity:0; transform:translate(0, calc(-50% + var(--dy) + 8px))} to{opacity:1; transform:translate(0, calc(-50% + var(--dy)))} }
.rb-scroll{scrollbar-width:thin; scrollbar-color:rgba(1,1,1,.2) transparent}
.rb-scroll::-webkit-scrollbar{width:6px}
.rb-scroll::-webkit-scrollbar-track{background:transparent}
.rb-scroll::-webkit-scrollbar-thumb{background:rgba(1,1,1,.18); border-radius:6px; border:2px solid ${BG}}
.rb-panel ::selection{background:rgba(1,1,1,.12); color:${FG}}
.rb-cap{font-family:${CAPS}; font-weight:500; text-transform:uppercase; letter-spacing:.06em; font-feature-settings:"tnum"}
.rb-link{display:inline-flex; align-items:center; gap:5px; margin-top:8px; padding:0; border:0; background:none;
  color:${FG}; cursor:pointer; font-size:10px; text-decoration:underline; text-underline-offset:4px;
  text-decoration-color:rgba(1,1,1,.3); transition:text-decoration-color .2s cubic-bezier(.16,1,.3,1)}
.rb-link:hover{text-decoration-color:${FG}}
.rb-link svg{transition:transform .2s cubic-bezier(.16,1,.3,1)}
.rb-link:hover svg{transform:translateX(2px)}
.rb-link:focus-visible,.rb-close:focus-visible{outline:1px solid ${FG}; outline-offset:3px}
.rb-close{display:grid; place-items:center; width:28px; height:28px; margin:-4px -6px 0 0; padding:0; border:1px solid transparent;
  border-radius:4px; background:none; color:rgba(1,1,1,.6); cursor:pointer;
  transition:color .2s cubic-bezier(.16,1,.3,1), border-color .2s cubic-bezier(.16,1,.3,1)}
.rb-close:hover{color:${FG}; border-color:rgba(1,1,1,.3)}
`;

const Arrow = () => (
  <svg width="5" height="7" viewBox="0 0 5 7" aria-hidden="true"><path d="M0 0l5 3.5L0 7z" fill="currentColor" /></svg>
);
const Cross = () => (
  <svg width="11" height="11" viewBox="0 0 11 11" aria-hidden="true">
    <path d="M1 1l9 9M10 1l-9 9" stroke="currentColor" strokeWidth="1.2" strokeLinecap="square" fill="none" />
  </svg>
);

function Row({ status, title, evidence, source, change }) {
  const s = STATUS[status] || STATUS.unknown;
  return (
    <div style={{ padding: "18px 0 19px", borderTop: `1px solid ${LINE}` }}>
      <div style={{ display: "flex", gap: 16, alignItems: "baseline", justifyContent: "space-between" }}>
        <div style={{ fontFamily: SANS, fontSize: 15, fontWeight: 600, lineHeight: 1.35, color: FG, textWrap: "pretty" }}>{title}</div>
        <div className="rb-cap" style={{ display: "flex", alignItems: "center", gap: 7, fontSize: 9.5, color: s.c,
                                         whiteSpace: "nowrap", flex: "none", transform: "translateY(-2px)" }}>
          <span style={{ width: 5, height: 5, background: s.c, flex: "none" }} />{s.label}
        </div>
      </div>
      {change && (
        <div className="rb-cap" style={{ display: "inline-block", marginTop: 9, padding: "3px 7px 2px", borderRadius: 2,
                                         fontSize: 9, color: BG, background: FG }}>
          New · was {(STATUS[change.from] || { label: change.from }).label}
        </div>
      )}
      <div style={{ fontFamily: SANS, fontSize: 13.5, color: SOFT, lineHeight: 1.55, marginTop: 6 }}>{evidence}</div>
      {source && (
        <button className="rb-link rb-cap" onClick={e => { e.stopPropagation(); run(`open '${esc(source)}'`); }}>
          Source <Arrow />
        </button>
      )}
    </div>
  );
}

function Section({ title, children }) {
  return (
    <div style={{ marginTop: 30 }}>
      <div className="rb-cap" style={{ fontSize: 11, color: FG, letterSpacing: ".06em", paddingBottom: 12 }}>{title}</div>
      {children}
    </div>
  );
}

function panelPlacement(pos) {
  // where is the watch on screen? (base position = centred by POSITION; good enough for side choice)
  const W = window.innerWidth, H = window.innerHeight, PW = 420, GAP = 34;
  const cx = W / 2 + pos.x, cy = H / 2 + pos.y;
  const right = cx + SIZE / 2 + GAP + PW < W - 8 || cx < W / 2;
  // vertical: centre on the watch but keep a 80vh panel inside the screen
  const half = 0.4 * H, target = Math.min(Math.max(cy, half + 12), H - half - 12);
  return { side: right ? { left: `calc(100% + ${GAP}px)` } : { right: `calc(100% + ${GAP}px)` }, dy: target - cy };
}

const fmtDate = d => { const x = new Date(d + "T12:00:00"); return isNaN(x) ? d :
  x.toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" }); };

function Panel({ D, sc, unseen, dispatch, pos }) {
  const pl = panelPlacement(pos);
  const z = zone(sc);
  const met = D.signals.filter(x => x.status === "met").length;
  const active = D.redflags.filter(f => f.status === "active").length;
  return (
    <div className="rb-panel" onClick={e => e.stopPropagation()} onMouseDown={e => e.stopPropagation()}
      style={{ "--dy": `${pl.dy}px`, position: "absolute", ...pl.side, top: "50%",
               transform: `translate(0, calc(-50% + ${pl.dy}px))`, width: 420, display: "flex", flexDirection: "column",
               boxSizing: "border-box", overflow: "hidden", borderRadius: 6, background: BG, color: FG,
               border: "1px solid rgba(1,1,1,.06)", fontFamily: SANS, userSelect: "text", WebkitUserSelect: "text",
               boxShadow: "0 30px 60px -14px rgba(10,14,22,.38), 0 4px 14px rgba(10,14,22,.12)",
               animation: "rbIn .32s cubic-bezier(.16,1,.3,1)" }}>
     <div className="rb-scroll" style={{ maxHeight: "80vh", overflowY: "auto", boxSizing: "border-box", padding: "28px 32px 24px",
               WebkitMaskImage: "linear-gradient(to bottom, transparent 0, #000 14px, #000 calc(100% - 22px), transparent 100%)" }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
        <div className="rb-cap" style={{ fontSize: 11, letterSpacing: ".06em" }}>Riyadh barometer</div>
        <button className="rb-close" aria-label="Close" onClick={() => dispatch({ type: "CLOSE" })}><Cross /></button>
      </div>

      <div style={{ display: "flex", alignItems: "flex-end", justifyContent: "space-between", gap: 16, marginTop: 22 }}>
        <div className="rb-cap" style={{ fontSize: 38, lineHeight: 1, letterSpacing: ".03em" }}>
          {ZONE_NAME[z]}
        </div>
        <div style={{ textAlign: "right", paddingBottom: 3 }}>
          <div className="rb-cap" style={{ fontSize: 22, lineHeight: 1 }}>
            {Math.round(sc)}<span style={{ color: FAINT, fontSize: 13 }}> / 100</span>
          </div>
          <div className="rb-cap" style={{ fontSize: 9.5, color: SOFT, marginTop: 8 }}>{met} of {D.signals.length} signals met</div>
        </div>
      </div>
      <div style={{ position: "relative", height: 1, background: LINE, marginTop: 18 }}>
        <div style={{ position: "absolute", left: 0, top: -1, height: 3, width: `${Math.max(2, sc)}%`, background: ZONE_C[z] }} />
        <div style={{ position: "absolute", left: "40%", top: -3, width: 1, height: 7, background: "rgba(1,1,1,.35)" }} />
        <div style={{ position: "absolute", left: "75%", top: -3, width: 1, height: 7, background: "rgba(1,1,1,.35)" }} />
      </div>
      <div className="rb-cap" style={{ position: "relative", height: 12, marginTop: 9, fontSize: 9, color: FAINT }}>
        <span style={{ position: "absolute", left: 0 }}>Wait</span>
        <span style={{ position: "absolute", left: "40%", transform: "translateX(-50%)" }}>Prepare</span>
        <span style={{ position: "absolute", left: "75%", transform: "translateX(-50%)" }}>Open</span>
      </div>

      {active > 0 && (
        <div style={{ marginTop: 22, padding: "12px 14px", border: "1px solid rgba(196,46,58,.35)", borderRadius: 4,
                      background: "rgba(222,53,67,.06)", fontSize: 13.5, lineHeight: 1.5, color: "#8f1f29" }}>
          {active} red flag{active > 1 ? "s are" : " is"} active, so the needle stays in Wait until {active > 1 ? "they clear" : "it clears"}.
        </div>
      )}

      <Section title="Signals to open">
        {D.signals.map(x => <Row key={x.id} status={x.status} title={x.name} evidence={x.evidence}
                                 source={x.source} change={unseen["s:" + x.id]} />)}
      </Section>
      <Section title="Red flags">
        {D.redflags.map(f => <Row key={f.name} status={f.status} title={f.name} evidence={f.evidence}
                                  source={f.source} change={unseen["f:" + f.name]} />)}
      </Section>

      <div style={{ borderTop: `1px solid ${LINE}`, paddingTop: 14, fontSize: 12, lineHeight: 1.5, color: FAINT }}>
        Last news check {fmtDate(D.checked)}.
      </div>
     </div>
    </div>
  );
}

// ---------------------------------------------------------------- render
export const render = (state, dispatch) => {
  const D = state.data;
  const sc = score(D);
  const now = new Date();
  const m = now.getMinutes() + now.getSeconds() / 60;
  const h = (now.getHours() % 12) + m / 60;
  const needle = M.zone_start + (M.zone_end - M.zone_start) * sc / 100;
  const rot = deg => ({ ...layer, transformOrigin: origin, transform: `rotate(${deg}deg)` });
  const hasNews = Object.keys(state.unseen || {}).length > 0;
  const dotRGB = state.moved < 0 ? "194,69,59" : state.moved > 0 ? "47,143,91" : "20,33,61";

  const pos = state.pos || { x: 0, y: 0 };
  return (
    /* stage: larger than the watch so the whole shadow sits inside the moving layer (no trails when dragging) */
    <div style={{ position: "absolute", left: -PAD, top: -PAD, width: `calc(100% + ${2 * PAD}px)`, height: `calc(100% + ${2 * PAD}px)`,
                  transform: `translate3d(${pos.x}px, ${pos.y}px, 0)`, willChange: "transform",
                  pointerEvents: "none", userSelect: "none", WebkitUserSelect: "none" }}
         onDragStart={e => e.preventDefault()}>
     <div style={{ position: "absolute", left: PAD, top: PAD, right: PAD, bottom: PAD, pointerEvents: "auto" }}>
      <style>{css}</style>
      {/* the watch: click to open / close the tab */}
      <div style={{ ...layer, cursor: state.dragging ? "grabbing" : "pointer", borderRadius: "50%" }}
           onMouseDown={e => pressWatch(e, state, dispatch)}
           title="Click for the signals · drag to move">
        <img draggable={false} src={A + "base.png"} style={castShadow(16, 18, 0.42)} />
        <img draggable={false} src={A + "base.png"} style={castShadow(6, 7, 0.40)} />
        <img draggable={false} src={A + "base.png"} style={castShadow(1.5, 2, 0.55)} />
        <img draggable={false} src={A + "base.png"} style={{ ...layer, pointerEvents: "none" }} />
        <div style={handShadow}><img draggable={false} src={A + "hour.png"} style={rot(h * 30 - M.hour_ang)} /></div>
        <div style={handShadow}><img draggable={false} src={A + "minute.png"} style={rot(m * 6 - M.min_ang)} /></div>
        <div style={handShadow}>
          <img draggable={false} src={A + "needle.png"}
               style={{ ...rot(needle), transition: "transform 2.4s cubic-bezier(.3,1.35,.5,1)" }} />
        </div>
        <div style={handShadow}><img draggable={false} src={A + "hub.png"} style={layer} /></div>
        {hasNews && (
          <div style={{ "--rb": dotRGB, position: "absolute", right: "11%", top: "9%", width: 14, height: 14,
                        borderRadius: 14, background: `rgb(${dotRGB})`, border: "2px solid #fff",
                        animation: "rbPulse 1.8s infinite", pointerEvents: "none" }} />
        )}
      </div>
      {state.open && D && <Panel D={D} sc={sc} unseen={state.unseen || {}} dispatch={dispatch} pos={pos} />}
     </div>
    </div>
  );
};
