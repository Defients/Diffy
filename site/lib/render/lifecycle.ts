/** Own one visible canvas loop. No frames run offscreen or in a hidden tab. */
export function observeCanvas(
  canvas: HTMLCanvasElement,
  draw: (dt: number, width: number, height: number, reduced: boolean) => void,
  options: { paused?: () => boolean; onSuspend?: () => void; fps?: number; stillWhenReduced?: boolean } = {},
): () => void {
  const media = matchMedia("(prefers-reduced-motion: reduce)");
  let width = Math.max(1, canvas.clientWidth);
  let height = Math.max(1, canvas.clientHeight);
  let visible = false;
  let raf = 0;
  let last = 0;
  let disposed = false;
  const render = (dt: number) => draw(dt, width, height, media.matches);
  const loop = (now: number) => {
    raf = 0;
    if (disposed || !visible || document.hidden || options.paused?.()) return;
    if (!last || now - last >= 1000 / (options.fps ?? 30) - 1) {
      const dt = last ? Math.min(0.05, (now - last) / 1000) : 0;
      last = now;
      render(dt);
    }
    raf = requestAnimationFrame(loop);
  };
  const restart = () => {
    cancelAnimationFrame(raf);
    raf = 0;
    last = 0;
    if (disposed || !visible || document.hidden || options.paused?.()) options.onSuspend?.();
    if (disposed || !visible || document.hidden) return;
    render(0);
    if (!options.paused?.() && !(options.stillWhenReduced && media.matches)) raf = requestAnimationFrame(loop);
  };
  const resize = new ResizeObserver(([entry]) => {
    if (Math.abs(width - entry.contentRect.width) > 1 || Math.abs(height - entry.contentRect.height) > 1) options.onSuspend?.();
    width = Math.max(1, entry.contentRect.width);
    height = Math.max(1, entry.contentRect.height);
    restart();
  });
  const intersection = new IntersectionObserver(([entry]) => {
    visible = entry.isIntersecting;
    restart();
  });
  resize.observe(canvas);
  intersection.observe(canvas);
  document.addEventListener("visibilitychange", restart);
  media.addEventListener("change", restart);
  // UI controls can request a redraw without remounting the simulation.
  canvas.addEventListener("habitat-change", restart);
  // A useful still frame is available even on restored scroll positions.
  render(0);
  return () => {
    disposed = true;
    cancelAnimationFrame(raf);
    resize.disconnect();
    intersection.disconnect();
    document.removeEventListener("visibilitychange", restart);
    media.removeEventListener("change", restart);
    canvas.removeEventListener("habitat-change", restart);
  };
}

export function canvasContext(canvas: HTMLCanvasElement, w: number, h: number, lite: boolean) {
  const dpr = Math.min(devicePixelRatio || 1, lite ? 1.25 : 1.75);
  const bw = Math.round(w * dpr), bh = Math.round(h * dpr);
  if (canvas.width !== bw || canvas.height !== bh) {
    canvas.width = bw;
    canvas.height = bh;
  }
  const ctx = canvas.getContext("2d");
  ctx?.setTransform(dpr, 0, 0, dpr, 0, 0);
  return ctx;
}
