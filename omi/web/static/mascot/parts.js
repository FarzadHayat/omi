// Shared parts the looks draw with, ported from omarchy/plugin:
//   soft   MascotSoft.qml   a soft round glow or shadow
//   eyes   MascotEyes.qml   a pair of eyes that change shape with the phase
//   badge  MascotBadge.qml  the "?" worn while Omi waits for a yes or no
//   zzz    MascotZzz.qml    z's drifting up while Omi sleeps (offline)
// Each takes the QML component's properties (canvas units) and draws in paint order
// where it is created. See the contract at the top of runtime.js.

import { Color } from "./runtime.js";

/** MascotSoft: colour at the centre fading to nothing at the edge. */
export function soft(api, parent = api.root) {
  const grad = api.radial([]);
  const node = api.el("ellipse", { fill: grad.url }, parent);
  return {
    node,
    update({ cx = 50, cy = 50, rx = 20, ry, color = new Color(0, 0, 0, 1), strength = 0.5, core = 0, visible = true } = {}) {
      api.show(node, visible);
      if (!visible) return;
      const a = (k) => api.alpha(color, strength * k);
      grad.set([
        [0, a(1)],
        [Math.max(0.01, core), a(core > 0 ? 1 : 0.85)],
        [0.55 + core * 0.3, a(0.35)],
        [1, a(0)],
      ]);
      api.set(node, { cx, cy, rx: Math.max(0.01, rx), ry: Math.max(0.01, ry ?? rx) });
    },
  };
}

/**
 * MascotEyes: idle / thinking pills that blink, listening bigger with a catchlight,
 * acting narrowed and tilted in, confirming one eye raised, speaking happy ^ ^ arcs,
 * offline closed sleepy curves. Follows the gaze and eases between shapes.
 */
export function eyes(api, parent = api.root) {
  const g = api.el("g", {}, parent);
  const gx = api.follow(undefined, { ms: 140, ease: "OutCubic" });
  const gy = api.follow(undefined, { ms: 140, ease: "OutCubic" });
  const pair = [0, 1].map((index) => ({
    isRight: index === 1,
    glow: soft(api, g),
    rect: api.el("rect", {}, g),
    catchlight: api.el("circle", { fill: "white", opacity: 0.85 }, g),
    arc: api.el("path", { fill: "none", "stroke-linecap": "round" }, g),
    width: api.follow(undefined, { ms: 170, ease: "OutCubic" }),
    y: api.follow(undefined, { ms: 170, ease: "OutCubic" }),
    rotation: api.follow(undefined, { ms: 170, ease: "OutCubic" }),
  }));

  return {
    node: g,
    update(m, o = {}) {
      const leftX = o.leftX ?? 38, rightX = o.rightX ?? 62;
      const cy = o.cy ?? 47, w = o.w ?? 9, h = o.h ?? 20;
      const color = o.color ?? m.eyeColor;
      const glow = o.glow ?? !m.compact;
      const catchlight = o.catchlight ?? true;
      const rangeX = o.rangeX ?? 6, rangeY = o.rangeY ?? 5;
      const phase = o.phase ?? m.phase;
      const arcs = phase === "speaking" || phase === "offline";
      const follows = m.animate && m.phase !== "thinking";
      const ox = gx.to(m.gazeX * rangeX, m.now, follows);
      const oy = gy.to(m.gazeY * rangeY, m.now, follows);
      api.set(g, { transform: api.transform({ x: ox, y: oy }) });

      for (const eye of pair) {
        const cx = eye.isRight ? rightX : leftX;
        const ew = w * (phase === "listening" ? 1.12 : phase === "acting" ? 1.05 : 1);
        let k = 1;
        if (phase === "listening") k = 1.2;
        else if (phase === "acting") k = 0.42;
        else if (phase === "confirming" && eye.isRight) k = 0.72;
        const blinks = phase !== "listening" && phase !== "acting";
        const eh = Math.max(w * 0.35, h * k * (blinks ? m.blinkFactor : 1));
        let ecy = cy;
        if (phase === "acting") ecy = cy + h * 0.1;
        else if (phase === "confirming" && eye.isRight) ecy = cy - h * 0.2;

        eye.glow.update({
          visible: glow && !arcs, cx, cy: ecy, rx: ew * 1.5, ry: Math.max(ew * 1.3, eh * 0.95), color, strength: 0.42,
        });

        const rw = eye.width.to(ew, m.now, m.animate);
        const ry = eye.y.to(ecy - eh / 2, m.now, m.animate);
        const rot = eye.rotation.to(phase === "acting" ? (eye.isRight ? -12 : 12) : 0, m.now, m.animate);
        api.show(eye.rect, !arcs);
        if (!arcs) {
          const rx = cx - rw / 2;
          api.set(eye.rect, {
            x: rx, y: ry, width: rw, height: eh, rx: Math.min(rw, eh) / 2, fill: color,
            transform: api.transform({ rotation: rot, origin: [rx + rw / 2, ry + eh / 2] }),
          });
        }

        const lit = catchlight && phase === "listening" && !m.compact;
        api.show(eye.catchlight, lit);
        if (lit) api.set(eye.catchlight, { cx: cx - ew * 0.14, cy: ecy - eh * 0.26, r: (ew * 0.4) / 2 });

        api.show(eye.arc, arcs);
        if (arcs) {
          const d = phase === "speaking"
            ? `M${cx - w * 0.95},${cy + h * 0.18} Q${cx},${cy - h * 0.55} ${cx + w * 0.95},${cy + h * 0.18}`
            : `M${cx - w * 0.9},${cy + 1} Q${cx},${cy + w * 0.85} ${cx + w * 0.9},${cy + 1}`;
          api.set(eye.arc, { d, stroke: color, "stroke-width": w * (phase === "speaking" ? 0.64 : 0.55) });
        }
      }
    },
  };
}

