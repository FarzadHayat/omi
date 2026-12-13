// Cat (omarchy/plugin/MascotCat.qml): a Cheshire-flavoured familiar. It gives you the
// slow blink (cat for "I trust you"), its slit pupils go round when you talk to it, its
// tail swishes faster while it thinks, it pounces on tasks, and when it is off it fades
// away until only the grin is left. While it talks, the grin opens with the voice.
// On the phone it also reacts to the user's voice while listening (m.hear): the pupils
// widen a little more and the ears prick up.

import { parts } from "./parts.js";
import { Color } from "./runtime.js";

const INK = new Color(0x17 / 255, 0x17 / 255, 0x1b / 255, 1);
const PUPIL = "#141418";
const WHITE = new Color(1, 1, 1, 1);

/** QML ell(): an ellipse as two arcs. */
function ell(cx, cy, rx, ry) {
  return `M${cx - rx},${cy} A${rx},${ry} 0 1,0 ${cx + rx},${cy} A${rx},${ry} 0 1,0 ${cx - rx},${cy} Z`;
}

/** QColor's HSL view: hue 0..1 (-1 when grey), saturation and lightness 0..1. */
function toHsl(c) {
  const max = Math.max(c.r, c.g, c.b), min = Math.min(c.r, c.g, c.b);
  const l = (max + min) / 2;
  if (max === min) return { h: -1, s: 0, l };
  const d = max - min;
  const s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
  let h;
  if (max === c.r) h = (c.g - c.b) / d + (c.g < c.b ? 6 : 0);
  else if (max === c.g) h = (c.b - c.r) / d + 2;
  else h = (c.r - c.g) / d + 4;
  return { h: h / 6, s, l };
}

/** Qt.hsla(). */
function hsla(h, s, l, a = 1) {
  if (s === 0) return new Color(l, l, l, a);
  const q = l < 0.5 ? l * (1 + s) : l + s - l * s;
  const p = 2 * l - q;
  const ch = (t) => {
    t = ((t % 1) + 1) % 1;
    if (t < 1 / 6) return p + (q - p) * 6 * t;
    if (t < 1 / 2) return q;
    if (t < 2 / 3) return p + (q - p) * (2 / 3 - t) * 6;
    return p;
  };
  return new Color(ch(h + 1 / 3), ch(h), ch(h - 1 / 3), a);
}

