/*
 * Omi mascot runtime for the phone page: the shared clock, timing, colours and SVG
 * helpers every look uses. A web port of omarchy/plugin/OmiMascot.qml (the runtime)
 * and MascotCanvas.qml (the 100 x 100 drawing space). No libraries, no canvas.
 *
 * ===================================================================================
 * LOOK CONTRACT  (read this before porting omarchy/plugin/Mascot<Name>.qml)
 * ===================================================================================
 *
 * A look is an ES module at /mascot/<name>.js (name: omi, owl, terminal, butler,
 * sticky, cat, ghost, dog). Its default export builds the SVG once and returns an
 * updater that runs every frame:
 *
 *   import { parts } from "./parts.js";          // eyes, soft, badge, zzz
 *
 *   export default function look(api) {
 *     const body = api.el("rect", { x: 6, y: 8, width: 88, height: 84, rx: 31 });
 *     const eyes = parts.eyes(api);
 *     const badge = parts.badge(api);
 *     return {
 *       update(m) {                                 // required, once per frame
 *         api.set(body, { fill: m.bodyColor });     // set() only touches changed attrs
 *         eyes.update(m, { cy: 47, w: 9, h: 20 });
 *         badge.update(m);
 *       },
 *       destroy() {},                               // optional; DOM is removed for you
 *     };
 *   }
 *
 * Drawing: SVG user units are the QML canvas units (viewBox 0 0 100 100, overflow
 * visible so halos may spill out like in QML). Paint order is document order, so
 * create elements in the QML's declaration order. Port only the non-compact branch.
 * A QML Rectangle border sits inside its bounds; an SVG stroke is centred on the
 * edge, so inset the rect by half the border width (see omi.js). A QML Text's y is
 * the top of its line: use dominant-baseline "text-before-edge" (see parts.zzz), or
 * "central" for anchors.centerIn (see parts.badge).
 *
 * `api` (one per mascot instance, stable for the look's lifetime):
 *   api.root                <g> the look draws into (its own parent for el()).
 *   api.el(tag, attrs, parent = api.root)   create an SVG element, returns it.
 *   api.set(node, attrs)    set attributes, skipping unchanged values (numbers are
 *                           rounded to 3 decimals; Color objects become CSS). A value
 *                           of null removes the attribute.
 *   api.show(node, bool)    display on/off (QML `visible`).
 *   api.text(node, string)  set textContent if changed.
 *   api.linear(stops, attrs?) / api.radial(stops, attrs?)
 *                           a gradient in <defs> -> { id, url, node, set(stops) }.
 *                           stops: [[offset 0..1, Color], ...]. Default units are
 *                           objectBoundingBox; linear defaults to top -> bottom,
 *                           exactly like a QML Rectangle's Gradient. Use as
 *                           fill: grad.url. Call grad.set(stops) each frame if the
 *                           colours change (diffed, cheap).
 *   api.transform({ x, y, scale, xScale, yScale, rotation, origin: [ox, oy], list })
 *                           a transform string with QML Item semantics: the item is
 *                           scaled and rotated about `origin` (QML transformOrigin,
 *                           default [50, 50] for a 100 x 100 Item), then each entry of
 *                           `list` (QML `transform: [...]`, in order, each a string
 *                           such as "rotate(12 50 52)"), then moved by (x, y).
 *   api.track(spec)         a QML SequentialAnimation (see Track below).
 *   api.follow(initial, { ms, ease, overshoot })   a QML Behavior (see Follow).
 *   api.timer(ms)           a QML Timer: t.tick(running, now) is true on the frames
 *                           it fires (repeating); set t.interval to change it.
 *   api.ease                the easing functions by QML name (see EASE).
 *   api.mix / lighter / darker / alpha / luminance / rgba   colour helpers (also on m).
 *   api.uid(prefix)         a page-unique id, for clipPaths, masks, extra defs.
 *   api.defs                the <defs> element.
 *
 * `m` (the frame state, the QML `m` / `look.m`; a fresh object every frame):
 *   m.phase        "offline" | "idle" | "listening" | "thinking" | "speaking"
 *                  | "acting" | "confirming"
 *   m.now          frame clock in ms (performance.now()); pass it to tracks/follows
 *   m.t            seconds since the mascot was created
 *   m.dt           ms since the previous frame (0 on a static render)
 *   m.animate      QML m.animate: false under reduced motion. Then draw a still,
 *                  distinct pose per phase: run no tracks (pass m.animate in their
 *                  running condition) and give follows enabled = m.animate.
 *   m.reduceMotion the inverse, for readability
 *   m.compact      always false on the web
 *   m.showHalo     true when the host wants the companion halo (phone: yes)
 *   m.size         rendered width in CSS px (QML m.size)
 *   m.blinkFactor  1 open .. 0.08 closed; blinks every 2.8-5.4 s except while
 *                  offline or listening (QML timing)
 *   m.breath       0..1..0 over 4.2 s (InOutSine), 0 under reduced motion
 *   m.speakPulse   0.25..1. While speaking: the agent's live output level when the
 *                  host feeds setLevel(), else the QML talking rhythm. 0.35 otherwise.
 *   m.level        the live voice level 0..1 (smoothed), or null when none arrived in
 *                  the last 200 ms. Speaking: agent output. Listening: user mic.
 *   m.hear         the user's mic level 0..1 while listening (0 otherwise or stale);
 *                  a look may use it to react to the user's voice
 *   m.posture      eases (OutBack 240 ms) to listening 1, confirming -0.6, else 0
 *   m.bodyLift     QML bodyLift (perk up, nod with speech, lean back) plus a small
 *                  lift with m.hear while listening; 0 under reduced motion.
 *                  Looks apply it as the QML does (usually y: -m.bodyLift).
 *   m.thinkGlanceX, m.thinkGlanceY   the thinking glance (-0.75..0.75); held at its
 *                  first pose (-0.75, -0.55) under reduced motion
 *   m.gazeX, m.gazeY   gaze in [-1, 1] (thinking: the glance; else setGaze())
 *   m.lookX, m.lookY   raw setGaze() values
 *   m.foreground, m.accent, m.urgent, m.warm, m.background, m.solidBackground
 *                  Color objects from the page theme (--fg, --accent, --red,
 *                  --yellow, --bg). background is solid on the web.
 *   m.bodyColor, m.eyeColor   the per-phase colours from OmiMascot.qml
 *   m.light        background luminance > 0.5
 *   m.mix(a, b, t), m.lighter(c, t), m.darker(c, t), m.alpha(c, a), m.luminance(c)
 *                  the QML colour helpers; return Color objects.
 *
 * Track (QML SequentialAnimation of ParallelAnimation steps):
 *   const hop = api.track({
 *     loop: true,                       // Animation.Infinite; false = one shot
 *     from: { y: 0, r: 0 },             // initial values (keys default to 0)
 *     stopTo: { y: 0 },                 // QML onStopped: snap here when stopped or
 *                                       // finished; omit to hold (QML default)
 *     steps: [
 *       { ms: 240, ease: "OutCubic", to: { y: -6, r: -3 } },   // parallel numbers
 *       { ms: 420 },                                          // PauseAnimation
 *       { ms: 300, ease: "OutBack", overshoot: 2, from: { y: 0 }, to: { y: 1 } },
 *     ],
 *   });
 *   const v = hop.run(m.animate && m.phase === "acting", m.now);   // -> { y, r }
 * run() starts it (from the current values, like QML) when the condition turns
 * true and stops it when it turns false. One-shot: hop.restart(m.now) then
 * hop.sample(m.now) each frame. A nested Sequential inside a Parallel becomes two
 * tracks with the same running condition and the same cycle length.
 * `SequentialAnimation on prop` / `NumberAnimation on prop` are tracks too.
 *
 * Follow (QML Behavior on a property):
 *   const w = api.follow(9, { ms: 170, ease: "OutCubic" });
 *   const width = w.to(target, m.now, m.animate);   // enabled=false jumps
 * Pass `undefined` as the initial value to land on the first target without a tween
 * (a QML binding's first value).
 * Each new target restarts the tween from the current value, like QML. Works for
 * numbers and Color objects (ColorAnimation).
 *
 * Parts (parts.js, ports of MascotEyes / MascotSoft / MascotBadge / MascotZzz; each
 * takes the same properties as the QML component, created in paint order):
 *   parts.soft(api, parent?)  .update({ cx, cy, rx, ry, color, strength, core, visible })
 *   parts.eyes(api, parent?)  .update(m, { leftX, rightX, cy, w, h, color, glow,
 *                                         catchlight, rangeX, rangeY, phase })
 *   parts.badge(api, parent?) .update(m, { visible })
 *   parts.zzz(api, parent?)   .update(m, { originX, originY, visible })
 *
 * Fidelity: match the QML shapes, numbers, easings and per-phase expressions; every
 * phase must differ in shape, not only colour. Check with the gallery against the
 * offscreen QML render (omarchy/qml-test).
 * ===================================================================================
 */

