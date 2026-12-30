// Light that travels over the page: from the question to the board, and from the board to the sources.

const canvas = document.getElementById("sparks");
const ctx = canvas.getContext("2d");
const still = matchMedia("(prefers-reduced-motion: reduce)");
let beams = [], waiting = 0;

// A beam runs through these points of the page, like a wire
export function beam(points, { delay = 0, time = 650, onArrive } = {}) {
  if (still.matches || document.hidden) return onArrive?.();
  beams.push({
    points, start: performance.now() + delay, time, onArrive,
  });
  waiting ||= requestAnimationFrame(draw);
}

export const middle = (el) => {
  const box = el.getBoundingClientRect();
  return { x: box.left + box.width / 2, y: box.top + box.height / 2, top: box.top, bottom: box.bottom, left: box.left };
};

function draw(now) {
  const sharp = devicePixelRatio || 1;
  const [w, h] = [innerWidth * sharp, innerHeight * sharp];
  if (canvas.width !== w || canvas.height !== h) Object.assign(canvas, { width: w, height: h });
  ctx.setTransform(sharp, 0, 0, sharp, 0, 0);
  ctx.clearRect(0, 0, innerWidth, innerHeight);
  for (const b of beams) {
    const t = (now - b.start) / b.time;
    if (t < 0) continue;
    if (t >= 1 && !b.done) { b.done = true; b.onArrive?.(); }
    const lengths = b.points.slice(1).map((p, i) => Math.hypot(p.x - b.points[i].x, p.y - b.points[i].y));
    const whole = lengths.reduce((a, n) => a + n, 0);
    const line = new Path2D();
    b.points.forEach((p, i) => (i ? line.lineTo(p.x, p.y) : line.moveTo(p.x, p.y)));
    const reached = whole * Math.min(1, 1 - (1 - t) ** 3);
    ctx.globalAlpha = t < 1 ? 1 : Math.max(0, 1 - (t - 1) * 0.9);
    // a wide faint line, then a thin bright one, then the white head
    for (const [width, colour] of [[9, "rgb(57 255 20 / .16)"], [2, "#39ff14"]]) {
      ctx.lineWidth = width;
      ctx.strokeStyle = colour;
      ctx.setLineDash([reached, whole + 1]);
      ctx.stroke(line);
    }
    if (t < 1) {
      ctx.lineWidth = 4;
      ctx.strokeStyle = "#f4f8f3";
      ctx.setLineDash([14, whole + 20]);
      ctx.lineDashOffset = -Math.max(0, reached - 14);
      ctx.stroke(line);
      ctx.lineDashOffset = 0;
    }
  }
  ctx.globalAlpha = 1;
  beams = beams.filter((b) => (now - b.start) / b.time < 2.1);
  waiting = beams.length ? requestAnimationFrame(draw) : 0;
}
