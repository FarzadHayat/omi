// Butler (omarchy/plugin/MascotButler.qml): a gentleman with a top hat, a gold monocle
// on a fine chain, a curly mustache and a bow tie. He tips his hat now and then, lifts
// it to listen, bows as he sets to work, and pulls it over his eyes to sleep.
// On the phone the hat also rises a little more with the user's voice (m.hear), and the
// mustache bounces with the agent's live output level (through m.speakPulse).

import { parts } from "./parts.js";

const circle = (cx, cy, r) =>
  `M${cx - r},${cy} A${r},${r} 0 1,0 ${cx + r},${cy} A${r},${r} 0 1,0 ${cx - r},${cy} Z`;
const ellipse = (cx, cy, rx, ry) =>
  `M${cx - rx},${cy} A${rx},${ry} 0 1,0 ${cx + rx},${cy} A${rx},${ry} 0 1,0 ${cx - rx},${cy} Z`;

// A slanted streak through the lens at horizontal offset `dx`, cut to fit inside radius r.
function glintPath(cx, cy, r, dx) {
  const dirX = -3 / Math.sqrt(265), dirY = 16 / Math.sqrt(265);
  const mx = 55.5 + dx, my = cy;
  const px = cx - mx, py = cy - my;
  const s0 = px * dirX + py * dirY;
  const d2 = px * px + py * py - s0 * s0;
  if (d2 >= r * r) return null;
  const h = Math.sqrt(r * r - d2);
  const a = Math.max(-8, s0 - h), b = Math.min(8, s0 + h);
  if (b <= a) return null;
  return `M${mx + dirX * a},${my + dirY * a} L${mx + dirX * b},${my + dirY * b}`;
}

const about = (ox, oy, op) => `translate(${ox} ${oy}) ${op} translate(${-ox} ${-oy})`;
const r3 = (v) => Math.round(v * 1000) / 1000;