export const PHASES = ["offline", "idle", "listening", "thinking", "speaking", "acting", "confirming"];
export const PERSONAS = ["omi", "owl", "terminal", "butler", "sticky", "cat", "ghost", "dog"];

const SVGNS = "http://www.w3.org/2000/svg";
const LEVEL_STALE_MS = 200;
const STILL_GLANCE = Object.freeze({ x: -0.75, y: -0.55 }); // thinking under reduced motion

// --- easing (Qt's curves) ------------------------------------------------------------

const backOut = (s = 1.70158) => (t) => { t -= 1; return t * t * ((s + 1) * t + s) + 1; };
const backIn = (s = 1.70158) => (t) => t * t * ((s + 1) * t - s);

export const EASE = {
  Linear: (t) => t,
  InQuad: (t) => t * t,
  OutQuad: (t) => 1 - (1 - t) * (1 - t),
  InOutQuad: (t) => (t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2),
  InCubic: (t) => t * t * t,
  OutCubic: (t) => 1 - Math.pow(1 - t, 3),
  InOutCubic: (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2),
  InSine: (t) => 1 - Math.cos((t * Math.PI) / 2),
  OutSine: (t) => Math.sin((t * Math.PI) / 2),
  InOutSine: (t) => -(Math.cos(Math.PI * t) - 1) / 2,
  OutBack: backOut(),
  InBack: backIn(),
};

