// Terminal (omarchy/plugin/MascotTerminal.qml): a tiny retro CRT whose face glows in
// the theme's phosphor. It blinks a cursor while it listens, types its thoughts as
// dots, shows a progress bar while it works and asks Y/N before anything risky. Off,
// the picture collapses to a line. The voice bars follow the live level (speakPulse);
// while listening the eyes widen and the cursor glows brighter with the user's voice.

import { parts } from "./parts.js";

// Screen geometry (the non-compact branch).
const SX = 18, SY = 16, SW = 64, SH = 48;
const SCX = SX + SW / 2, SCY = SY + SH / 2;
const BARS = [7, 13, 9];
const WHITE = (a) => ({ stroke: "rgb(255,255,255)", "stroke-opacity": a });

export default function look(api) {
  const black = api.rgba(0, 0, 0, 1);

  const shadow = parts.soft(api);

  // Stand.
  const standGrad = api.linear([], { gradientUnits: "userSpaceOnUse", x1: 0, y1: 80, x2: 0, y2: 90 });
  api.el("path", { d: "M38,80 L62,80 L66.5,89 L33.5,89 Z", fill: standGrad.url });
  const baseGrad = api.linear([]);
  api.el("rect", { x: 26, y: 88, width: 48, height: 5, rx: 2.5, fill: baseGrad.url });

  // Casing (QML borders sit inside the rectangle: inset by half the width).
  const caseGrad = api.linear([]);
  api.el("rect", { x: 8, y: 7, width: 84, height: 75, rx: 13, fill: caseGrad.url });
  api.el("rect", { x: 9.5, y: 8.5, width: 81, height: 72, rx: 11.5, fill: "none", "stroke-width": 1, ...WHITE(0.35) });
  api.el("path", { d: "M17,9.3 H83", fill: "none", "stroke-width": 1.4, "stroke-linecap": "round", ...WHITE(0.55) });

  // Bezel and glass.
  const bezelGrad = api.linear([]);
  api.el("rect", { x: SX - 3, y: SY - 3, width: SW + 6, height: SH + 6, rx: 11, fill: bezelGrad.url });
  const glassGrad = api.radial([], {
    gradientUnits: "userSpaceOnUse", cx: SCX, cy: SCY - 2, r: SW * 0.62, fx: SCX, fy: SCY - 2,
  });
  api.el("rect", { x: SX, y: SY, width: SW, height: SH, rx: 9, fill: glassGrad.url });

  // The screen clips everything drawn on the glass (a plain rectangle, as in QML).
  const clipId = api.uid("clip");
  const clip = api.el("clipPath", { id: clipId }, api.defs);
  api.el("rect", { x: SX, y: SY, width: SW, height: SH }, clip);
  const glass = api.el("g", { "clip-path": `url(#${clipId})` });

  const glassGlow = parts.soft(api, glass);

  // The picture. Folds into a line when the set switches off.
  const face = api.el("g", {}, glass);
  const eyes = parts.eyes(api, face);

  const smile = api.el("g", {}, face);
  const smileGlow = parts.soft(api, smile);
  const smileLine = api.el("path", { d: "M44,48 Q50,52.4 56,48", fill: "none", "stroke-width": 2.4, "stroke-linecap": "round" }, smile);

  const cursor = api.el("g", {}, face);
  const cursorGlow = parts.soft(api, cursor);
  const cursorBlock = api.el("rect", { x: 47.5, y: 46, width: 5, height: 7, rx: 0.6 }, cursor);

  const dotsGroup = api.el("g", {}, face);
  const dotNodes = [0, 1, 2].map((index) => {
    const g = api.el("g", {}, dotsGroup);
    const glow = parts.soft(api, g);
    const dot = api.el("circle", { cx: 43 + index * 7, cy: 50, r: 1.9 }, g);
    return { g, glow, dot };
  });

  const voice = api.el("g", {}, face);
  const voiceGlow = parts.soft(api, voice);
  const barNodes = BARS.map(() => api.el("rect", { width: 2.75, rx: 1.375 }, voice));

  const work = api.el("g", {}, face);
  const workFrame = api.el("rect", { x: 31.65, y: 47.65, width: 36.7, height: 4.7, rx: 0.55, fill: "none", "stroke-width": 1.3 }, work);
  const workGlow = parts.soft(api, work);
  const workFill = api.el("rect", { x: 32.5, y: 48.5, height: 3 }, work);

  const ask = api.el("g", {}, face);
  const askGlow = parts.soft(api, ask);
  // QML draws the text at 17 px bold and scales it by 0.5 about its centre (48, 50.6).
  const yn = api.el("text", {
    x: 48, y: 50.6, "text-anchor": "middle", "dominant-baseline": "central",
    "font-family": "monospace", "font-weight": 700, "font-size": 8.5,
  }, ask);
  api.text(yn, "Y/N?");
  const askCaret = api.el("rect", { y: 46.8, width: 3.2, height: 7 }, ask);
  let ynHalf = 0;

  // offline: the collapsed picture, a line glowing on and off.
  const line = api.el("g", {}, glass);
  const lineGlow = parts.soft(api, line);
  const lineBar = api.el("rect", { x: SCX - 28, y: SCY - 0.8, width: 56, height: 1.6, rx: 0.8 }, line);

  // Refresh band rolling down the glass.
  const bandGrad = api.linear([]);
  const band = api.el("rect", { x: SX, width: SW, height: 12, fill: bandGrad.url }, glass);

  // Scanlines, spaced so they stay crisp at every size (rebuilt when the count changes).
  const scan = api.el("g", { fill: "black", opacity: 0.28 }, glass);
  let scanCount = -1;

  // Glare on the curved glass.
  api.el("path", { d: "M23,25 Q30,19.5 43,19", fill: "none", "stroke-width": 5, "stroke-linecap": "round", ...WHITE(0.12) }, glass);

  // Grille and power light.
  const grilleGrad = api.linear([]);
  for (let i = 0; i < 4; i++) api.el("rect", { x: 21 + i * 5.6, y: 72, width: 3.6, height: 3.4, rx: 1.2, fill: grilleGrad.url });
  const lampGlow = parts.soft(api);
  const lamp = api.el("circle", { cx: 79, cy: 73.5, r: 1.9, "stroke-width": 0.6 });

  const zzz = parts.zzz(api);

  // Time.
  const phosphorF = api.follow(undefined, { ms: 220, ease: "Linear" });
  const powerF = api.follow(undefined, { ms: 420, ease: "InOutCubic" });
  const crtT = api.track({
    loop: true, from: { v: 0 },
    steps: [
      { ms: 1500, ease: "InOutSine", from: { v: 0 }, to: { v: 1 } },
      { ms: 1500, ease: "InOutSine", from: { v: 1 }, to: { v: 0 } },
    ],
  });
  const rollT = api.track({
    loop: true, from: { v: 0 },
    steps: [{ ms: 2600, ease: "InOutSine", from: { v: 0 }, to: { v: 1 } }, { ms: 3200 }],
  });
  const dotsT = api.track({ loop: true, from: { v: 0 }, steps: [{ ms: 1200, from: { v: 0 }, to: { v: 1 } }] });
  const progT = api.track({
    loop: true, from: { v: 0 },
    steps: [{ ms: 1530, ease: "InOutSine", from: { v: 0 }, to: { v: 1 } }, { ms: 270 }],
  });
  const caretTimer = api.timer(500);
  let caret = true;
  let caretRunning = false;

  function rebuildScanlines(n) {
    scanCount = n;
    while (scan.firstChild) scan.firstChild.remove();
    const gap = SH / n;
    for (let i = 0; i < n; i++) {
      const ly = i * gap + gap * 0.3;
      const edge = Math.min(ly, SH - ly - 1);
      const inset = edge < 9 ? 9 - Math.sqrt(Math.max(0, 81 - (9 - edge) * (9 - edge))) : 0;
      api.el("rect", { x: SX + inset, y: SY + ly, width: SW - inset * 2, height: Math.min(1, gap * 0.42) }, scan);
    }
  }

  return {
    update(m) {
      const phase = m.phase;
      const off = phase === "offline";
      const now = m.now;

      // The set keeps the same light casing and dark glass on any theme.
      const hi = m.light ? m.solidBackground : m.foreground;
      const lo = m.light ? m.foreground : m.solidBackground;
      const tint = m.mix(hi, m.warm, 0.06);
      const shell = m.mix(tint, lo, 0.12);
      const shellLo = m.mix(tint, lo, 0.42);
      const bezel = m.mix(lo, hi, 0.26);
      const phosphor = phosphorF.to(phase === "confirming" ? m.urgent : m.accent, now, m.animate);
      const power = powerF.to(off ? 0 : 1, now, m.animate);

      const crt = crtT.run(m.animate && off, now).v;
      const roll = rollT.run(m.animate && !off, now).v;
      const dots = dotsT.run(m.animate && phase === "thinking", now).v;
      const prog = progT.run(m.animate && phase === "acting", now).v;
      const caretOn = m.animate && (phase === "listening" || phase === "confirming");
      if (caretOn !== caretRunning) { caretRunning = caretOn; caret = true; }
      if (caretTimer.tick(caretOn, now)) caret = !caret;

      shadow.update({ cx: 50, cy: 94, rx: 30, ry: 3.2, color: black, strength: 0.32 });
      standGrad.set([[0, m.darker(shellLo, 0.25)], [1, shellLo]]);
      baseGrad.set([[0, m.mix(shell, shellLo, 0.5)], [1, m.darker(shellLo, 0.12)]]);
      caseGrad.set([[0, shell], [1, shellLo]]);
      bezelGrad.set([[0, m.darker(bezel, 0.2)], [1, m.lighter(bezel, 0.08)]]);
      glassGrad.set([[0, m.mix(m.darker(lo, 0.42), phosphor, 0.12 * power)], [1, m.darker(lo, 0.62)]]);

      glassGlow.update({ cx: SCX, cy: SCY, rx: 30, ry: 22, color: phosphor, strength: 0.16 * power });

      // The picture.
      const faceOn = power > 0.02;
      api.show(face, faceOn);
      if (faceOn) {
        const xs = 0.3 + 0.7 * Math.min(1, power * 2.5);
        const ys = Math.max(0.03, power);
        api.set(face, {
          opacity: Math.min(1, power * 1.6),
          transform: api.transform({
            y: -m.bodyLift * 0.5,
            list: [`translate(${SCX} ${SCY}) scale(${xs} ${ys}) translate(${-SCX} ${-SCY})`],
          }),
        });
        // Listening: like omi.js, the eyes open a little wider with the user's voice.
        const hear = phase === "listening" ? m.hear : 0;
        eyes.update(m, {
          phase: off ? "idle" : phase, leftX: 41, rightX: 59, cy: 36, w: 5.5, h: 11 * (1 + 0.12 * hear),
          color: phosphor, catchlight: false, rangeX: 6, rangeY: 5,
        });

        api.show(smile, phase === "idle");
        if (phase === "idle") {
          smileGlow.update({ cx: 50, cy: 49.5, rx: 9, ry: 4.5, color: phosphor, strength: 0.3 });
          api.set(smileLine, { stroke: phosphor });
        }

        api.show(cursor, phase === "listening");
        if (phase === "listening") {
          api.set(cursor, { opacity: caret ? 1 : 0 });
          cursorGlow.update({ cx: 50, cy: 49.5, rx: 6, ry: 6, color: phosphor, strength: 0.35 + 0.35 * hear });
          api.set(cursorBlock, { fill: phosphor });
        }

        api.show(dotsGroup, phase === "thinking");
        if (phase === "thinking") {
          dotNodes.forEach(({ g, glow, dot }, index) => {
            const p = (((dots - index / 6 + 1) % 1) + 1) % 1;
            const lit = p < 0.3 ? Math.sin((p / 0.3) * Math.PI / 2)
              : p < 0.6 ? Math.cos(((p - 0.3) / 0.3) * Math.PI / 2) : 0;
            api.set(g, { opacity: 0.2 + 0.8 * lit, transform: api.transform({ y: -1.2 * lit }) });
            glow.update({ cx: 43 + index * 7, cy: 50, rx: 4.2, color: phosphor, strength: 0.4 });
            api.set(dot, { fill: phosphor });
          });
        }

        api.show(voice, phase === "speaking");
        if (phase === "speaking") {
          voiceGlow.update({ cx: 50, cy: 50, rx: 9, ry: 6, color: phosphor, strength: 0.3 });
          barNodes.forEach((node, index) => {
            const k = index === 1 ? m.speakPulse : 1.3 - m.speakPulse;
            const h = BARS[index] * 0.6 * (0.35 + 0.95 * k);
            api.set(node, { x: 50 + (index - 1) * 4.4 - 1.375, y: 50 - h / 2, height: h, fill: phosphor });
          });
        }

        api.show(work, phase === "acting");
        if (phase === "acting") {
          api.set(workFrame, { stroke: phosphor });
          workGlow.update({
            cx: 32.5 + 35 * prog, cy: 50, rx: 5, ry: 4, color: phosphor,
            strength: 0.5 * Math.sin(Math.min(1, prog / 0.98) * Math.PI),
          });
          api.set(workFill, { width: 35 * prog, fill: phosphor });
        }

        api.show(ask, phase === "confirming");
        if (phase === "confirming") {
          askGlow.update({ cx: 50, cy: 50.5, rx: 14, ry: 5.5, color: phosphor, strength: 0.3 });
          api.set(yn, { fill: phosphor });
          if (!ynHalf) {
            let len = 0;
            try { len = yn.getComputedTextLength(); } catch { /* not laid out yet */ }
            if (len > 0) ynHalf = len / 2;
          }
          const half = ynHalf || 4 * 0.6 * 8.5 / 2;
          api.set(askCaret, { x: 48 + half + 0.8, fill: phosphor, opacity: caret ? 1 : 0 });
        }
      }

      const lineOn = off && power < 0.5;
      api.show(line, lineOn);
      if (lineOn) {
        api.set(line, {
          opacity: 0.15 + 0.45 * crt,
          transform: api.transform({ xScale: 0.3 + 0.7 * crt, origin: [SCX, SCY] }),
        });
        lineGlow.update({ cx: SCX, cy: SCY, rx: 30, ry: 4, color: hi, strength: 0.5 });
        api.set(lineBar, { fill: hi });
      }

      api.show(band, !off);
      if (!off) {
        api.set(band, { y: SY - 12 + (SH + 12) * roll });
        bandGrad.set([[0, m.alpha(phosphor, 0)], [0.75, m.alpha(phosphor, 0.07)], [1, m.alpha(phosphor, 0)]]);
      }

      const n = Math.round(SH / Math.max(2.4, 260 / Math.max(1, m.size)));
      if (n !== scanCount) rebuildScanlines(n);

      grilleGrad.set([[0, m.darker(shellLo, 0.3)], [1, m.mix(shellLo, shell, 0.3)]]);
      lampGlow.update({ cx: 79, cy: 73.5, rx: 6, color: phosphor, strength: 0.55 * power });
      api.set(lamp, {
        fill: m.mix(m.darker(shellLo, 0.3), m.lighter(phosphor, 0.15), power),
        stroke: m.darker(shellLo, 0.35),
      });

      zzz.update(m, { originX: 80, originY: 18 });
    },
  };
}
