// Dog (omarchy/plugin/MascotDog.qml): the loyal fetcher. It pants happily while it
// waits, does the classic head tilt when you talk, sniffs out answers while it thinks,
// bounces and flops its ears as it fetches things, gives you puppy eyes before anything
// risky, and curls up to sleep when it is off.
// On the phone its ears also perk up a little more with the user's voice (m.hear), and
// the talking mouth opens with the agent's live output level (through m.speakPulse).

import { parts } from "./parts.js";

const BROW = {
  confirming: [-14, 14, -2.4],
  listening: [-6, 6, -3],
  acting: [10, -10, 1],
};

export default function look(api) {
  const ink = api.parseColor("#17171b");
  const white = api.rgba(1, 1, 1, 1);
  const user = { gradientUnits: "userSpaceOnUse" };

  // Head pose and ears (QML Behaviors).
  const dim = api.follow(undefined, { ms: 500, ease: "InOutSine" });
  const tilt = api.follow(undefined, { ms: 420, ease: "OutBack", overshoot: 2.2 });
  const drop = api.follow(undefined, { ms: 500, ease: "InOutSine" });
  const earLift = api.follow(undefined, { ms: 320, ease: "OutBack", overshoot: 1.6 });
  const eyeW = api.follow(undefined, { ms: 220, ease: "OutCubic" });
  const eyeH = api.follow(undefined, { ms: 220, ease: "OutCubic" });

  // SequentialAnimation on pant: no onStopped, so it holds where it stopped.
  const pant = api.track({
    loop: true, from: { v: 0.4 },
    steps: [
      { ms: 380, ease: "InOutSine", to: { v: 1 } },
      { ms: 380, ease: "InOutSine", to: { v: 0 } },
    ],
  });
  const sniff = api.track({
    loop: true, from: { v: 0 }, stopTo: { v: 0 },
    steps: [
      { ms: 110, ease: "InOutSine", to: { v: 1 } },
      { ms: 110, ease: "InOutSine", to: { v: 0 } },
      { ms: 110, ease: "InOutSine", to: { v: 1 } },
      { ms: 110, ease: "InOutSine", to: { v: 0 } },
      { ms: 260 },
    ],
  });
  const search = api.track({
    loop: true, from: { x: 0, y: 0 }, stopTo: { x: 0, y: 0 },
    steps: [
      { ms: 960, ease: "InOutSine", to: { x: -6, y: 2 } },
      { ms: 720, ease: "InOutSine", to: { x: 5 } },
      { ms: 720, ease: "InOutSine", to: { x: 0, y: 0 } },
    ],
  });
  // The fetch bounce: hop over 800 ms, the ears flopping twice inside it.
  const hop = api.track({
    loop: true, from: { v: 0 }, stopTo: { v: 0 },
    steps: [
      { ms: 400, ease: "InOutSine", to: { v: 1 } },
      { ms: 400, ease: "InOutSine", to: { v: 0 } },
    ],
  });
  const flop = api.track({
    loop: true, from: { v: 0 }, stopTo: { v: 0 },
    steps: [
      { ms: 200, ease: "InOutSine", to: { v: 1 } },
      { ms: 200, ease: "InOutSine", to: { v: 0 } },
      { ms: 200, ease: "InOutSine", to: { v: 1 } },
      { ms: 200, ease: "InOutSine", to: { v: 0 } },
    ],
  });

  // Shadow on the floor: smaller while it bounces up.
  const shadow = parts.soft(api);

  const dog = api.el("g");
  const head = api.el("g", {}, dog);

  // Collar and tag.
  const collar = api.el("path", { d: "M30,74 Q50,86 70,74", fill: "none", "stroke-width": 5, "stroke-linecap": "round" }, head);
  const collarHi = api.el("path", { d: "M33,74.2 Q50,83.2 67,74.2", fill: "none", "stroke-width": 1.1, "stroke-linecap": "round" }, head);
  const tagGrad = api.radial([], { ...user, cx: 48.6, cy: 81.6, r: 5.5, fx: 48.6, fy: 81.6 });
  const tag = api.el("ellipse", { cx: 50, cy: 83, rx: 4, ry: 4, fill: tagGrad.url, "stroke-width": 1 }, head);

  // Head, lit from the top left.
  const headGrad = api.radial([], { ...user, cx: 42, cy: 36, r: 42, fx: 42, fy: 36 });
  api.el("ellipse", { cx: 50, cy: 48, rx: 27, ry: 26, fill: headGrad.url }, head);

  // Floppy ears.
  const ears = [0, 1].map((index) => {
    const isRight = index === 1;
    const px = (x) => (isRight ? 100 - x : x);
    const grad = api.linear([], { ...user, x1: 0, y1: 28, x2: 0, y2: 70 });
    const node = api.el("path", {
      d: `M${px(30)},28 C${px(14)},28 ${px(8)},52 ${px(14)},66 C${px(18)},72 ${px(26)},64 ${px(29)},52 Z`,
      fill: grad.url,
    }, head);
    return { isRight, ox: px(30), grad, node };
  });

  // Eye patch, muzzle and brows.
  const patch = api.el("ellipse", { cx: 58, cy: 38, rx: 10, ry: 9 }, head);
  const muzzleGrad = api.linear([], { ...user, x1: 0, y1: 49, x2: 0, y2: 72 });
  api.el("ellipse", { cx: 50, cy: 60, rx: 14, ry: 10.5, fill: muzzleGrad.url }, head);
  const brows = [38, 62].map((cx) => ({
    cx,
    node: api.el("rect", { x: cx - 3.6, width: 7.2, height: 4.4, rx: 2.2 }, head),
    y: api.follow(undefined, { ms: 260, ease: "OutBack" }),
    rotation: api.follow(undefined, { ms: 260, ease: "OutBack" }),
  }));

  // Big round puppy eyes when it asks; otherwise the shared eye shapes. The second,
  // lower catchlights sit inside the eyes' group so they follow the gaze like in QML.
  const eyes = parts.eyes(api, head);
  const glints = [38, 62].map((x) => api.el("circle", { cx: x + 2.2, cy: 47.2, r: 0.9, fill: "white", opacity: 0.7 }, eyes.node));

  // Nose: sniffs while it thinks.
  const noseScale = api.el("g", {}, head);
  const nose = api.el("g", {}, noseScale);
  api.el("path", { d: "M44,52 Q50,48.5 56,52 Q56,57.5 50,58.5 Q44,57.5 44,52 Z", fill: String(ink) }, nose);
  api.el("rect", {
    x: 45.7, y: 50.7, width: 3.4, height: 1.8, rx: 0.9, fill: "white", opacity: 0.55,
    transform: "rotate(-12 47.4 51.6)",
  }, nose);

  // Mouth: panting tongue (idle, acting), open and talking (speaking), closed otherwise.
  const panting = api.el("g", {}, head);
  const tongueGrad = api.linear([], { ...user, x1: 0, y1: 63.5, x2: 0, y2: 73 });
  api.el("path", { d: "M46,63.5 Q46,73 50,73 Q54,73 54,63.5 Z", fill: tongueGrad.url }, panting);
  const tongueLine = api.el("path", { d: "M50,64.5 L50,69", fill: "none", "stroke-width": 0.8, "stroke-linecap": "round" }, panting);

  const talk = api.el("g", {}, head);
  const talkMouth = api.el("ellipse", { cx: 50, rx: 6, fill: String(ink) }, talk);
  const talkTongue = api.el("ellipse", { cx: 50, rx: 3.8 }, talk);

  const lips = api.el("path", {
    fill: "none", stroke: String(ink), "stroke-width": 1.8, "stroke-linecap": "round", "stroke-linejoin": "round",
  }, head);

  const badge = parts.badge(api);
  const zzz = parts.zzz(api);

  return {
    update(m) {
      const phase = m.phase;
      const off = phase === "offline";
      const anim = m.animate;
      const now = m.now;

      // Colours. Asleep, they sink toward the background (solid, so overlaps stay clean).
      const d = dim.to(off ? 0.32 : 0, now, anim);
      const sink = (c) => m.mix(c, m.solidBackground, d);
      const fur = sink(m.mix(m.warm, m.foreground, 0.32));
      const furHi = m.lighter(fur, 0.28);
      const furLo = m.light ? m.darker(fur, 0.32) : sink(m.mix(m.warm, m.solidBackground, 0.45));
      const muzzle = m.light ? m.lighter(fur, 0.62) : sink(m.mix(m.foreground, m.warm, 0.2));
      const tongue = m.mix(m.urgent, white, 0.45);

      // Motion.
      const hear = phase === "listening" ? m.hear : 0;
      const t = tilt.to(phase === "listening" ? -15 : phase === "confirming" ? 9 : off ? 5 : 0, now, anim);
      const dr = drop.to(off ? 6 : 0, now, anim);
      const pv = pant.run(anim && (phase === "idle" || phase === "acting"), now).v;
      const sv = sniff.run(anim && phase === "thinking", now).v;
      const sr = search.run(anim && phase === "thinking", now);
      const acting = anim && phase === "acting";
      const hv = hop.run(acting, now).v;
      const fv = flop.run(acting, now).v;
      const lift = earLift.to(phase === "listening" ? 20 : off ? -8 : 0, now, anim) + 8 * hear;

      shadow.update({ cx: 50, cy: 94, rx: 25 - hv * 4, ry: 3.4, color: api.rgba(0, 0, 0, 1), strength: 0.3 - hv * 0.1 });

      const breathe = phase === "idle" || off ? 1 + 0.018 * m.breath : 1;
      api.set(dog, { transform: api.transform({ y: -m.bodyLift - 5 * hv, scale: breathe }) });
      api.set(head, { transform: api.transform({ y: dr + sr.y, rotation: t + sr.x, origin: [50, 72] }) });

      api.set(collar, { stroke: m.accent });
      api.set(collarHi, { stroke: m.alpha(m.lighter(m.accent, 0.5), 0.7) });
      tagGrad.set([[0, m.lighter(m.warm, 0.45)], [1, m.warm]]);
      api.set(tag, { stroke: furLo });

      headGrad.set([[0, furHi], [0.72, fur], [1, m.mix(fur, furLo, 0.3)]]);

      const angle = lift + fv * 30;
      for (const ear of ears) {
        ear.grad.set([[0, furLo], [1, m.darker(furLo, 0.18)]]);
        api.set(ear.node, { transform: `rotate(${ear.isRight ? -angle : angle} ${ear.ox} 30)` });
      }

      api.set(patch, { fill: m.alpha(furLo, 0.55) });
      muzzleGrad.set([[0, m.lighter(muzzle, 0.2)], [1, muzzle]]);
      const brow = BROW[phase] || [0, 0, 0];
      brows.forEach((b, index) => {
        const y = b.y.to(35 + brow[2] - 2.2, now, anim);
        const r = b.rotation.to(brow[index], now, anim);
        api.set(b.node, {
          y, fill: furLo,
          transform: api.transform({ rotation: r, origin: [b.cx, y + 2.2] }),
        });
      });

      const asking = phase === "confirming";
      eyes.update(m, {
        phase: asking ? "listening" : phase,
        leftX: 38, rightX: 62, cy: 44,
        w: eyeW.to(asking ? 9 : 7.5, now, anim),
        h: eyeH.to(asking ? 10.5 : 8.5, now, anim),
        color: ink,
        glow: false,
      });
      glints.forEach((node) => api.show(node, asking));

      const ns = 1 + 0.12 * sv;
      api.set(noseScale, { transform: api.transform({ scale: ns, origin: [50, 54] }) });
      api.set(nose, { transform: api.transform({ y: -0.6 * sv }) });

      const pants = phase === "idle" || phase === "acting";
      api.show(panting, pants);
      if (pants) {
        api.set(panting, { transform: api.transform({ yScale: 0.75 + 0.35 * pv, origin: [50, 63.5] }) });
        tongueGrad.set([[0, m.darker(tongue, 0.12)], [1, tongue]]);
        api.set(tongueLine, { stroke: m.darker(tongue, 0.25) });
      }

      const speaking = phase === "speaking";
      api.show(talk, speaking);
      if (speaking) {
        const ry = 2 + 3.6 * m.speakPulse;
        const cy = 60.6 + ry;
        api.set(talkMouth, { cy, ry });
        api.set(talkTongue, { cy: cy + ry * 0.55, ry: ry * 0.45, fill: tongue });
      }

      api.set(lips, { d: speaking ? "M50,58 L50,60.6" : "M50,58 L50,62 M50,62 Q45,66 41.5,62.5 M50,62 Q55,66 58.5,62.5" });

      badge.update(m);
      zzz.update(m);
    },
  };
}