/** An easing function from a QML name (and OutBack/InBack overshoot) or a function. */
export function easing(name = "Linear", overshoot) {
  if (typeof name === "function") return name;
  if (overshoot !== undefined && name === "OutBack") return backOut(overshoot);
  if (overshoot !== undefined && name === "InBack") return backIn(overshoot);
  return EASE[name] || EASE.Linear;
}

// --- colour --------------------------------------------------------------------------

/** An sRGB colour with channels in 0..1, like a QML color. String(c) is CSS. */
export class Color {
  constructor(r, g, b, a = 1) {
    this.r = r; this.g = g; this.b = b; this.a = a;
  }
  toString() {
    const c = (v) => Math.round(Math.max(0, Math.min(1, v)) * 255);
    const a = Math.round(Math.max(0, Math.min(1, this.a)) * 1000) / 1000;
    return a >= 1 ? `rgb(${c(this.r)},${c(this.g)},${c(this.b)})` : `rgba(${c(this.r)},${c(this.g)},${c(this.b)},${a})`;
  }
}

export const rgba = (r, g, b, a = 1) => new Color(r, g, b, a);
export const mix = (a, b, t) => new Color(a.r + (b.r - a.r) * t, a.g + (b.g - a.g) * t, a.b + (b.b - a.b) * t, a.a + (b.a - a.a) * t);
export const lighter = (c, t) => mix(c, new Color(1, 1, 1, c.a), t);
export const darker = (c, t) => mix(c, new Color(0, 0, 0, c.a), t);
export const alpha = (c, a) => new Color(c.r, c.g, c.b, a);
export const luminance = (c) => 0.2126 * c.r + 0.7152 * c.g + 0.0722 * c.b;