export default function look(api) {
  const user = { gradientUnits: "userSpaceOnUse" };
  const noStroke = { stroke: "none" };

  // --- animations (QML SequentialAnimation on tip / twitch / bow / glint) -----------
  const tipTrack = api.track({
    loop: true, from: { v: 0 }, stopTo: { v: 0 },
    steps: [
      { ms: 4900 },
      { ms: 360, ease: "OutBack", overshoot: 1.4, to: { v: 1 } },
      { ms: 260 },
      { ms: 480, ease: "InOutCubic", to: { v: 0 } },
    ],
  });
  // QML reads the pause length when the animation starts, so keep one track per length
  // and latch the one picked on the rising edge.
  const twitchSpec = (pause) => ({
    loop: true, from: { v: 0 }, stopTo: { v: 0 },
    steps: [
      { ms: pause },
      { ms: 100, ease: "OutCubic", to: { v: -5 } },
      { ms: 120, ease: "InOutSine", to: { v: 4 } },
      { ms: 110, ease: "InOutSine", to: { v: -1.5 } },
      { ms: 150, ease: "OutCubic", to: { v: 0 } },
    ],
  });
  const twitchTracks = { idle: api.track(twitchSpec(3170)), thinking: api.track(twitchSpec(1500)) };
  let twitchKey = null;
  const bowTrack = api.track({
    loop: true, from: { v: 0 }, stopTo: { v: 0 },
    steps: [
      { ms: 240 },
      { ms: 400, ease: "InOutCubic", to: { v: 1 } },
      { ms: 350 },
      { ms: 370, ease: "InOutCubic", to: { v: 0 } },
      { ms: 240 },
    ],
  });
  const glintSpec = (pause) => ({
    loop: true, from: { v: 0 }, stopTo: { v: 0 },
    steps: [
      { ms: pause },
      { ms: 520, ease: "InOutSine", from: { v: 0 }, to: { v: 1 } },
      { ms: 380 },
    ],
  });
  const glintTracks = { other: api.track(glintSpec(3800)), thinking: api.track(glintSpec(1500)) };
  let glintKey = null;

  // Behaviors on lift / down / raise / faceShown.
  const liftF = api.follow(undefined, { ms: 300, ease: "OutBack", overshoot: 1.6 });
  const downF = api.follow(undefined, { ms: 520, ease: "InOutCubic" });
  const raiseF = api.follow(undefined, { ms: 260, ease: "OutBack" });
  const faceF = api.follow(undefined, { ms: 320, ease: "InOutSine" });

  // --- drawing, in the QML's paint order -------------------------------------------
  const floater = api.el("g");
  const whole = api.el("g", {}, floater);

  // Head: the solid silhouette from under the hat to behind the bow tie.
  const headGrad = api.radial([], { ...user, cx: 44, cy: 42, r: 34, fx: 44, fy: 42 });
  const head = api.el("path", { d: ellipse(50, 52, 30, 34), fill: headGrad.url, "stroke-width": 1 }, whole);

  const eyesWrap = api.el("g", {}, whole);
  const eyes = parts.eyes(api, eyesWrap);

  // Monocle: chain, lens, glint, gold rim, and the ring the chain hooks on.
  const monocle = api.el("g", {}, whole);
  const chain = api.el("path", {
    fill: "none", "stroke-width": 1.2, "stroke-linecap": "round",
    // QML dash patterns are in stroke widths: [0.05, 1.7] * 1.2.
    "stroke-dasharray": `${r3(0.05 * 1.2)} ${r3(1.7 * 1.2)}`,
  }, monocle);
  const lensGrad = api.radial([], user);
  const lens = api.el("path", { fill: lensGrad.url, ...noStroke }, monocle);
  const glint = api.el("path", { fill: "none", stroke: "rgb(255,255,255)", "stroke-width": 2.4, "stroke-linecap": "round" }, monocle);
  const rimGrad = api.linear([], user);
  const rim = api.el("path", { fill: rimGrad.url, "fill-rule": "evenodd", ...noStroke }, monocle);
  const hook = api.el("circle", { fill: "none", "stroke-width": 0.9, r: 1.6 - 0.45 }, monocle);

  // Curly mustache.
  const stache = api.el("g", {}, whole);
  const stacheGrad = api.linear([], { ...user, x1: 0, y1: 53, x2: 0, y2: 66 });
  api.el("path", {
    d: "M50,58 C53,54 59,53 63,56 C66,59 70,59 72,55 C73,62 67,66 61,63 C57,61 53,61 50,62 Z"
      + " M50,58 C47,54 41,53 37,56 C34,59 30,59 28,55 C27,62 33,66 39,63 C43,61 47,61 50,62 Z",
    fill: stacheGrad.url, ...noStroke,
  }, stache);
  api.el("path", {
    d: "M53,57 C56,55.5 59.5,55.5 62.5,57.5 M47,57 C44,55.5 40.5,55.5 37.5,57.5",
    fill: "none", stroke: "rgb(255,255,255)", "stroke-opacity": 0.3, "stroke-width": 0.9, "stroke-linecap": "round",
  }, stache);

  // Bow tie and its knot.
  const tieGrad = api.linear([], { ...user, x1: 36, y1: 0, x2: 64, y2: 0 });
  api.el("path", { d: "M50,82 L37,75.2 Q33.6,82 37,88.8 Z M50,82 L63,75.2 Q66.4,82 63,88.8 Z", fill: tieGrad.url, ...noStroke }, whole);
  const tieFolds = api.el("path", {
    d: "M46,81 L39.5,78.6 M46,83 L39.5,85.4 M54,81 L60.5,78.6 M54,83 L60.5,85.4",
    fill: "none", "stroke-width": 0.8, "stroke-linecap": "round",
  }, whole);
  const knotGrad = api.linear([]);
  api.el("rect", { x: 46.5, y: 78.5, width: 7, height: 7, rx: 2, fill: knotGrad.url }, whole);

  // Top hat: crown, band, brim and sheen.
  const hat = api.el("g", {}, whole);
  const crownGrad = api.linear([], { ...user, x1: 34, y1: 0, x2: 66, y2: 0 });
  const crown = api.el("path", {
    d: "M34,26 L35,8 Q35,4 39,4 H61 Q65,4 65,8 L66,26 Z",
    fill: crownGrad.url, "stroke-width": 1.1, "stroke-linejoin": "round",
  }, hat);
  const bandGrad = api.linear([], { ...user, x1: 34, y1: 0, x2: 66, y2: 0 });
  api.el("path", { d: "M34.6,19 H65.4 L65.65,24 H34.35 Z", fill: bandGrad.url, ...noStroke }, hat);
  const brimGrad = api.linear([], { ...user, x1: 0, y1: 22, x2: 0, y2: 32 });
  const brim = api.el("path", { d: ellipse(50, 27, 25, 4.5), fill: brimGrad.url, "stroke-width": 1.1, "stroke-linejoin": "bevel" }, hat);
  api.el("path", {
    d: "M40,7.5 L39.4,17.5", fill: "none", stroke: "rgb(255,255,255)", "stroke-opacity": 0.25,
    "stroke-width": 2.2, "stroke-linecap": "round",
  }, hat);
  api.el("path", {
    d: "M30,25.4 Q38,23.4 46,23.2", fill: "none", stroke: "rgb(255,255,255)", "stroke-opacity": 0.16,
    "stroke-width": 1, "stroke-linecap": "round",
  }, hat);

  const badge = parts.badge(api);
  const zzz = parts.zzz(api);

  return {
    update(m) {
      const phase = m.phase;
      const off = phase === "offline";
      const live = m.animate && !m.compact;
      const bg = m.solidBackground;
      const fg = m.foreground;
      const gold = m.warm;
      const accent = m.accent;

      // A top hat reads as a dark silhouette: charcoal over a dark theme, deep ink over a light one.
      const hatC = m.light ? m.darker(fg, 0.2) : m.mix(bg, fg, 0.2);
      const hatHi = m.light ? m.mix(fg, bg, 0.22) : m.mix(bg, fg, 0.36);
      // QML's `hatLo: m.darker(hat, 0.35)` resolves `hat` to the hat Item (ids win over
      // properties), so it comes out transparent: the crown's right side and the brim's
      // underside fade to see-through. Match what the QML draws: fade each gradient's
      // previous stop to zero alpha (same result whether stops blend premultiplied or not).
      const hatEdge = m.light ? m.darker(fg, 0.45) : m.mix(bg, fg, 0.62);

      const lift = liftF.to(phase === "listening" ? 1 : 0, m.now, m.animate);
      const down = downF.to(off ? 1 : 0, m.now, m.animate);
      const raise = raiseF.to(phase === "confirming" ? 1 : 0, m.now, m.animate);
      const faceShown = faceF.to(off ? 0 : 1, m.now, m.animate);
      const talk = phase === "speaking" ? Math.max(0, (m.speakPulse - 0.25) / 0.75) : 0;
      // Web only: the hat rises a touch more with the user's voice while listening.
      const hear = phase === "listening" ? m.hear : 0;

      const tip = tipTrack.run(live && phase === "idle", m.now).v;

      const twitchOn = live && (phase === "idle" || phase === "thinking");
      if (twitchOn && !twitchKey) twitchKey = phase === "thinking" ? "thinking" : "idle";
      if (!twitchOn && twitchKey) { twitchTracks[twitchKey].stop(); twitchKey = null; }
      const twitch = twitchKey ? twitchTracks[twitchKey].run(true, m.now).v : 0;

      const bow = bowTrack.run(live && phase === "acting", m.now).v;

      const glintOn = live && !off;
      if (glintOn && !glintKey) glintKey = phase === "thinking" ? "thinking" : "other";
      if (!glintOn && glintKey) { glintTracks[glintKey].stop(); glintKey = null; }
      const glintV = glintKey ? glintTracks[glintKey].run(true, m.now).v : 0;

      api.set(floater, {
        transform: api.transform({
          y: -m.bodyLift,
          scale: 1 + 0.018 * (phase === "idle" || off ? m.breath : 0),
        }),
      });
      api.set(whole, {
        transform: api.transform({ list: [`rotate(${r3(9 * bow)} 50 92)`, `translate(0 ${r3(4 * bow)})`] }),
      });

      // Head.
      const solidFg = m.alpha(fg, 1);
      api.set(head, { stroke: m.mix(bg, solidFg, m.light ? 0.22 : 0.26) });
      headGrad.set([
        [0, m.mix(bg, solidFg, m.light ? 0.05 : 0.17)],
        [1, m.mix(bg, solidFg, m.light ? 0.12 : 0.08)],
      ]);

      // Eyes (always the foreground colour; the shape tells the phase).
      api.set(eyesWrap, { opacity: faceShown });
      api.show(eyesWrap, faceShown > 0);
      eyes.update(m, { leftX: 38, rightX: 62, cy: 44, w: 6, h: 9, color: fg, glow: false, catchlight: false });

      // Monocle.
      const mcx = 62, mcy = 44 - 3 * raise, mr = 10.5;
      api.set(monocle, { opacity: faceShown });
      api.show(monocle, faceShown > 0);
      if (faceShown > 0) {
        api.set(chain, {
          d: `M${r3(mcx + 7.6)},${r3(mcy + 7.4)} Q${r3(82 + m.breath * 1.2)},${r3(62 - 1.5 * raise)} 76,78`,
          stroke: m.alpha(gold, 0.85),
        });
        api.set(lensGrad.node, { cx: mcx - 3, cy: mcy - 4, r: mr * 1.3, fx: mcx - 3, fy: mcy - 4 });
        lensGrad.set([[0, m.alpha(fg, 0.13)], [1, m.alpha(fg, 0.04)]]);
        api.set(lens, { d: circle(mcx, r3(mcy), mr - 1) });
        const ga = 0.9 * Math.sin(Math.PI * glintV);
        const gd = ga > 0.001 ? glintPath(mcx, mcy, mr - 2.4, -6 + 12 * glintV) : null;
        api.show(glint, gd !== null);
        if (gd !== null) api.set(glint, { d: gd, "stroke-opacity": ga });
        api.set(rimGrad.node, { x1: mcx - 8, y1: mcy - 9, x2: mcx + 8, y2: mcy + 9 });
        rimGrad.set([[0, m.lighter(gold, 0.5)], [0.45, gold], [1, m.darker(gold, 0.35)]]);
        api.set(rim, { d: `${circle(mcx, r3(mcy), mr + 1.25)} ${circle(mcx, r3(mcy), mr - 1.25)}` });
        api.set(hook, { cx: mcx + 7.6, cy: mcy + 7.4, stroke: m.darker(gold, 0.15) });
      }

      // Mustache: twitches while idle or thinking, bounces along while speaking.
      api.set(stache, {
        transform: api.transform({
          list: [
            `rotate(${r3(twitch)} 50 53)`,
            about(50, 53, `scale(${r3(1 + 0.05 * talk)} 1)`),
            `translate(0 ${r3(2.2 * talk)})`,
          ],
        }),
      });
      stacheGrad.set([[0, m.lighter(fg, 0.12)], [1, m.mix(fg, bg, 0.22)]]);

      // Bow tie.
      tieGrad.set([
        [0, m.lighter(accent, 0.12)],
        [0.4, m.darker(accent, 0.2)],
        [0.6, m.darker(accent, 0.2)],
        [1, accent],
      ]);
      api.set(tieFolds, { stroke: m.alpha(m.darker(accent, 0.45), 0.5) });
      knotGrad.set([[0, m.darker(accent, 0.15)], [1, m.darker(accent, 0.42)]]);

      // Top hat: tips now and then, lifts to listen, doffs with the bow, and comes down
      // over the eyes when he is off duty.
      const hs = 1 + 0.04 * down;
      api.set(hat, {
        transform: api.transform({
          list: [
            about(50, 27, `scale(${r3(hs)})`),
            `rotate(${r3(-10 * tip - 22 * bow)} 50 27)`,
            `translate(${r3(-8 * bow)} ${r3(-5 * tip - 4 * lift - 2 * hear - 6 * bow + 15 * down)})`,
          ],
        }),
      });
      api.set(crown, { stroke: hatEdge });
      crownGrad.set([[0, hatHi], [0.5, hatC], [1, m.alpha(hatC, 0)]]);
      bandGrad.set([[0, m.lighter(accent, 0.1)], [1, m.darker(accent, 0.3)]]);
      api.set(brim, { stroke: hatEdge });
      const brimTop = m.mix(hatC, hatHi, 0.6);
      brimGrad.set([[0, brimTop], [1, m.alpha(brimTop, 0)]]);

      badge.update(m);
      zzz.update(m, { originX: 74, originY: 18 });
    },
  };
}