/** MascotBadge: pops in, then nudges now and then so a waiting question is hard to miss. */
export function badge(api, parent = api.root) {
  const g = api.el("g", {}, parent);
  const disc = api.el("circle", { cx: 0, cy: 0 }, g);
  const mark = api.el("text", {
    x: 0, "text-anchor": "middle", "dominant-baseline": "central",
    "font-family": "system-ui, sans-serif", "font-weight": 900,
  }, g);
  api.text(mark, "?");
  const scale = api.follow(undefined, { ms: 420, ease: "OutBack", overshoot: 2.2 });
  const nudge = api.track({
    loop: true, from: { r: 0 },
    steps: [
      { ms: 1100 },
      { ms: 110, ease: "OutCubic", to: { r: -14 } },
      { ms: 150, ease: "InOutSine", to: { r: 10 } },
      { ms: 140, ease: "OutCubic", to: { r: 0 } },
    ],
  });

  return {
    node: g,
    update(m, o = {}) {
      const visible = o.visible ?? m.phase === "confirming";
      const r = m.compact ? 21 : 13;
      const cx = m.compact ? 80 : 85, cy = m.compact ? 20 : 15;
      const s = scale.to(visible ? 1 : 0, m.now, m.animate);
      const rot = nudge.run(visible && m.animate, m.now).r;
      api.show(g, visible);
      if (!visible) return;
      const bw = m.compact ? 5 : 3;
      api.set(g, { transform: api.transform({ x: cx, y: cy, rotation: rot, scale: s, origin: [0, 0] }) });
      api.set(disc, { r: r - bw / 2, fill: m.urgent, stroke: m.solidBackground, "stroke-width": bw });
      api.set(mark, { y: r * 0.04, fill: m.solidBackground, "font-size": r * 1.25 });
    },
  };
}

/** MascotZzz: two z's drifting up and fading while offline. */
export function zzz(api, parent = api.root) {
  const g = api.el("g", { "font-family": "system-ui, sans-serif", "font-weight": 700, "dominant-baseline": "text-before-edge" }, parent);
  const zs = [15, 11].map((size) => {
    const node = api.el("text", { "font-size": size }, g);
    api.text(node, "z");
    return node;
  });
  const drift = api.track({ loop: true, from: { t: 0.3 }, steps: [{ ms: 3000, from: { t: 0 }, to: { t: 1 } }] });

  return {
    node: g,
    update(m, o = {}) {
      const visible = o.visible ?? (m.phase === "offline" && !m.compact);
      const originX = o.originX ?? 78, originY = o.originY ?? 22;
      const t = drift.run(visible && m.animate, m.now).t;
      api.show(g, visible);
      if (!visible) return;
      zs.forEach((node, index) => {
        const p = (t + index * 0.5) % 1;
        api.set(node, {
          x: originX + index * 7 + p * 6,
          y: originY - 16 - p * 14,
          fill: m.foreground,
          opacity: Math.sin(p * Math.PI) * 0.75,
        });
      });
    },
  };
}

export const parts = { soft, eyes, badge, zzz };