/** Parse #rgb, #rrggbb, #rrggbbaa, rgb() and rgba(); null when it cannot. */
export function parseColor(text) {
  const s = String(text || "").trim();
  let m = /^#([0-9a-f]{3,8})$/i.exec(s);
  if (m) {
    let h = m[1];
    if (h.length === 3 || h.length === 4) h = [...h].map((x) => x + x).join("");
    if (h.length !== 6 && h.length !== 8) return null;
    const n = (i) => parseInt(h.slice(i, i + 2), 16) / 255;
    return new Color(n(0), n(2), n(4), h.length === 8 ? n(6) : 1);
  }
  m = /^rgba?\(\s*([\d.]+)[\s,]+([\d.]+)[\s,]+([\d.]+)(?:[\s,/]+([\d.]+%?))?\s*\)$/i.exec(s);
  if (m) {
    let a = m[4] === undefined ? 1 : parseFloat(m[4]);
    if (m[4] && m[4].endsWith("%")) a /= 100;
    return new Color(+m[1] / 255, +m[2] / 255, +m[3] / 255, a);
  }
  return null;
}

function sameValue(a, b) {
  if (a instanceof Color && b instanceof Color) return a.r === b.r && a.g === b.g && a.b === b.b && a.a === b.a;
  return a === b;
}

function lerp(a, b, t) {
  if (a instanceof Color && b instanceof Color) return mix(a, b, t);
  return a + (b - a) * t;
}

// --- time: tracks, follows, timers --------------------------------------------------

/** A QML SequentialAnimation whose steps are ParallelAnimations of NumberAnimations. */
export class Track {
  constructor({ steps = [], loop = false, from = {}, stopTo = null } = {}) {
    this.steps = steps.map((s) => ({ ...s, fn: easing(s.ease, s.overshoot), ms: Math.max(0, s.ms || 0) }));
    this.loop = loop;
    this.stopTo = stopTo;
    this.total = this.steps.reduce((sum, s) => sum + s.ms, 0);
    const keys = new Set(Object.keys(from));
    for (const s of this.steps) {
      for (const k of Object.keys(s.to || {})) keys.add(k);
      for (const k of Object.keys(s.from || {})) keys.add(k);
    }
    this.values = {};
    for (const k of keys) this.values[k] = from[k] ?? 0;
    this.running = false;
    this.t0 = 0;
    this.start0 = null;
    this.cycleEnd = null;
  }

  start(now) {
    this.running = true;
    this.t0 = now;
    this.start0 = { ...this.values };
    this.cycleEnd = this._walk(this.start0, Infinity);
  }

  restart(now) { this.start(now); }

  stop() {
    if (!this.running) return;
    this.running = false;
    if (this.stopTo) Object.assign(this.values, this.stopTo);
  }

  /** Start on a rising condition, stop on a falling one, then sample. */
  run(running, now) {
    if (running && !this.running) this.start(now);
    else if (!running && this.running) this.stop();
    return this.sample(now);
  }

  sample(now) {
    if (!this.running) return this.values;
    let elapsed = now - this.t0;
    if (this.total <= 0) {
      this.values = { ...this.cycleEnd };
      if (!this.loop) this._finish();
      return this.values;
    }
    let base = this.start0;
    if (elapsed >= this.total) {
      if (!this.loop) {
        this.values = { ...this.cycleEnd };
        this._finish();
        return this.values;
      }
      elapsed %= this.total;
      base = this.cycleEnd;
    }
    this.values = this._walk(base, elapsed);
    return this.values;
  }

  _finish() {
    this.running = false;
    if (this.stopTo) Object.assign(this.values, this.stopTo);
  }

  _walk(base, elapsed) {
    const cur = { ...base };
    let t = 0;
    for (const s of this.steps) {
      if (elapsed < t + s.ms) {
        const p = s.fn(Math.max(0, Math.min(1, (elapsed - t) / s.ms)));
        for (const k of Object.keys(s.to || {})) {
          const a = s.from && k in s.from ? s.from[k] : cur[k];
          cur[k] = a + (s.to[k] - a) * p;
        }
        return cur;
      }
      for (const k of Object.keys(s.to || {})) cur[k] = s.to[k];
      t += s.ms;
    }
    return cur;
  }
}

/** A QML Behavior: a new target restarts the tween from the current value. */
export class Follow {
  constructor(initial, { ms = 200, ease = "OutCubic", overshoot } = {}) {
    this.ms = ms;
    this.fn = easing(ease, overshoot);
    this.from = initial;
    this.target = initial;
    this.t0 = -Infinity;
  }

