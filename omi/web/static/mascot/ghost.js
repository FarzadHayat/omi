// Ghost (omarchy/plugin/MascotGhost.qml): the friendly ghost in the machine. It
// floats over a soft shadow with a rippling hem, waves hello, turns see-through while
// it reaches into your apps, and when it is off only a pair of glowing eyes is left.
// On the phone its mouth also opens a little wider with the user's voice (m.hear).

import { parts } from "./parts.js";

const TAU = Math.PI * 2;

function armTrack(api, pause, from) {
  return api.track({
    loop: true, from: { a: from }, stopTo: { a: 0 },
    steps: [
      { ms: pause },
      { ms: 160, ease: "OutCubic", to: { a: 1 } },
      { ms: 150, ease: "InOutSine", to: { a: 0.3 } },
      { ms: 150, ease: "InOutSine", to: { a: 1 } },
      { ms: 220, ease: "InOutCubic", to: { a: 0 } },
    ],
  });
}

function hemPath(wave) {
  const c = Math.cos(wave);
  let d = "M20,50 C20,25 34,11 50,11 C66,11 80,25 80,50 L80,82";
  for (let i = 0; i < 5; i++) {
    const sign = i % 2 === 0 ? 1 : -1;
    d += ` Q${74 - 12 * i},${round(82 + 10 * sign * c)} ${68 - 12 * i},82`;
  }
  return d + " Z";
}

const round = (v) => Math.round(v * 1000) / 1000;

