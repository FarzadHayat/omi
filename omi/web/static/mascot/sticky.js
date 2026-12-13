// Sticky (omarchy/plugin/MascotSticky.qml): the eager desktop helper, a sticky note
// with very expressive eyebrows. It hops to get your attention, scribbles notes while
// it thinks, shakes with excitement while it works, and folds over, dim and drooping,
// when it is off. The talking oval follows the live voice level (m.speakPulse), and on
// the phone the brows lift and the eager D opens a little with the user's voice (m.hear).

import { parts } from "./parts.js";

// Eyebrows per phase: [left angle, right angle, left lift, right lift].
const BROWS = {
  idle: [0, 0, 0, 0], listening: [-8, 8, -5, -5], thinking: [0, 12, -6, 1], speaking: [-5, 5, -3, -3],
  acting: [16, -16, 2, 2], confirming: [4, -14, 0, -7], offline: [0, 0, 3, 3],
};

const NOTE_SHADOW = "M16,18 H88 V74 L74,90 H16 Z";
const BLACK = (a) => `rgba(0,0,0,${a})`;

// A wavy line of humps from x = 26, drawn up to `t` of the way (the reveal takes the
// first 60% of the loop, like a pen moving left to right).
function scribblePath(y, humps, t) {
  let reveal = Math.min(1, t / 0.6);
  reveal = reveal < 0.5 ? 2 * reveal * reveal : 1 - Math.pow(-2 * reveal + 2, 2) / 2;
  const drawn = reveal * humps;
  let d = `M26,${y}`;
  for (let i = 0; i < humps && i < drawn; i++) {
    const f = Math.min(1, drawn - i);
    const x0 = 26 + 8 * i, cx = x0 + 4, cy = y + (i % 2 === 0 ? -5 : 5), x1 = x0 + 8;
    const ax = x0 + (cx - x0) * f, ay = y + (cy - y) * f;
    const bx = cx + (x1 - cx) * f, by = cy + (y - cy) * f;
    const r = (v) => Math.round(v * 1000) / 1000;
    d += ` Q${r(ax)},${r(ay)} ${r(ax + (bx - ax) * f)},${r(ay + (by - ay) * f)}`;
  }
  return d;
}

// The scribble fades out just before the loop starts the line over.
const scribbleFade = (t) => (t > 0.88 ? (1 - t) / 0.12 : 1);