export default function look(api) {
  // --- timing (the QML animations and behaviors) ------------------------------------
  const fadeF = api.follow(undefined, { ms: 600, ease: "InOutSine" });
  const irisF = api.follow(undefined, { ms: 250, ease: "Linear" });
  const squintF = api.follow(undefined, { ms: 220, ease: "OutCubic" });
  const dilateF = api.follow(undefined, { ms: 260, ease: "OutCubic" });
  const pupilXF = api.follow(undefined, { ms: 140, ease: "OutCubic" });
  const pupilYF = api.follow(undefined, { ms: 140, ease: "OutCubic" });

  const slowBlink = api.track({
    loop: true, from: { v: 1 }, stopTo: { v: 1 },
    steps: [
      { ms: 4300 },
      { ms: 340, ease: "InOutSine", to: { v: 0.08 } },
      { ms: 460 },
      { ms: 680, ease: "InOutSine", to: { v: 1 } },
    ],
  });
  // The tail swish: QML restarts it (from where the tail is) when its pace changes.
  const tailSpec = (half) => ({
    loop: true, from: { t: 0 }, stopTo: { t: 0 },
    steps: [
      { ms: half, ease: "InOutSine", to: { t: -18 } },
      { ms: half, ease: "InOutSine", to: { t: 0 } },
    ],
  });
  const tails = { 450: api.track(tailSpec(450)), 1600: api.track(tailSpec(1600)) };
  let tailHalf = 1600;
  const whisk = api.track({
    loop: true, from: { w: 0 }, stopTo: { w: 0 },
    steps: [
      { ms: 2550 },
      { ms: 150, ease: "OutCubic", to: { w: -6 } },
      { ms: 150, ease: "InOutSine", to: { w: 5 } },
      { ms: 150, ease: "OutCubic", to: { w: 0 } },
    ],
  });
  const flick = api.track({
    loop: true, from: { f: 0 }, stopTo: { f: 0 },
    steps: [
      { ms: 3100 },
      { ms: 90, ease: "OutCubic", to: { f: 1 } },
      { ms: 380, ease: "OutBack", overshoot: 2.5, to: { f: 0 } },
      { ms: 2400 },
    ],
  });
  const pounce = api.track({
    loop: true, from: { x: 1, y: 1, lift: 0 }, stopTo: { x: 1, y: 1, lift: 0 },
    steps: [
      { ms: 450, ease: "InOutSine", to: { x: 1.05, y: 0.88 } },              // crouch
      { ms: 260, ease: "OutCubic", to: { x: 0.97, y: 1.06, lift: -10 } },    // leap
      { ms: 220, ease: "InCubic", to: { x: 1.03, y: 0.95, lift: 0 } },       // land
      { ms: 160, ease: "OutCubic", to: { x: 1, y: 1 } },
      { ms: 210 },
    ],
  });
  const cheshire = api.track({
    loop: true, from: { c: 0.85 },
    steps: [
      { ms: 1800, ease: "InOutSine", to: { c: 0.62 } },
      { ms: 1800, ease: "InOutSine", to: { c: 0.92 } },
    ],
  });

  // --- drawing, in the QML's paint order ----------------------------------------------
  const shadow = parts.soft(api);

  const cat = api.el("g");
  const coat = api.el("g", {}, cat);

  const tail = api.el("path", { fill: "none", "stroke-width": 7, "stroke-linecap": "round" }, coat);

  const bodyGrad = api.linear([], { gradientUnits: "userSpaceOnUse", x1: 0, y1: 71, x2: 0, y2: 97 });
  api.el("path", { d: ell(50, 84, 26, 13), fill: bodyGrad.url }, coat);
  const paws = api.el("path", { d: `${ell(42, 94, 6, 3.6)} ${ell(58, 94, 6, 3.6)}`, "fill-rule": "evenodd" }, coat);
  const toes = api.el("path", {
    d: "M40.5,92.6 L40.5,95.2 M43.5,92.6 L43.5,95.2 M56.5,92.6 L56.5,95.2 M59.5,92.6 L59.5,95.2",
    fill: "none", "stroke-width": 0.9, "stroke-linecap": "round",
  }, coat);

  const ears = [0, 1].map((index) => {
    const isRight = index === 1;
    const px = (x) => (isRight ? 100 - x : x);
    const tri = (bx, by, tx, ty, cx, cy) =>
      `M${px(bx)},${by}`
      + ` L${px(bx + (tx - bx) * 0.82)},${by + (ty - by) * 0.82}`
      + ` Q${px(tx)},${ty} ${px(tx + (cx - tx) * 0.14)},${ty + (cy - ty) * 0.14}`
      + ` L${px(cx)},${cy} Z`;
    const tipY = 10;
    const g = api.el("g", {}, coat);
    const outerGrad = api.linear([], { gradientUnits: "userSpaceOnUse", x1: px(22), y1: tipY, x2: px(32), y2: 42 });
    const innerGrad = api.linear([], { gradientUnits: "userSpaceOnUse", x1: px(25), y1: 18, x2: px(30), y2: 34 });
    api.el("path", { d: tri(18, 44, 22, tipY, 44, 30), fill: outerGrad.url, "fill-rule": "evenodd" }, g);
    api.el("path", { d: tri(23, 36, 25, 18, 37, 30), fill: innerGrad.url, "fill-rule": "evenodd" }, g);
    return {
      isRight, px, g, outerGrad, innerGrad,
      out: api.follow(undefined, { ms: 340, ease: "OutBack", overshoot: 1.8 }),
      up: api.follow(undefined, { ms: 300, ease: "OutCubic" }),
    };
  });

  const headGrad = api.radial([], { gradientUnits: "userSpaceOnUse", cx: 42, cy: 36, r: 46, fx: 42, fy: 36 });
  api.el("path", { d: ell(50, 50, 31, 25), fill: headGrad.url }, coat);
  // QML ShapePaths fill odd-even: where the two pads overlap, the fur shows through.
  const pads = api.el("path", { d: `${ell(44.5, 61, 6.5, 4.6)} ${ell(55.5, 61, 6.5, 4.6)}`, "fill-rule": "evenodd" }, coat);
  const stripes = api.el("path", {
    d: "M44,27 L46,33 M50,26 L50,33 M56,27 L54,33", fill: "none", "stroke-width": 2, "stroke-linecap": "round",
  }, coat);

  const eyes = [37, 63].map((ex) => {
    const cy = 46;
    const g = api.el("g", {}, coat);
    const lens = api.el("g", {}, g);
    const irisGrad = api.radial([], { gradientUnits: "userSpaceOnUse", cx: ex, cy: cy + 3, r: 10, fx: ex, fy: cy + 3 });
    api.el("path", {
      d: `M${ex - 8.5},${cy} Q${ex},${cy - 11.5} ${ex + 8.5},${cy} Q${ex},${cy + 11.5} ${ex - 8.5},${cy} Z`,
      fill: irisGrad.url, stroke: INK, "stroke-width": 1.1, "stroke-linejoin": "round",
    }, lens);
    const pupil = api.el("path", { fill: PUPIL }, lens);
    api.el("circle", { cx: ex - 2.6, cy: 42.6, r: 1.4, fill: "white", opacity: 0.9 }, lens);
    api.el("circle", { cx: ex + 2.6, cy: 49, r: 0.7, fill: "white", opacity: 0.5 }, lens);
    // The lid line that takes over as the eye closes: a content, curved-down smile.
    const lid = api.el("path", {
      d: `M${ex - 8.5},${cy} Q${ex},${cy + 3.5} ${ex + 8.5},${cy}`,
      fill: "none", stroke: INK, "stroke-width": 1.8, "stroke-linecap": "round",
    }, g);
    return { ex, cy, g, lens, irisGrad, pupil, lid };
  });

  // Happy closed eyes while it talks.
  const happy = api.el("path", {
    d: "M30,48 Q37,40 44,48 M56,48 Q63,40 70,48",
    fill: "none", stroke: INK, "stroke-width": 3, "stroke-linecap": "round",
  }, coat);

  // Nose and mouth.
  const nose = api.el("path", { d: "M46.6,55.6 Q50,54.6 53.4,55.6 Q51.2,59.8 50,59.8 Q48.8,59.8 46.6,55.6 Z" }, coat);
  const mouth = api.el("path", { "stroke-linecap": "round", "stroke-linejoin": "round" }, coat);
  const noseShine = api.el("rect", { x: 48.2, y: 55.4, width: 2.4, height: 1.3, rx: 0.65, fill: "white", opacity: 0.55 }, coat);

  // Whiskers, with a twitch now and then.
  const whiskers = [0, 1].map((index) => {
    const isRight = index === 1;
    const px = (x) => (isRight ? 100 - x : x);
    const node = api.el("path", {
      d: `M${px(36)},59 Q${px(25)},56.2 ${px(14)},55 M${px(36)},62 Q${px(25)},61.8 ${px(15)},63.5`,
      fill: "none", "stroke-width": 1, "stroke-linecap": "round",
    }, coat);
    return { isRight, px, node };
  });

  // What the Cheshire cat leaves behind: faint closed eyes and the grin.
  const ghostEyes = api.el("path", {
    d: "M30,46 Q37,50 44,46 M56,46 Q63,50 70,46", fill: "none", "stroke-width": 2.4, "stroke-linecap": "round",
  }, cat);
  const grin = api.el("g", {}, cat);
  const grinFill = api.el("path", { fill: "white", stroke: INK, "stroke-width": 1.6, "stroke-linejoin": "round" }, grin);
  const teeth = api.el("path", { fill: "none", stroke: api.alpha(INK, 0.55), "stroke-width": 0.9, "stroke-linecap": "butt" }, grin);
  const edge = (x, c) => { const t = (x - 33) / 34; return 60 + 2 * t * (1 - t) * (c - 60); };

  const badge = parts.badge(api);
  const zzz = parts.zzz(api);

  return {
    update(m) {
      const phase = m.phase;
      const off = phase === "offline";
      const live = m.animate;
      const now = m.now;

      // Colours: off, the cat sinks into the background (mixed, not faded, so parts
      // that overlap never show through each other).
      const fade = fadeF.to(off ? 0.84 : 0, now, m.animate);
      const bg = m.solidBackground;
      const sink = (c) => m.mix(c, bg, fade);
      const fur = sink(m.mix(m.foreground, bg, 0.54));
      const furHi = sink(m.mix(m.foreground, bg, 0.34));
      const furLo = sink(m.mix(m.foreground, bg, 0.7));
      const pink = sink(m.mix(m.urgent, WHITE, 0.45));
      const w = toHsl(m.warm);
      const catEye = hsla(
        w.h < 0 ? 0.2 : (w.h + 0.075) % 1,
        Math.max(0.55, w.s),
        Math.min(0.62, Math.max(0.5, w.l)),
      );
      const iris = irisF.to(phase === "listening" ? m.accent : phase === "confirming" ? m.urgent : catEye, now, m.animate);

      // Eyes: the slow blink in idle, the shared quick blink while it thinks or asks,
      // narrowed to hunt when it acts. Pupils open round when it listens.
      const slow = slowBlink.run(live && phase === "idle", now).v;
      const squint = squintF.to(phase === "acting" ? 0.6 : 1, now, m.animate);
      const eyeOpen = squint * (phase === "idle" ? slow
        : phase === "thinking" || phase === "confirming" ? m.blinkFactor : 1);
      const hear = phase === "listening" ? m.hear : 0;
      const dilate = dilateF.to(phase === "listening" ? 1 : 0, now, m.animate) + 0.35 * hear;
      const pupilFollows = m.animate && phase !== "thinking";
      const pupilX = pupilXF.to(m.gazeX * 3.4, now, pupilFollows);
      const pupilY = pupilYF.to(m.gazeY * 1.4, now, pupilFollows);

      const half = phase === "thinking" || phase === "acting" ? 450 : 1600;
      if (half !== tailHalf) {
        const was = tails[tailHalf];
        const next = tails[half];
        if (was.running) {
          next.values = { ...was.values };
          was.running = false;
          next.start(now);
        }
        tailHalf = half;
      }
      const tailA = tails[tailHalf].run(live && !off, now).t;
      const whiskA = whisk.run(live && !off, now).w;
      const flickA = flick.run(live && phase === "idle", now).f;
      const pop = pounce.run(live && phase === "acting", now);
      const grinGlow = cheshire.run(live && off, now).c;

      // Shadow on the floor: shrinks as the cat leaps.
      shadow.update({
        visible: !off, cx: 50, cy: 96.5, rx: 27 + pop.lift * 0.6, ry: 3.4,
        color: new Color(0, 0, 0, 1), strength: 0.3 + pop.lift * 0.015,
      });

      const breathe = phase === "idle" || off ? 1 + 0.018 * m.breath : 1;
      api.set(cat, {
        transform: api.transform({
          y: pop.lift - m.bodyLift,
          xScale: pop.x * breathe, yScale: pop.y * breathe, origin: [50, 95],
        }),
      });

      // Tail, behind the body; the tip lags a little as it swishes.
      api.set(tail, {
        d: `M72,88 C92,88 ${94 + tailA * 0.12},66 ${84 + tailA * 0.2},58`,
        stroke: furLo,
        transform: tailA ? `rotate(${Math.round(tailA * 1000) / 1000} 72 88)` : null,
      });

      bodyGrad.set([[0, m.mix(fur, furLo, 0.45)], [1, furLo]]);
      api.set(paws, { fill: furHi });
      api.set(toes, { stroke: furLo });

      // Ears: forward when listening, relaxed out when off, one turned back while it asks.
      for (const ear of ears) {
        let outT = 0;
        if (phase === "listening") outT = -9;
        else if (off) outT = 14;
        else if (phase === "confirming" && ear.isRight) outT = 28;
        const out = ear.out.to(outT, now, m.animate);
        const up = ear.up.to(phase === "listening" ? -2 : 0, now, m.animate) - 1.5 * hear;
        const turn = out + (ear.isRight ? 0 : flickA * 12);
        const angle = ear.isRight ? turn : -turn;
        const tf = [];
        if (up) tf.push(`translate(0 ${Math.round(up * 1000) / 1000})`);
        if (angle) tf.push(`rotate(${Math.round(angle * 1000) / 1000} ${ear.px(32)} 36)`);
        api.set(ear.g, { transform: tf.length ? tf.join(" ") : null });
        ear.outerGrad.set([[0, m.mix(fur, furLo, 0.4)], [1, fur]]);
        ear.innerGrad.set([[0, m.alpha(pink, 0.85)], [1, m.alpha(pink, 0.45)]]);
      }

      headGrad.set([[0, furHi], [0.75, fur], [1, m.mix(fur, furLo, 0.35)]]);
      api.set(pads, { fill: m.alpha(furHi, 0.55) });
      api.set(stripes, { stroke: furLo });

      // Almond eyes with slit pupils that follow the gaze.
      const eyesOn = !off && phase !== "speaking";
      const k = Math.min(0.62, 0.12 + 0.43 * dilate), s = 0.55;
      for (const eye of eyes) {
        api.show(eye.g, eyesOn);
        if (!eyesOn) continue;
        const rx = 1.7 + 2.4 * dilate;
        const dx = Math.max(-(7.6 - rx), Math.min(7.6 - rx, pupilX));
        const dy = pupilY;
        const want = 6.0 - 1.3 * Math.min(1, dilate);
        const room = 5.75 * (1 - Math.pow((Math.abs(dx) + rx * 0.6) / 8.5, 2)) - Math.abs(dy) - 0.3;
        const ry = Math.max(1.6, Math.min(want, room));
        const x = eye.ex + dx, y = eye.cy + dy;
        api.set(eye.lens, {
          transform: api.transform({ yScale: eyeOpen, origin: [eye.ex, eye.cy] }),
        });
        eye.irisGrad.set([[0, m.lighter(iris, 0.35)], [0.55, iris], [1, m.darker(iris, 0.3)]]);
        api.set(eye.pupil, {
          d: `M${x},${y - ry}`
            + ` C${x + k * rx},${y - ry} ${x + rx},${y - s * ry} ${x + rx},${y}`
            + ` C${x + rx},${y + s * ry} ${x + k * rx},${y + ry} ${x},${y + ry}`
            + ` C${x - k * rx},${y + ry} ${x - rx},${y + s * ry} ${x - rx},${y}`
            + ` C${x - rx},${y - s * ry} ${x - k * rx},${y - ry} ${x},${y - ry} Z`,
        });
        const lidOpacity = Math.max(0, Math.min(1, (0.45 - eyeOpen) / 0.3));
        api.show(eye.lid, lidOpacity > 0);
        api.set(eye.lid, { opacity: lidOpacity });
      }

      api.show(happy, phase === "speaking");

      api.set(nose, { fill: pink });
      const noMouth = off || phase === "speaking";
      api.show(mouth, !noMouth);
      if (!noMouth) {
        const listening = phase === "listening";
        api.set(mouth, {
          d: listening ? "M45,61 Q50,67.5 55,61 Q50,62.6 45,61 Z" : "M44,61 Q47,64.5 50,61 Q53,64.5 56,61",
          fill: listening ? INK : "none",
          stroke: listening ? "none" : INK,
          "stroke-width": listening ? 0 : 1.8,
        });
      }
      api.show(noseShine, !off);

      for (const wh of whiskers) {
        const a = wh.isRight ? -whiskA : whiskA;
        api.set(wh.node, {
          stroke: m.alpha(furHi, 0.9),
          transform: a ? `rotate(${Math.round(a * 1000) / 1000} ${wh.px(36)} 60.5)` : null,
        });
      }

      // The Cheshire remains, and the grin that talks: its lower lip follows the voice.
      api.show(ghostEyes, off);
      if (off) api.set(ghostEyes, { stroke: m.alpha(m.foreground, 0.35) });
      const grinOn = off || phase === "speaking";
      api.show(grin, grinOn);
      if (grinOn) {
        const open = phase === "speaking" ? 0.42 + 0.58 * m.speakPulse : 1;
        const yb = 69 + 8 * open;
        api.set(grin, { opacity: off ? grinGlow : 1 });
        api.set(grinFill, { d: `M33,60 Q50,${yb} 67,60 Q50,69 33,60 Z` });
        let d = "";
        for (const tx of [38.5, 44, 50, 56, 61.5]) d += ` M${tx},${edge(tx, 69)} L${tx},${edge(tx, yb)}`;
        api.set(teeth, { d: `${d} M35,61.4 Q50,${(69 + yb) / 2} 65,61.4` });
      }

      badge.update(m);
      zzz.update(m);
    },
  };
}
