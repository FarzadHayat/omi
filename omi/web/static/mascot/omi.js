// The original Omi (omarchy/plugin/MascotOmi.qml): a glass squircle (the Omarchy "O")
// with a lit rim, a deep visor with a glare, glowing eyes and voice bars when it talks.
// On the phone it also leans into the user's voice while listening (m.hear).

import { parts } from "./parts.js";

const BARS = [0.55, 1.0, 0.7];

export default function look(api) {
  const backGlow = parts.soft(api);

  // Breathing ring around the companion while it listens, acts or talks.
  const halo = api.el("rect", { fill: "none", "stroke-width": 4, opacity: 0.32 });
  const haloPulse = api.track({
    loop: true, from: { s: 1 },
    steps: [
      { ms: 720, ease: "InOutSine", from: { s: 0.96 }, to: { s: 1.07 } },
      { ms: 720, ease: "InOutSine", from: { s: 1.07 }, to: { s: 0.96 } },
    ],
  });

  const body = api.el("g");
  const shellGrad = api.linear([]);
  api.el("rect", { x: 6, y: 8, width: 88, height: 84, rx: 31, fill: shellGrad.url }, body);
  // QML draws borders inside the rectangle; an SVG stroke is centred on the edge.
  api.el("rect", {
    x: 7.8, y: 9.8, width: 84.4, height: 80.4, rx: 29.2,
    fill: "none", stroke: "rgb(255,255,255)", "stroke-opacity": 0.42, "stroke-width": 1.2,
  }, body);
  const visorGrad = api.linear([]);
  const visor = api.el("rect", { fill: visorGrad.url }, body);
  api.el("path", {
    d: "M26,25 Q50,19 74,25", fill: "none", stroke: "rgb(255,255,255)", "stroke-opacity": 0.13,
    "stroke-width": 5, "stroke-linecap": "round",
  }, body);

  const eyes = parts.eyes(api, body);

  const bars = api.el("g", {}, body);
  const barNodes = BARS.map(() => api.el("rect", { width: 5, rx: 2.5 }, bars));

  const track = api.el("g", {}, body);
  const trackRail = api.el("rect", { x: 32, y: 66, width: 36, height: 4, rx: 2 }, track);
  const scanNode = api.el("rect", { y: 66, width: 13, height: 4, rx: 2 }, track);
  const railFree = 36 - 13;
  const scan = api.track({
    loop: true, from: { x: railFree / 2 }, stopTo: { x: railFree / 2 },
    steps: [
      { ms: 440, ease: "InOutSine", to: { x: railFree } },
      { ms: 640, ease: "InOutSine", to: { x: 0 } },
      { ms: 320, ease: "OutSine", to: { x: railFree / 2 } },
    ],
  });

  const badge = parts.badge(api);
  const zzz = parts.zzz(api);

  return {
    update(m) {
      const c = m.bodyColor;
      const rim = m.compact ? 16 : 11;

      backGlow.update({ visible: !m.compact, cx: 50, cy: 54, rx: 48, ry: 44, color: c, strength: 0.3 + m.breath * 0.06 });

      const haloOn = m.showHalo && (m.phase === "listening" || m.phase === "acting" || m.phase === "speaking");
      const hs = haloPulse.run(haloOn && m.animate, m.now).s + (m.phase === "listening" ? 0.05 * m.hear : 0);
      api.show(halo, haloOn);
      if (haloOn) {
        api.set(halo, {
          x: -10, y: -10, width: 120, height: 120, rx: 40,
          stroke: m.phase === "speaking" ? m.foreground : m.accent,
          transform: api.transform({ scale: hs }),
        });
      }

      api.set(body, {
        transform: api.transform({
          y: -m.bodyLift,
          rotation: m.phase === "thinking" ? 9 * m.thinkGlanceX : 0,
          scale: m.phase === "idle" ? 1 + 0.035 * m.breath : 1,
        }),
      });
      shellGrad.set([[0, m.lighter(c, 0.32)], [1, c]]);
      visorGrad.set([[0, m.mix(m.solidBackground, m.foreground, 0.16)], [0.55, m.solidBackground]]);
      api.set(visor, { x: 6 + rim, y: 8 + rim, width: 88 - 2 * rim, height: 84 - 2 * rim, rx: 31 - rim * 0.65 });

      // Listening: the eyes open a little wider with the user's voice.
      const hear = m.phase === "listening" ? m.hear : 0;
      eyes.update(m, {
        cy: m.phase === "speaking" ? 44 : m.compact ? 50 : 47,
        w: m.compact ? 11 : 9,
        h: (m.compact ? 22 : 20) * (1 + 0.12 * hear),
      });

      const speaking = m.phase === "speaking";
      api.show(bars, speaking);
      if (speaking) {
        const bw = m.compact ? 6 : 5, gap = m.compact ? 4 : 3;
        const x0 = 50 - (BARS.length * bw + (BARS.length - 1) * gap) / 2;
        barNodes.forEach((node, index) => {
          const h = 4 + 10 * BARS[index] * (index === 1 ? m.speakPulse : 1.3 - m.speakPulse);
          api.set(node, { x: x0 + index * (bw + gap), y: 68 - h / 2, width: bw, height: h, fill: m.accent });
        });
      }

      const acting = m.phase === "acting";
      const sx = scan.run(acting && m.animate, m.now).x;
      api.show(track, acting);
      if (acting) {
        api.set(trackRail, { fill: m.mix(m.solidBackground, m.accent, 0.3) });
        api.set(scanNode, { x: 32 + sx, fill: m.accent });
      }

      badge.update(m);
      zzz.update(m);
    },
  };
}
