// Omi's face on the phone page: the web counterpart of omarchy/plugin/OmiMascot.qml.
//
//   import { createMascot } from "/mascot/mascot.js";
//   const face = createMascot(container, { persona: "omi" });
//   face.setPhase("listening");   // offline idle listening thinking speaking acting confirming
//   face.setLevel(0.6);           // live voice level 0..1 (agent output while speaking,
//                                 // user mic while listening); the QML rhythm returns
//                                 // when no level arrives for 200 ms
//   face.setGaze(x, y);           // -1..1
//   face.setPersona("owl");       // looks load lazily from /mascot/<name>.js
//   face.destroy();
//
// Options: persona (default "omi"), reduceMotion (default: follows the
// prefers-reduced-motion media query live), halo (default true: the breathing ring
// the desktop companion wears; it spills 12% outside the box, so leave room).
// Colours come from the page's CSS variables (--fg, --accent, --red, --yellow, --bg)
// read on the container, so the face follows the Omarchy theme; call refreshTheme()
// after swapping the theme stylesheet (it is also re-read every few seconds).
// The art is aria-hidden; put the state text next to it.

import { Driver, PERSONAS, PHASES, DEFAULT_THEME, makeApi, el, parseColor } from "./runtime.js";

export { PERSONAS, PHASES };

const THEME_VARS = { foreground: "--fg", accent: "--accent", urgent: "--red", warm: "--yellow", background: "--bg" };
const CALM = new Set(["idle", "offline"]);
const CALM_FRAME_MS = 30; // about 30 fps while calm
const THEME_EVERY_MS = 3000;
const modules = new Map();

function loadLook(name) {
  if (!modules.has(name)) {
    // Only known persona names reach the import, so no other path can be built here.
    const p = import(`./${name}.js`).then((mod) => mod.default);
    p.catch(() => modules.delete(name));
    modules.set(name, p);
  }
  return modules.get(name);
}

export function createMascot(container, { persona = "omi", reduceMotion, halo = true } = {}) {
  const svg = el("svg", {
    viewBox: "0 0 100 100", width: "100%", height: "100%", overflow: "visible",
    "aria-hidden": "true", focusable: "false", class: "omi-mascot",
  }, container);
  const defs = el("defs", {}, svg);
  const driver = new Driver();
  driver.showHalo = halo;
  const sizeRef = { size: 100 };

  let look = null;        // { update, destroy } of the drawn look
  let lookRoot = null;
  let lookDefs = null;
  let wanted = null;      // persona being loaded or shown
  let shown = null;
  let raf = 0;
  let destroyed = false;
  let themeAt = -Infinity;
  let probe = null;

  const media = typeof matchMedia === "function" ? matchMedia("(prefers-reduced-motion: reduce)") : null;
  let drawnAt = -Infinity;
  const reduced = () => (reduceMotion === undefined ? Boolean(media && media.matches) : Boolean(reduceMotion));
  const animating = () => !reduced();

  function colorOf(value) {
    const direct = parseColor(value);
    if (direct || !value) return direct;
    // Any other CSS colour syntax: let the browser resolve it.
    if (!probe) {
      probe = document.createElement("span");
      probe.hidden = true;
      container.appendChild(probe);
    }
    probe.style.color = "";
    probe.style.color = value;
    return parseColor(getComputedStyle(probe).color);
  }

  function readTheme() {
    const cs = getComputedStyle(container);
    const theme = {};
    for (const [key, name] of Object.entries(THEME_VARS)) {
      theme[key] = colorOf(cs.getPropertyValue(name).trim()) || DEFAULT_THEME[key];
    }
    driver.theme = theme;
  }

  function render(now) {
    if (!look) return;
    if (now - themeAt > THEME_EVERY_MS) {
      themeAt = now;
      readTheme();
    }
    look.update(driver.frame(now, animating()));
  }

  function frame(now) {
    raf = 0;
    if (destroyed || document.hidden) return;
    // Idle and offline only breathe and blink: half the frame rate is plenty, and the
    // phone left on Ready between calls spends half as much drawing.
    if (!CALM.has(driver.phase) || now - drawnAt >= CALM_FRAME_MS) {
      render(now);
      drawnAt = now;
    }
    if (animating()) raf = requestAnimationFrame(frame);
  }

  // Animate with requestAnimationFrame while motion is allowed and the page is visible;
  // otherwise draw one still frame whenever something changes.
  function kick() {
    if (destroyed || raf || document.hidden) return;
    if (animating()) raf = requestAnimationFrame(frame);
    else render(performance.now());
  }

  async function show(name) {
    const target = PERSONAS.includes(name) ? name : "omi";
    wanted = target;
    let make;
    try {
      make = await loadLook(target);
    } catch (err) {
      if (target !== "omi") {
        console.warn(`mascot: look "${target}" failed to load, showing omi`, err);
        if (wanted === target) return show("omi");
      }
      throw err;
    }
    if (destroyed || wanted !== target || shown === target) return;
    if (look && look.destroy) look.destroy();
    if (lookRoot) lookRoot.remove();
    if (lookDefs) lookDefs.remove();
    lookDefs = el("g", {}, defs);
    lookRoot = el("g", { class: `omi-look omi-look-${target}` }, svg);
    look = make(makeApi(lookRoot, lookDefs, sizeRef));
    shown = target;
    svg.dataset.persona = target;
    themeAt = -Infinity;
    if (!raf && !document.hidden) render(performance.now());
    kick();
  }

  const onVisibility = () => kick();
  const onMotion = () => kick();
  document.addEventListener("visibilitychange", onVisibility);
  if (media && media.addEventListener) media.addEventListener("change", onMotion);
  const resize = typeof ResizeObserver === "function"
    ? new ResizeObserver(() => { sizeRef.size = driver.size = svg.clientWidth || 100; kick(); })
    : null;
  if (resize) resize.observe(svg);

  show(persona).catch((err) => console.error("mascot: cannot load a look", err));

  return {
    element: svg,
    setPhase(phase) {
      const next = PHASES.includes(phase) ? phase : "idle";
      if (next === driver.phase) return;
      driver.phase = next;
      svg.dataset.phase = next;
      kick();
    },
    setPersona(name) {
      show(name).catch((err) => console.error("mascot: cannot load a look", err));
    },
    setLevel(x) {
      driver.setLevel(x);
    },
    setGaze(x, y) {
      driver.lookX = Number(x) || 0;
      driver.lookY = Number(y) || 0;
      kick();
    },
    refreshTheme() {
      themeAt = -Infinity;
      kick();
    },
    destroy() {
      destroyed = true;
      if (raf) cancelAnimationFrame(raf);
      raf = 0;
      document.removeEventListener("visibilitychange", onVisibility);
      if (media && media.removeEventListener) media.removeEventListener("change", onMotion);
      if (resize) resize.disconnect();
      if (look && look.destroy) look.destroy();
      look = null;
      if (probe) probe.remove();
      svg.remove();
    },
  };
}