  to(target, now, enabled = true) {
    if (this.target === undefined) {  // the first binding lands without animating, like QML
      this.from = this.target = target;
      return target;
    }
    if (!sameValue(target, this.target)) {
      if (enabled && this.ms > 0) {
        this.from = this.value(now);
        this.t0 = now;
      } else {
        this.from = target;
        this.t0 = -Infinity;
      }
      this.target = target;
    } else if (!enabled) {
      this.from = target;
      this.t0 = -Infinity;
    }
    return this.value(now);
  }

  value(now) {
    const p = this.ms > 0 ? (now - this.t0) / this.ms : 1;
    if (p >= 1) return this.target;
    return lerp(this.from, this.target, this.fn(Math.max(0, p)));
  }

  get moving() { return this.t0 > -Infinity; }
}

/** A repeating QML Timer, restarted whenever it starts running. */
export class Timer {
  constructor(ms) {
    this.interval = ms;
    this.running = false;
    this.next = 0;
  }

  tick(running, now) {
    if (!running) { this.running = false; return false; }
    if (!this.running) { this.running = true; this.next = now + this.interval; return false; }
    if (now >= this.next) { this.next = now + this.interval; return true; }
    return false;
  }
}

// --- svg -----------------------------------------------------------------------------

let uidCounter = 0;
export const uid = (prefix = "m") => `omi-${prefix}-${++uidCounter}`;

function attrValue(v) {
  if (typeof v === "number") return String(Math.round(v * 1000) / 1000);
  return String(v);
}

/** Set attributes, skipping values that did not change since the last set(). */
export function set(node, attrs) {
  let cache = node.__omi;
  if (!cache) cache = node.__omi = Object.create(null);
  for (const k in attrs) {
    const raw = attrs[k];
    const v = raw === null || raw === undefined ? null : attrValue(raw);
    if (cache[k] === v) continue;
    cache[k] = v;
    if (v === null) node.removeAttribute(k);
    else node.setAttribute(k, v);
  }
  return node;
}

export function el(tag, attrs = {}, parent = null) {
  const node = document.createElementNS(SVGNS, tag);
  set(node, attrs);
  if (parent) parent.appendChild(node);
  return node;
}

export const show = (node, on) => set(node, { display: on ? null : "none" });

export function text(node, value) {
  if (node.__omiText !== value) {
    node.__omiText = value;
    node.textContent = value;
  }
  return node;
}

/** QML Item transform: scale/rotate about origin, then `list` in order, then (x, y). */
export function transform({ x = 0, y = 0, scale = 1, xScale, yScale, rotation = 0, origin = [50, 50], list = [] } = {}) {
  const parts = [];
  if (x || y) parts.push(`translate(${attrValue(x)} ${attrValue(y)})`);
  for (let i = list.length - 1; i >= 0; i--) if (list[i]) parts.push(list[i]);
  const sx = (xScale ?? 1) * scale, sy = (yScale ?? 1) * scale;
  if (rotation || sx !== 1 || sy !== 1) {
    const [ox, oy] = origin;
    parts.push(`translate(${attrValue(ox)} ${attrValue(oy)})`);
    if (rotation) parts.push(`rotate(${attrValue(rotation)})`);
    if (sx !== 1 || sy !== 1) parts.push(`scale(${attrValue(sx)} ${attrValue(sy)})`);
    parts.push(`translate(${attrValue(-ox)} ${attrValue(-oy)})`);
  }
  return parts.length ? parts.join(" ") : null;
}

function gradient(defs, tag, stops, attrs) {
  const id = uid("g");
  const node = el(tag, { id, ...attrs }, defs);
  const stopNodes = [];
  const g = {
    id,
    url: `url(#${id})`,
    node,
    set(list) {
      while (stopNodes.length < list.length) stopNodes.push(el("stop", {}, node));
      while (stopNodes.length > list.length) stopNodes.pop().remove();
      list.forEach(([offset, color], i) => {
        const c = color instanceof Color ? color : parseColor(color) || new Color(0, 0, 0, 1);
        set(stopNodes[i], {
          offset: Math.max(0, Math.min(1, offset)),
          "stop-color": String(new Color(c.r, c.g, c.b, 1)),
          "stop-opacity": Math.max(0, Math.min(1, c.a)),
        });
      });
      return g;
    },
  };
  return g.set(stops);
}

