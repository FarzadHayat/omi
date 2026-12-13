// Owl (omarchy/plugin/MascotOwl.qml): a little owl familiar. Its ear tufts perk up when
// you speak, it tilts its head right round while thinking, flaps its wings while it
// works, gives you a sideways look before anything risky, and tucks in to sleep on its
// perch when it is off. The beak drops with the voice (the live level while speaking).
// On the phone the tufts also lift a little more with the user's voice while listening
// (m.hear), and under reduced motion thinking holds a still, tilted ponder.

import { parts } from "./parts.js";

const f = (v) => Math.round(v * 100) / 100;
const f3 = (v) => Math.round(v * 1000) / 1000;
const INK = { r: 0.07, g: 0.07, b: 0.08, a: 1 };
const SIDES = [-1, 1];

// A rounded blob through four cubic quarters: k 0.55 is an ellipse, higher is squarer.
// `drop` lowers the widest point (an egg, wider below).
function blob(cx, cy, rx, ry, k, drop = 0) {
  const kx = rx * k, ky = ry * k, my = cy + drop;
  return `M${f(cx)},${f(cy - ry)}`
    + ` C${f(cx + kx)},${f(cy - ry)} ${f(cx + rx)},${f(my - ky)} ${f(cx + rx)},${f(my)}`
    + ` C${f(cx + rx)},${f(my + ky)} ${f(cx + kx)},${f(cy + ry)} ${f(cx)},${f(cy + ry)}`
    + ` C${f(cx - kx)},${f(cy + ry)} ${f(cx - rx)},${f(my + ky)} ${f(cx - rx)},${f(my)}`
    + ` C${f(cx - rx)},${f(my - ky)} ${f(cx - kx)},${f(cy - ry)} ${f(cx)},${f(cy - ry)} Z`;
}

const user = (attrs) => ({ gradientUnits: "userSpaceOnUse", ...attrs });