export default function look(api) {
  const userSpace = (x1, y1, x2, y2) => ({ gradientUnits: "userSpaceOnUse", x1, y1, x2, y2 });

  const paperF = api.follow(undefined, { ms: 450, ease: "InOutSine" });
  const brow = () => api.follow(undefined, { ms: 260, ease: "OutBack", overshoot: 2 });
  const browLA = brow(), browRA = brow(), browLY = brow(), browRY = brow();
  const droopF = api.follow(undefined, { ms: 600, ease: "OutBack", overshoot: 1.3 });

  // The idle hop: one Sequential of Parallels whose halves ease differently, so it
  // runs as two tracks with the same cycle (4200 + 240 + 220 + 320 ms).
  const hopY = api.track({
    loop: true, from: { v: 0 }, stopTo: { v: 0 },
    steps: [
      { ms: 4200 },
      { ms: 240, ease: "OutQuad", to: { v: -6 } },
      { ms: 220, ease: "InQuad", to: { v: 0 } },
      { ms: 320 },
    ],
  });
  const hopRot = api.track({
    loop: true, from: { v: 0 }, stopTo: { v: 0 },
    steps: [
      { ms: 4200 },
      { ms: 240, ease: "OutQuad", to: { v: -3 } },
      { ms: 220, ease: "InOutSine", to: { v: 1 } },
      { ms: 320, ease: "OutBack", to: { v: 0 } },
    ],
  });
  const shake = api.track({
    loop: true, from: { v: 0 }, stopTo: { v: 0 },
    steps: [
      { ms: 280, ease: "InOutSine", from: { v: -3 }, to: { v: 3 } },
      { ms: 280, ease: "InOutSine", from: { v: 3 }, to: { v: -3 } },
    ],
  });
  const browBob = api.track({
    loop: true, from: { v: 0 }, stopTo: { v: 0 },
    steps: [
      { ms: 320, ease: "InOutSine", to: { v: -2.5 } },
      { ms: 320, ease: "InOutSine", to: { v: 0 } },
    ],
  });
  // NumberAnimation on scribble: no onStopped, so it holds where it stopped.
  const scribble = api.track({ loop: true, from: { v: 0 }, steps: [{ ms: 1600, from: { v: 0 }, to: { v: 1 } }] });

  // Mouth fade-in: each phase's mouth eases toward 1 (the previous one drops at once).
  const mouthFade = api.track({ from: { v: 1 }, steps: [{ ms: 180, ease: "OutCubic", from: { v: 0 }, to: { v: 1 } }] });
  let mouth = null;

  const floater = api.el("g");
  const note = api.el("g", { transform: api.transform({ rotation: -3 }) }, floater);

  // Soft drop shadow, a few stacked edges instead of a blur. It spreads as the note hops.
  const shadow = api.el("g", {}, note);
  const shadowOuter = api.el("path", {
    d: NOTE_SHADOW, fill: "none", stroke: "rgb(0,0,0)", "stroke-width": 7, "stroke-linejoin": "round",
  }, shadow);
  const shadowInner = api.el("path", {
    d: NOTE_SHADOW, fill: "rgb(0,0,0)", stroke: "rgb(0,0,0)", "stroke-width": 3.5, "stroke-linejoin": "round",
  }, shadow);

  // Paper, glue strip, the shadow under the curled corner, and the curl.
  const paperGrad = api.linear([], userSpace(13, 13, 35, 87));
  api.el("path", { d: "M13,13 H87 V71 L71,87 H13 Z", fill: paperGrad.url }, note);
  const glueGrad = api.linear([], userSpace(0, 13, 0, 24));
  api.el("path", { d: "M13,13 H87 V24 H13 Z", fill: glueGrad.url }, note);
  const curlShadow = api.el("path", { d: "M87,71 L71,87 Q73.5,76.5 87,71 Z" }, note);
  const curlGrad = api.linear([], userSpace(79, 79, 74, 74));
  api.el("path", { d: "M87,71 L71,87 Q72,74 87,71 Z", fill: curlGrad.url }, note);

  // Eyebrows: the signature. Each is a little arc that tilts and lifts per phase.
  const browGroup = api.el("g", {}, note);
  const browNodes = [37, 63].map((bx) => api.el("path", {
    d: `M${bx - 7},35 Q${bx},30 ${bx + 7},35`, fill: "none", "stroke-width": 3.4, "stroke-linecap": "round",
  }, browGroup));

  const eyes = parts.eyes(api, note);

  // Mouths, one per phase.
  const mouths = api.el("g", {}, note);
  const line = (d, width) => api.el("path", { d, fill: "none", "stroke-width": width, "stroke-linecap": "round" }, mouths);
  const idleMouth = line("M43,58 Q50,64 57,58", 3);
  const actingMouth = line("M44,59 Q50,62 56,59", 3);
  const offlineMouth = line("M45,60 Q50,58 55,60", 2.5);
  const thinkingMouth = line("M46,58 L54,57", 3);
  // Listening: an open, eager D with a tongue.
  const listenMouth = api.el("g", {}, mouths);
  const listenD = api.el("path", { d: "M42,56 Q50,68 58,56 Z" }, listenMouth);
  const tongue = api.el("path", { d: "M46,60.6 Q50,58.6 54,60.6 Q50,63.4 46,60.6 Z" }, listenMouth);
  // Thinking: two lines of notes being scribbled, over and over.
  const scribbleNodes = [0, 1].map(() => api.el("path", {
    fill: "none", "stroke-width": 2, "stroke-linecap": "round", "stroke-linejoin": "round",
  }, mouths));
  // Speaking: a talking oval. Confirming: a small "o".
  const talk = api.el("rect", { x: 45, width: 10 }, mouths);
  const oh = api.el("rect", { x: 47, y: 56.5, width: 6, height: 7, rx: 3 }, mouths);

  const badge = parts.badge(api);
  const zzz = parts.zzz(api);

  return {
    update(m) {
      const phase = m.phase;
      const off = phase === "offline";
      const live = m.animate && !m.compact;

      // Paper takes the theme's yellow; off, it fades toward the background.
      const paper = paperF.to(off ? m.mix(m.warm, m.solidBackground, 0.62) : m.warm, m.now, m.animate);
      const paperHi = m.lighter(paper, 0.28);
      const paperLo = m.darker(paper, 0.22);
      // Ink stays legible on any paper: near-black on bright paper, pale on dim paper.
      const ink = m.luminance(paper) > 0.32 ? m.darker(paper, 0.84) : m.lighter(paper, 0.6);

      const b = BROWS[phase] || BROWS.idle;
      const la = browLA.to(b[0], m.now, m.animate), ra = browRA.to(b[1], m.now, m.animate);
      const ly = browLY.to(b[2], m.now, m.animate), ry = browRY.to(b[3], m.now, m.animate);
      const droop = droopF.to(off ? 1 : 0, m.now, m.animate);

      const idleHop = live && phase === "idle";
      const hy = hopY.run(idleHop, m.now).v;
      const hr = hopRot.run(idleHop, m.now).v;
      const sh = shake.run(live && phase === "acting", m.now).v;
      const bob = browBob.run(live && phase === "speaking", m.now).v;
      const scr = scribble.run(live && phase === "thinking", m.now).v;
      const scribbleA = live ? scr : 0.7;
      const scribbleB = live ? (scr + 0.6875) % 1 : 0.7;

      if (phase !== mouth) {
        const first = mouth === null;  // QML starts on its phase's mouth, already shown
        mouth = phase;
        if (m.animate && !first) mouthFade.restart(m.now);
        else mouthFade.stop();
      }
      const mouthIn = m.animate ? mouthFade.sample(m.now).v : 1;
      const mouthIs = (p) => (mouth === p ? mouthIn : 0);

      // Listening on the phone: the brows lift and the D opens with the user's voice.
      const hear = phase === "listening" ? m.hear : 0;

      api.set(floater, {
        transform: api.transform({ y: hy + 4 * droop - m.bodyLift, rotation: hr + sh + 5 * droop }),
      });

      const so = Math.max(0, 1 + hy * 0.06);
      api.set(shadow, { transform: api.transform({ x: -hy * 0.25, y: -hy * 0.5 }) });
      api.set(shadowOuter, { stroke: BLACK(0.06 * so) });
      api.set(shadowInner, { fill: BLACK(0.16 * so), stroke: BLACK(0.08 * so) });

      paperGrad.set([[0, paperHi], [0.55, paper], [1, m.mix(paper, paperLo, 0.35)]]);
      glueGrad.set([[0, m.alpha(paperLo, 0.3)], [0.8, m.alpha(paperLo, 0.2)], [1, m.alpha(paperLo, 0)]]);
      api.set(curlShadow, { fill: m.alpha(paperLo, 0.4) });
      curlGrad.set([[0, m.mix(paper, paperHi, 0.3)], [1, m.lighter(paperHi, 0.2)]]);

      api.set(browGroup, { transform: api.transform({ y: bob - 2 * hear }) });
      [[37, la, ly], [63, ra, ry]].forEach(([bx, angle, lift], index) => {
        api.set(browNodes[index], {
          stroke: ink,
          transform: api.transform({ y: lift, list: [angle ? `rotate(${Math.round(angle * 1000) / 1000} ${bx} 33)` : null] }),
        });
      });

      eyes.update(m, { leftX: 37, rightX: 63, cy: 45, w: 7, h: 11, color: ink, glow: false });

      const strokeMouth = (node, p) => {
        const a = mouthIs(p);
        api.show(node, a > 0);
        if (a > 0) api.set(node, { stroke: m.alpha(ink, a) });
      };
      strokeMouth(idleMouth, "idle");
      strokeMouth(actingMouth, "acting");
      strokeMouth(offlineMouth, "offline");
      strokeMouth(thinkingMouth, "thinking");

      const la2 = mouthIs("listening");
      api.show(listenMouth, la2 > 0);
      if (la2 > 0) {
        api.set(listenMouth, { transform: hear > 0 ? api.transform({ yScale: 1 + 0.3 * hear, origin: [50, 56] }) : null });
        api.set(listenD, { fill: m.alpha(ink, la2) });
        api.set(tongue, { fill: m.alpha(m.mix(ink, m.urgent, 0.55), la2) });
      }

      const ta = mouthIs("thinking");
      [[70, 5, scribbleA], [78, 3, scribbleB]].forEach(([y, humps, t], index) => {
        const node = scribbleNodes[index];
        const a = 0.55 * ta * scribbleFade(t);
        api.show(node, a > 0);
        if (a > 0) api.set(node, { d: scribblePath(y, humps, t), stroke: m.alpha(ink, a) });
      });

      const sa = mouthIs("speaking");
      api.show(talk, sa > 0);
      if (sa > 0) {
        const r = 4.5 * (0.3 + 0.8 * m.speakPulse);
        api.set(talk, { y: 59 - r, height: r * 2, rx: Math.min(5, r), fill: ink, opacity: sa });
      }
      const ca = mouthIs("confirming");
      api.show(oh, ca > 0);
      if (ca > 0) api.set(oh, { fill: ink, opacity: ca });

      badge.update(m);
      zzz.update(m);
    },
  };
}