export default function look(api) {
  const hover = api.track({
    loop: true, from: { h: 0 }, stopTo: { h: 0 },
    steps: [
      { ms: 1300, ease: "InOutSine", from: { h: 0 }, to: { h: 1 } },
      { ms: 1300, ease: "InOutSine", from: { h: 1 }, to: { h: 0 } },
    ],
  });
  // NumberAnimation on wave (0..2pi, looping); its duration follows the phase, so the
  // angle is advanced by frame time instead of a fixed-length track.
  let wave = 0;
  let waving = false;

  let arm = null, armPause = 0, armValue = 0;

  // Sheet opacity: a Behavior (500 ms) on off ? 0.1 : 1, overridden by a pulsing
  // animation while acting. Like a QML Item's opacity it is applied to each child,
  // not to the group, so the arms show through the faded sheet.
  const fade = api.follow(undefined, { ms: 500, ease: "InOutSine" });
  const pulse = api.track({
    loop: true, from: { o: 1 },
    steps: [
      { ms: 1100, ease: "InOutSine", to: { o: 0.3 } },
      { ms: 1100, ease: "InOutSine", to: { o: 0.95 } },
    ],
  });
  let opacity = 1;

  const shadow = parts.soft(api);

  const ghost = api.el("g");
  const sheet = api.el("g", {}, ghost);
  const glow = parts.soft(api, sheet);
  const arms = [false, true].map((isRight) => api.el("rect", {
    x: (isRight ? 82 : 18) - 7, y: 58 - 5, width: 14, height: 10, rx: 5,
  }, sheet));
  const grad = api.linear([], { gradientUnits: "userSpaceOnUse", x1: 0, y1: 10, x2: 0, y2: 92 });
  const body = api.el("path", { fill: grad.url }, sheet);
  const glare = api.el("rect", {
    x: 37 - 8, y: 24 - 4.5, width: 16, height: 9, rx: 4.5, fill: "rgb(255,255,255)", "fill-opacity": 0.45,
    transform: api.transform({ rotation: -25, origin: [37, 24] }),
  }, sheet);
  const cheeks = [32, 68].map((cx) => api.el("rect", { x: cx - 5, y: 54 - 3, width: 10, height: 6, rx: 3 }, sheet));
  const mouth = api.el("rect", {}, sheet);
  const line = api.el("path", { fill: "none", "stroke-width": 2.7, "stroke-linecap": "round" }, sheet);
  const sheetNodes = [glow.node, ...arms, body, glare, ...cheeks, mouth, line];

  // Eyes stay lit when the rest of the ghost fades out.
  const eyes = parts.eyes(api, ghost);
  const badge = parts.badge(api);

  return {
    update(m) {
      const phase = m.phase;
      const off = phase === "offline";
      const color = m.bodyColor;
      const ink = m.solidBackground;
      const floats = m.animate && !off;

      // hover / wave
      const h = hover.run(floats, m.now).h;
      if (floats) {
        if (waving) wave = (wave + (TAU * m.dt) / (phase === "speaking" || phase === "acting" ? 650 : 1500)) % TAU;
        waving = true;
      } else {
        wave = 0;
        waving = false;
      }

      // arm: waves now and then while idle, all the time while speaking
      const armsOn = m.animate && (phase === "idle" || phase === "speaking");
      if (armsOn) {
        const pause = phase === "speaking" ? 200 : 2600;
        if (!arm || pause !== armPause) {
          arm = armTrack(api, pause, armValue);
          armPause = pause;
        }
        armValue = arm.run(true, m.now).a;
      } else {
        if (arm) arm.stop();
        arm = null;
        armValue = 0;
      }

      // sheet opacity
      const acting = m.animate && phase === "acting";
      if (acting) {
        if (!pulse.running) pulse.values.o = opacity;
        opacity = pulse.run(true, m.now).o;
      } else {
        if (pulse.running) {
          pulse.stop();
          // the binding comes back and its Behavior eases from where the pulse left off
          fade.from = fade.target = opacity;
          fade.t0 = -Infinity;
        }
        opacity = fade.to(off ? 0.1 : 1, m.now, m.animate);
      }
      for (const node of sheetNodes) api.set(node, { opacity: opacity < 1 ? opacity : null });

      shadow.update({ visible: !off, cx: 50, cy: 97, rx: 21 - h * 4, ry: 3.6, color: api.rgba(0, 0, 0, 1), strength: 0.4 - h * 0.15 });

      api.set(ghost, { transform: api.transform({ y: -5 * h - m.bodyLift }) });

      glow.update({ cx: 50, cy: 46, rx: 44, ry: 46, color, strength: 0.26 });

      arms.forEach((node, index) => {
        const isRight = index === 1;
        const lifts = isRight || phase === "speaking" ? 1 : 0;
        const angle = (isRight ? 30 : -30) + (isRight ? -1 : 1) * 55 * armValue * lifts;
        api.set(node, { fill: color, transform: `rotate(${round(angle)} ${isRight ? 75 : 25} 58)` });
      });

      grad.set([[0, m.lighter(color, 0.4)], [0.72, color], [1, m.alpha(color, 0.6)]]);
      api.set(body, { d: hemPath(wave) });

      for (const node of cheeks) {
        api.show(node, !off);
        if (!off) api.set(node, { fill: m.alpha(m.urgent, 0.35) });
      }

      const oval = phase === "idle" || phase === "listening" || phase === "speaking";
      api.show(mouth, oval);
      if (oval) {
        const hear = phase === "listening" ? m.hear : 0;
        const rx = phase === "idle" ? 3 : phase === "listening" ? 4.5 * (1 + 0.1 * hear) : 5;
        const ry = phase === "idle" ? 3.4 : phase === "listening" ? 6 * (1 + 0.15 * hear) : 5 * (0.35 + 0.75 * m.speakPulse);
        api.set(mouth, { x: 50 - rx, y: 58 - ry, width: rx * 2, height: ry * 2, rx: Math.min(rx, ry), fill: ink });
      }
      const lined = phase === "thinking" || phase === "acting" || phase === "confirming";
      api.show(line, lined);
      if (lined) {
        const d = phase === "thinking" ? "M43,58 Q46.5,55 50,58 T57,58"
          : phase === "acting" ? "M45,58 L55,58" : "M45,60 Q50,56 55,60";
        api.set(line, { d, stroke: ink });
      }

      eyes.update(m, {
        phase: off ? "idle" : phase,
        leftX: 40, rightX: 60, cy: 44, w: 8.5, h: 13.5,
        color: off ? (m.light ? m.foreground : m.lighter(m.foreground, 0.2)) : ink,
        glow: off,
        catchlight: true,
      });

      badge.update(m);
    },
  };
}