export default function look(api) {
  const ink = api.rgba(INK.r, INK.g, INK.b, 1);
  const black = api.rgba(0, 0, 0, 1);
  const white = "rgb(255,255,255)";

  // QML Behaviors.
  const sleepF = api.follow(undefined, { ms: 650, ease: "InOutSine" });
  const irisF = api.follow(undefined, { ms: 220, ease: "Linear" });
  const tiltF = api.follow(undefined, { ms: 420, ease: "OutBack", overshoot: 1.4 });
  const perkF = api.follow(undefined, { ms: 320, ease: "OutBack", overshoot: 2 });
  const eyeScaleF = api.follow(undefined, { ms: 220, ease: "OutBack" });
  const bigEyeF = api.follow(undefined, { ms: 260, ease: "OutBack", overshoot: 2 });
  const lidBaseF = api.follow(undefined, { ms: 260, ease: "InOutCubic" });
  const lowLidF = api.follow(undefined, { ms: 200, ease: "OutCubic" });
  const lidTiltF = api.follow(undefined, { ms: 200, ease: "OutCubic" });
  const hearF = api.follow(0, { ms: 90, ease: "OutCubic" });

  // QML SequentialAnimations, with their onStopped settles.
  const ponder = api.track({
    loop: true, from: { v: 0 },
    steps: [
      { ms: 750, ease: "InOutSine", to: { v: -16 } },
      { ms: 450 },
      { ms: 660, ease: "InOutSine", to: { v: 12 } },
      { ms: 540 },
      { ms: 600, ease: "InOutSine", to: { v: 0 } },
    ],
  });
  const settleTilt = api.track({ from: { v: 0 }, steps: [{ ms: 300, ease: "OutCubic", to: { v: 0 } }] });
  const flap = api.track({
    loop: true, from: { v: 0 },
    steps: [
      { ms: 220, ease: "InOutSine", to: { v: 1 } },
      { ms: 220, ease: "InOutSine", to: { v: 0 } },
    ],
  });
  const settleWing = api.track({ from: { v: 0 }, steps: [{ ms: 200, ease: "OutCubic", to: { v: 0 } }] });
  const twitchT = api.track({
    loop: true, from: { v: 0 }, stopTo: { v: 0 },
    steps: [
      { ms: 3900 },
      { ms: 90, ease: "OutCubic", to: { v: 1 } },
      { ms: 110, ease: "InOutSine", to: { v: 0.2 } },
      { ms: 90, ease: "InOutSine", to: { v: 0.8 } },
      { ms: 260, ease: "OutCubic", to: { v: 0 } },
    ],
  });

  // A looping track whose onStopped eases the value home (settle) instead of snapping.
  function settling(loopTrack, settle, running, now, animate) {
    if (!running && loopTrack.running) {
      loopTrack.stop();
      settle.values.v = loopTrack.values.v;
      if (animate) settle.restart(now);
      else settle.values.v = 0;
    }
    if (running) {
      if (!loopTrack.running) loopTrack.values.v = settle.running ? settle.sample(now).v : settle.values.v;
      settle.running = false;
      return loopTrack.run(true, now).v;
    }
    if (settle.running) return settle.sample(now).v;
    return settle.values.v;
  }

  // --- the art, in QML declaration order ------------------------------------------
  const shadow = parts.soft(api);

  const owlBody = api.el("g");
  const glow = parts.soft(api, owlBody);

  const talons = api.el("path", {
    d: "M41,89.5 L38.5,94.5 M44,90.5 L44,95.5 M47,89.5 L49.5,94.5 M53,89.5 L50.5,94.5 M56,90.5 L56,95.5 M59,89.5 L61.5,94.5",
    fill: "none", "stroke-width": 2.4, "stroke-linecap": "round",
  }, owlBody);

  const wingGrad = api.linear([], user({ x1: 0, y1: 50, x2: 0, y2: 88 }));
  const wings = SIDES.map((side) => {
    const wx = 50 + side * 24;
    const hinge = api.el("g", {}, owlBody);
    const shape = api.el("g", { transform: `rotate(${-side * 14} ${wx} 68)` }, hinge);
    api.el("path", { d: blob(wx, 68, 9, 19, 0.55, 3), fill: wingGrad.url }, shape);
    const feathers = api.el("path", {
      d: `M${wx - 4.5},76 Q${wx},79 ${wx + 4.5},76 M${wx - 3.5},81 Q${wx},84 ${wx + 3.5},81`,
      fill: "none", "stroke-width": 1.1, "stroke-linecap": "round",
    }, shape);
    return { side, hinge, feathers };
  });

  const bodyGrad = api.radial([], user({ cx: 44.8, cy: 58, r: 40, fx: 44.8, fy: 58 }));
  api.el("path", { d: blob(50, 68, 26, 24, 0.56, 2), fill: bodyGrad.url }, owlBody);

  const bellyGrad = api.linear([], user({ x1: 0, y1: 59, x2: 0, y2: 89 }));
  api.el("path", { d: blob(50, 74.5, 15, 15, 0.56, 1), fill: bellyGrad.url }, owlBody);
  const scallops = api.el("path", {
    d: "M43,68 Q46,71.6 49,68 M51,68 Q54,71.6 57,68 M47,75 Q50,78.6 53,75 M43,81 Q46,84.6 49,81 M51,81 Q54,84.6 57,81",
    fill: "none", "stroke-width": 1.4, "stroke-linecap": "round",
  }, owlBody);

  // Head: tilts from the neck.
  const head = api.el("g", {}, owlBody);
  const tuftGrad = api.linear([], user({ x1: 0, y1: 7, x2: 0, y2: 28 }));
  const tufts = SIDES.map((s) => api.el("path", {
    d: `M${50 + s * 28},30 Q${50 + s * 32.5},18 ${50 + s * 30},7 Q${50 + s * 20},12 ${50 + s * 11},20 Z`,
    fill: tuftGrad.url,
  }, head));

  const headGrad = api.radial([], user({ cx: 44, cy: 27, r: 44, fx: 44, fy: 27 }));
  api.el("path", { d: blob(50, 40, 30, 25, 0.6, 1.5), fill: headGrad.url }, head);
  const brow = api.el("path", {
    d: "M33,19.5 Q50,13 67,19.5", fill: "none", stroke: white, "stroke-width": 1.5, "stroke-linecap": "round",
  }, head);

  const discs = [36, 64].map((dx) => {
    const grad = api.radial([], user({ cx: dx, cy: 40, r: 14, fx: dx, fy: 40 }));
    const node = api.el("circle", { cx: dx, cy: 40, r: 14, fill: grad.url, "stroke-width": 0.9 }, head);
    return { grad, node };
  });

  const eyes = [36, 64].map((ex, index) => {
    const g = api.el("g", {}, head);
    const shade = parts.soft(api, g);
    const irisGrad = api.radial([], user({ cx: ex, cy: 41, fx: ex, fy: 41 }));
    const iris = api.el("circle", { cx: ex, cy: 40, fill: irisGrad.url, "stroke-width": 0.8 }, g);
    const pupilG = api.el("g", {}, g);
    const pupil = api.el("circle", { cx: ex, cy: 40 }, pupilG);
    const spark = api.el("circle", { cy: 37.6, cx: ex - 2.2, fill: white, opacity: 0.92 }, pupilG);
    api.el("circle", { cx: ex + 2.1, cy: 42.4, r: 0.75, fill: white, opacity: 0.55 }, pupilG);
    const lid = api.el("path", {}, g);
    const lidLine = api.el("path", { fill: "none", "stroke-width": 1, "stroke-linecap": "round" }, g);
    const lowLid = api.el("path", {}, g);
    const asleep = api.el("path", {
      d: `M${ex - 8},41 Q${ex},47 ${ex + 8},41`, fill: "none", "stroke-width": 2.6, "stroke-linecap": "round",
    }, g);
    return {
      ex, index, g, shade, irisGrad, iris, pupilG, pupil, spark, lid, lidLine, lowLid, asleep,
      px: api.follow(undefined, { ms: 140, ease: "OutCubic" }),
      py: api.follow(undefined, { ms: 140, ease: "OutCubic" }),
    };
  });

  // Beak: the lower half drops with the voice.
  const mouth = api.el("rect", { x: 47, y: 49.6, width: 6 }, head);
  const lowerBeak = api.el("path", { d: "M46.4,50.6 Q50,49.6 53.6,50.6 Q52.3,54.6 50,57 Q47.7,54.6 46.4,50.6 Z" }, head);
  const beakGrad = api.linear([], user({ x1: 0, y1: 46, x2: 0, y2: 55.6 }));
  api.el("path", { d: "M45.2,47 Q50,45.4 54.8,47 Q53.4,51.6 50,55.6 Q46.6,51.6 45.2,47 Z", fill: beakGrad.url }, head);
  const beakShine = api.el("path", {
    d: "M48.4,47.6 Q49.4,50.4 49.9,52.6", fill: "none", stroke: white, "stroke-width": 0.9, "stroke-linecap": "round",
  }, head);

  const badge = parts.badge(api);
  const zzz = parts.zzz(api);

  return {
    update(m) {
      const phase = m.phase, off = phase === "offline", now = m.now, anim = m.animate;
      const hi = m.light ? m.solidBackground : m.foreground;
      const lo = m.light ? m.foreground : m.solidBackground;

      const sleep = sleepF.to(off ? 1 : 0, now, anim);
      const tone = (c) => m.mix(c, m.solidBackground, sleep * 0.45);
      const owl = tone(m.mix(m.warm, lo, 0.5));
      const owlHi = tone(m.mix(m.warm, hi, 0.3));
      const owlLo = tone(m.mix(m.warm, lo, 0.64));
      const belly = tone(m.mix(m.warm, hi, 0.72));
      const disc = tone(m.mix(hi, m.warm, 0.14));
      const beak = tone(m.mix(m.warm, black, 0.3));
      const irisBase = irisF.to(
        phase === "listening" ? m.accent : phase === "confirming" ? m.urgent : m.lighter(m.warm, 0.2), now, anim);
      const iris = tone(irisBase);

      // Reduced motion has no ponder, so thinking holds a still tilt and an upward glance.
      const stillPonder = !anim && phase === "thinking";
      const tilt = tiltF.to(
        phase === "confirming" ? 16 : off ? -4 : phase === "thinking" ? (stillPonder ? -12 : 0) : m.gazeX * 5, now, anim);
      const thinkTilt = settling(ponder, settleTilt, anim && phase === "thinking", now, anim);
      const hear = hearF.to(phase === "listening" ? m.hear : 0, now, anim);
      const perk = perkF.to(phase === "listening" ? 1 : 0, now, anim) + 0.35 * hear;
      const twitch = twitchT.run(anim && phase === "idle", now).v;
      const wing = settling(flap, settleWing, anim && phase === "acting", now, anim);
      const eyeScale = eyeScaleF.to(phase === "listening" ? 1.1 : 1, now, anim);
      const bigEye = bigEyeF.to(phase === "confirming" ? 1.15 : 1, now, anim);
      const lidBase = lidBaseF.to(off ? 1 : phase === "acting" ? 0.5 : 0, now, anim);
      const lowLid = lowLidF.to(phase === "speaking" ? 0.34 : 0, now, anim);
      const lidTilt = lidTiltF.to(phase === "acting" ? 12 : 0, now, anim);
      const blinkLid = phase === "idle" || phase === "thinking" ? (1 - m.blinkFactor) / 0.92 : 0;
      const beakOpen = phase === "speaking" ? Math.max(0, (m.speakPulse - 0.25) / 0.75) * 4.4 : 0;
      const gazeX = stillPonder ? -0.6 : m.gazeX, gazeY = stillPonder ? -0.55 : m.gazeY;

      shadow.update({ cx: 50, cy: 95, rx: 24 - m.bodyLift * 0.5, ry: 3.6, color: black, strength: 0.34 - m.bodyLift * 0.015 });

      const sx = 1 + 0.012 * m.breath, sy = 1 + 0.02 * m.breath;
      api.set(owlBody, { transform: `translate(0 ${f(-m.bodyLift)}) translate(50 92) scale(${f3(sx)} ${f3(sy)}) translate(-50 -92)` });
      glow.update({ cx: 50, cy: 56, rx: 46, ry: 44, color: m.warm, strength: 0.12 * (1 - sleep) });

      api.set(talons, { stroke: beak });

      wingGrad.set([[0, owl], [1, owlLo]]);
      for (const w of wings) {
        api.set(w.hinge, { transform: `rotate(${f(-w.side * 34 * wing)} ${50 + w.side * 20} 52)` });
        api.set(w.feathers, { stroke: m.alpha(owlLo, 0.9) });
      }

      bodyGrad.set([[0, owlHi], [1, owl]]);
      bellyGrad.set([[0, m.alpha(belly, 0.95)], [1, m.alpha(m.mix(belly, owl, 0.35), 0.9)]]);
      api.set(scallops, { stroke: m.alpha(owl, 0.6) });

      api.set(head, { transform: `translate(0 ${f(3 * sleep)}) rotate(${f(tilt + thinkTilt)} 50 62)` });
      tuftGrad.set([[0, owlLo], [1, owl]]);
      tufts.forEach((node, index) => {
        const s = SIDES[index];
        const a = s * (12 * perk + (s > 0 ? 9 * twitch : 0));
        api.set(node, { transform: `translate(0 ${f(-2 * perk)}) rotate(${f(a)} ${50 + s * 20} 24)` });
      });
      headGrad.set([[0, owlHi], [1, owl]]);
      api.set(brow, { "stroke-opacity": f3(0.22 * (1 - sleep)) });

      const discRim = m.mix(disc, owlLo, 0.45);
      const discStops = [[0, m.lighter(disc, 0.25)], [0.72, disc], [1, m.mix(disc, owl, 0.3)]];
      for (const d of discs) {
        d.grad.set(discStops);
        api.set(d.node, { stroke: discRim });
      }

      const cover = Math.min(1, Math.max(lidBase, blinkLid));
      const pupilFollows = anim && phase !== "thinking";
      for (const e of eyes) {
        const big = e.index === 1 ? bigEye : 1;
        const ir = 9.5 * eyeScale * big;
        const pr = (phase === "listening" ? 6.2 : 5) * big;
        const R = ir + 1.2, x = e.ex;
        const reach = Math.max(0, ir - pr - 0.8);
        const clamp = (v) => Math.max(-reach, Math.min(reach, v));
        const px = e.px.to(clamp(gazeX * 4.2), now, pupilFollows);
        const py = e.py.to(clamp(gazeY * 3.4), now, pupilFollows);

        api.set(e.g, { transform: lidTilt ? `rotate(${f((e.index === 0 ? 1 : -1) * lidTilt)} ${x} 40)` : null });
        e.shade.update({ cx: x, cy: 40.6, rx: ir * 1.45, color: owlLo, strength: 0.3 });

        e.irisGrad.set([[0, m.lighter(iris, 0.3)], [0.6, iris], [1, m.darker(iris, 0.28)]]);
        api.set(e.irisGrad.node, { r: ir });
        api.set(e.iris, { r: ir, stroke: m.darker(iris, 0.5) });

        api.set(e.pupilG, { transform: px || py ? `translate(${f3(px)} ${f3(py)})` : null });
        api.set(e.pupil, { r: pr, fill: ink });
        api.set(e.spark, { r: pr * 0.38 });

        // Upper lid: a cap of the disc colour sliding down over the eye.
        api.show(e.lid, cover > 0.01);
        api.show(e.lidLine, cover > 0.01 && cover < 0.995);
        if (cover > 0.01) {
          const fc = Math.max(0.02, cover);
          let d;
          if (fc >= 0.995) d = blob(x, 40, R, R, 0.5523, 0);
          else {
            const h = -R + 2 * R * fc, w = Math.sqrt(R * R - h * h), b = R * 0.18 * (w / R);
            d = `M${f(x - w)},${f(40 + h)} A${f(R)},${f(R)} 0 ${fc > 0.5 ? 1 : 0} 1 ${f(x + w)},${f(40 + h)}`
              + ` Q${f(x)},${f(40 + h + b)} ${f(x - w)},${f(40 + h)} Z`;
          }
          api.set(e.lid, { d, fill: disc });
          if (cover < 0.995) {
            const fl = Math.min(0.99, Math.max(0.02, cover));
            const h = -R + 2 * R * fl, w = Math.sqrt(R * R - h * h) * 0.92, b = R * 0.18 * (w / R);
            api.set(e.lidLine, {
              d: `M${f(x - w)},${f(40 + h)} Q${f(x)},${f(40 + h + b * 2)} ${f(x + w)},${f(40 + h)}`,
              stroke: m.mix(disc, owlLo, 0.55),
            });
          }
        }

        // Lower lid: pushes up into a happy squint while talking.
        api.show(e.lowLid, lowLid > 0.01);
        if (lowLid > 0.01) {
          const g = Math.max(0.02, lowLid);
          const h = R - 2 * R * g, w = Math.sqrt(R * R - h * h);
          api.set(e.lowLid, {
            d: `M${f(x - w)},${f(40 + h)} A${f(R)},${f(R)} 0 0 0 ${f(x + w)},${f(40 + h)}`
              + ` Q${f(x)},${f(40 + h - R * 0.36)} ${f(x - w)},${f(40 + h)} Z`,
            fill: disc,
          });
        }

        // Asleep: a closed, contented curve.
        api.show(e.asleep, sleep > 0.5);
        if (sleep > 0.5) api.set(e.asleep, { stroke: m.mix(ink, disc, 0.25), opacity: f3((sleep - 0.5) * 2) });
      }

      const open = beakOpen > 0.2;
      api.show(mouth, open);
      if (open) {
        const h = 3 + beakOpen, r = Math.min(3, h / 2);
        api.set(mouth, { height: h, rx: r, ry: r, fill: m.mix(ink, m.urgent, 0.25) });
      }
      api.set(lowerBeak, { fill: m.darker(beak, 0.28), transform: beakOpen ? `translate(0 ${f(beakOpen)})` : null });
      beakGrad.set([[0, m.lighter(beak, 0.18)], [1, m.darker(beak, 0.12)]]);
      api.set(beakShine, { "stroke-opacity": f3(0.35 * (1 - sleep)) });

      badge.update(m);
      zzz.update(m, { originX: 80, originY: 20 });
    },
  };
}