// --- the shared runtime (OmiMascot.qml) -----------------------------------------------

/** The per-frame state object looks receive as `m`. */
class Frame {
  mix(a, b, t) { return mix(a, b, t); }
  lighter(c, t) { return lighter(c, t); }
  darker(c, t) { return darker(c, t); }
  alpha(c, a) { return alpha(c, a); }
  luminance(c) { return luminance(c); }
}

export const DEFAULT_THEME = {
  foreground: parseColor("#ececf0"),
  accent: parseColor("#6ea8fe"),
  urgent: parseColor("#ff6b6b"),
  warm: parseColor("#f2c94c"),
  background: parseColor("#141416"),
};

/**
 * The timing every look shares, from OmiMascot.qml: blink, thinking glance, the voice
 * pulse (or live level), breath, posture and body lift, gaze and the phase colours.
 */
export class Driver {
  constructor() {
    this.phase = "idle";
    this.lookX = 0;
    this.lookY = 0;
    this.theme = { ...DEFAULT_THEME };
    this.showHalo = true;
    this.size = 100;
    this.created = performance.now();
    this.lastNow = null;

    this.levelValue = 0;
    this.levelAt = -Infinity;
    this.levelSmooth = 0;
    this.liveMix = new Follow(0, { ms: 150, ease: "InOutSine" });

    this.blinkTimer = new Timer(3400);
    this.blink = new Track({
      from: { v: 1 }, stopTo: { v: 1 },
      steps: [{ ms: 75, ease: "OutCubic", to: { v: 0.08 } }, { ms: 120, ease: "OutCubic", to: { v: 1 } }],
    });
    this.glance = new Track({
      loop: true, from: { x: 0, y: 0 }, stopTo: { x: 0, y: 0 },
      steps: [
        { ms: 320, ease: "InOutCubic", to: { x: -0.75, y: -0.55 } },
        { ms: 420 },
        { ms: 360, ease: "InOutCubic", to: { x: 0.75, y: -0.45 } },
        { ms: 420 },
        { ms: 280, ease: "InOutCubic", to: { x: 0, y: 0 } },
        { ms: 300 },
      ],
    });
    this.pulse = new Track({
      loop: true, from: { v: 0.35 }, stopTo: { v: 0.35 },
      steps: [
        { ms: 150, ease: "OutCubic", to: { v: 1.0 } },
        { ms: 130, ease: "InOutSine", to: { v: 0.35 } },
        { ms: 120, ease: "OutCubic", to: { v: 0.8 } },
        { ms: 160, ease: "InOutSine", to: { v: 0.25 } },
        { ms: 110, ease: "OutCubic", to: { v: 0.65 } },
        { ms: 150, ease: "InOutSine", to: { v: 0.3 } },
      ],
    });
    this.breath = new Track({
      loop: true, from: { v: 0 }, stopTo: { v: 0 },
      steps: [
        { ms: 2100, ease: "InOutSine", from: { v: 0 }, to: { v: 1 } },
        { ms: 2100, ease: "InOutSine", from: { v: 1 }, to: { v: 0 } },
      ],
    });
    this.posture = new Follow(0, { ms: 240, ease: "OutBack" });
  }

  setLevel(x, now = performance.now()) {
    const v = Number(x);
    this.levelValue = Number.isFinite(v) ? Math.max(0, Math.min(1, v)) : 0;
    this.levelAt = now;
  }

