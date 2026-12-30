// A red thread, pinned to a file on the table and to its source below the answer.

const canvas = document.getElementById("threads");
const ctx = canvas.getContext("2d");
const still = matchMedia("(prefers-reduced-motion: reduce)");
let beams = [], waiting = 0;

// It runs through these points of the page
export function thread(points, { delay = 0, time = 650, onArrive } = {}) {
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
    b.points.forEach((p, i) => {
      if (!i) return line.moveTo(p.x, p.y);
      const next = b.points[i + 1];
      if (next) line.arcTo(p.x, p.y, next.x, next.y, 12); else line.lineTo(p.x, p.y);
    });
    const reached = whole * Math.min(1, 1 - (1 - t) ** 3);
    ctx.globalAlpha = t < 1 ? 1 : Math.min(1, Math.max(0, 1 - (t - 2.5) * 1.5));
    ctx.lineCap = "round";
    for (const [width, colour] of [[4, "#7d2013"], [2.2, "#e2553c"]]) {
      ctx.lineWidth = width;
      ctx.strokeStyle = colour;
      ctx.setLineDash([reached, whole + 1]);
      ctx.stroke(line);
    }
    const [pin, end] = [b.points[0], b.points.at(-1)];
    ctx.setLineDash([]);
    for (const p of t < 1 ? [pin] : [pin, end]) {
      ctx.beginPath();
      ctx.arc(p.x, p.y, 5, 0, 7);
      ctx.fillStyle = "#e2553c";
      ctx.fill();
      ctx.beginPath();
      ctx.arc(p.x - 1.5, p.y - 1.5, 1.5, 0, 7);
      ctx.fillStyle = "#ffd9c9";
      ctx.fill();
    }
  }
  ctx.globalAlpha = 1;
  beams = beams.filter((b) => (now - b.start) / b.time < 3.2);
  waiting = beams.length ? requestAnimationFrame(draw) : 0;
}