  /** Advance to `now` and return the frame state for the look. */
  frame(now, animate) {
    const phase = this.phase;
    const dt = this.lastNow === null || !animate ? 0 : Math.min(100, Math.max(0, now - this.lastNow));
    this.lastNow = animate ? now : null;

    // Blink: a timer while awake and not listening, a quick close-open each time.
    if (this.blinkTimer.tick(animate && phase !== "offline" && phase !== "listening", now)) {
      this.blink.restart(now);
      this.blinkTimer.interval = 2800 + Math.round(Math.random() * 2600);
    }
    if (!animate) this.blink.stop();
    const blinkFactor = this.blink.sample(now).v;

    // Reduced motion: thinking holds the glance's first pose, so it never looks like idle.
    const moving = this.glance.run(animate && phase === "thinking", now);
    const glance = !animate && phase === "thinking" ? STILL_GLANCE : moving;
    const rhythm = this.pulse.run(animate && phase === "speaking", now).v;
    const breath = this.breath.run(animate, now).v;
    const postureTarget = phase === "listening" ? 1 : phase === "confirming" ? -0.6 : 0;
    const posture = this.posture.to(postureTarget, now, animate);

    // Live voice level: fast attack, slower release, faded in and out over 150 ms.
    const fresh = animate && now - this.levelAt < LEVEL_STALE_MS;
    const target = fresh ? this.levelValue : 0;
    if (dt > 0) {
      const tau = target > this.levelSmooth ? 30 : 110;
      this.levelSmooth += (target - this.levelSmooth) * (1 - Math.exp(-dt / tau));
    } else if (!animate) {
      this.levelSmooth = 0;
    }
    const live = this.liveMix.to(fresh ? 1 : 0, now, animate);
    const level = fresh ? this.levelSmooth : null;

    let speakPulse = rhythm;
    if (phase === "speaking" && live > 0) speakPulse = rhythm + (0.25 + 0.75 * this.levelSmooth - rhythm) * live;
    const hear = phase === "listening" ? this.levelSmooth * live : 0;

    const bodyLift = animate
      ? 5.5 * posture + (phase === "speaking" ? 9 * (speakPulse - 0.25) : 0) + (phase === "listening" ? 4 * hear : 0)
      : 0;

    const th = this.theme;
    const bg = new Color(th.background.r, th.background.g, th.background.b, 1);
    const fg = th.foreground;
    const accent = th.accent;
    const urgent = th.urgent;
    let bodyColor = fg, eyeColor = fg;
    if (phase === "offline") { bodyColor = mix(fg, bg, 0.62); eyeColor = mix(fg, bg, 0.55); }
    else if (phase === "confirming") { bodyColor = urgent; eyeColor = urgent; }
    else if (phase === "listening" || phase === "acting") { bodyColor = accent; eyeColor = accent; }

    const clamp1 = (v) => Math.max(-1, Math.min(1, v));
    const m = new Frame();
    Object.assign(m, {
      phase,
      now,
      t: (now - this.created) / 1000,
      dt,
      animate,
      reduceMotion: !animate,
      compact: false,
      showHalo: this.showHalo,
      size: this.size,
      blinkFactor,
      breath,
      speakPulse,
      level,
      hear,
      posture,
      bodyLift,
      thinkGlanceX: glance.x,
      thinkGlanceY: glance.y,
      gazeX: phase === "thinking" ? glance.x : clamp1(this.lookX),
      gazeY: phase === "thinking" ? glance.y : clamp1(this.lookY),
      lookX: this.lookX,
      lookY: this.lookY,
      foreground: fg,
      accent,
      urgent,
      warm: th.warm,
      background: bg,
      solidBackground: bg,
      light: luminance(bg) > 0.5,
      bodyColor,
      eyeColor,
    });
    return m;
  }

  /** True while something is still moving and a reduced-motion render needs no loop. */
  get settled() { return !this.posture.moving; }
}

/** The `api` object a look receives (see the contract above). */
export function makeApi(root, defs, sizeRef) {
  return {
    root,
    defs,
    el: (tag, attrs = {}, parent = root) => el(tag, attrs, parent),
    set,
    show,
    text,
    transform,
    linear: (stops, attrs = {}) => gradient(defs, "linearGradient", stops, { x1: 0, y1: 0, x2: 0, y2: 1, ...attrs }),
    radial: (stops, attrs = {}) => gradient(defs, "radialGradient", stops, attrs),
    track: (spec) => new Track(spec),
    follow: (initial, opts) => new Follow(initial, opts),
    timer: (ms) => new Timer(ms),
    ease: EASE,
    easing,
    mix, lighter, darker, alpha, luminance, rgba,
    parseColor,
    uid,
    get size() { return sizeRef.size; },
  };
}
