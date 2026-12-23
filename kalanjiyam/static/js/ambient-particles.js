const DARK_PALETTE = ['255,255,255', '255,255,255', '245,146,34', '190,214,240'];
const LIGHT_PALETTE = ['5,83,156', '47,120,192', '245,146,34', '200,106,12', '127,176,222'];
const OFF_SCREEN_COORD = -1e4;

const mountedInstances = new WeakMap();

/** Deterministic LCG PRNG matching BharatGen's seeded particle distribution. */
function createRng(seed) {
  let s = Math.abs(Math.floor(seed)) % 4294967296;
  return () => {
    s = (s * 1664525 + 1013904223) % 4294967296;
    return s / 4294967296;
  };
}

function fitCanvas(canvas, width, height) {
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  canvas.width = Math.round(width * dpr);
  canvas.height = Math.round(height * dpr);
  canvas.style.width = `${width}px`;
  canvas.style.height = `${height}px`;
  const ctx = canvas.getContext('2d');
  if (ctx && typeof ctx.setTransform === 'function') {
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }
  return ctx;
}

/**
 * Mount a pointer-attracting ambient particle canvas inside `container`.
 * Returns a cleanup handle `{ canvas, destroy }`.
 */
export function mountAmbientParticles(container) {
  if (!container) return null;
  if (mountedInstances.has(container)) {
    return mountedInstances.get(container);
  }

  const dark = container.getAttribute('data-ambient') !== 'light';
  const reduced = Boolean(
    window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches,
  );

  const canvas = document.createElement('canvas');
  canvas.className = 'ambient';
  canvas.setAttribute('aria-hidden', 'true');
  container.insertBefore(canvas, container.firstChild);

  const rand = createRng(dark ? 7 : 11);
  const palette = dark ? DARK_PALETTE : LIGHT_PALETTE;

  let ctx = null;
  let width = 0;
  let height = 0;
  let rafId = 0;
  let running = false;
  let lastTime = 0;
  let pointerX = OFF_SCREEN_COORD;
  let pointerY = OFF_SCREEN_COORD;
  let dots = [];

  function layout() {
    width = container.clientWidth;
    height = container.clientHeight;
    ctx = fitCanvas(canvas, width, height);
    const count = Math.round(Math.min(220, (width * height) / (dark ? 5200 : 4200)));
    dots = [];
    for (let i = 0; i < count; i += 1) {
      dots.push({
        x: rand() * width,
        y: rand() * height,
        a: rand() * 6.28,
        s: 0.06 + rand() * 0.14,
        r: 1.1 + rand() * 1.4,
        c: palette[Math.floor(rand() * palette.length)],
        o: (dark ? 0.12 : 0.1) + rand() * (dark ? 0.22 : 0.2),
        ph: rand() * 6.28,
      });
    }
  }

  function draw(now, dt) {
    if (!ctx) return;
    ctx.clearRect(0, 0, width, height);
    for (let i = 0; i < dots.length; i += 1) {
      const d = dots[i];
      if (dt) {
        d.a += Math.sin(now * 0.0002 + d.ph) * 0.004;
        d.x += Math.cos(d.a) * d.s * dt * 0.06;
        d.y += Math.sin(d.a) * d.s * dt * 0.06;
        const dx = pointerX - d.x;
        const dy = pointerY - d.y;
        const dist = Math.sqrt(dx * dx + dy * dy);
        if (dist > 0 && dist < 140) {
          d.x += (dx / dist) * 0.25;
          d.y += (dy / dist) * 0.25;
        }
        if (d.x < -10) d.x = width + 10;
        if (d.x > width + 10) d.x = -10;
        if (d.y < -10) d.y = height + 10;
        if (d.y > height + 10) d.y = -10;
      }
      const pdx = pointerX - d.x;
      const pdy = pointerY - d.y;
      const near = Math.max(0, 1 - Math.sqrt(pdx * pdx + pdy * pdy) / 160);
      ctx.fillStyle = `rgba(${d.c},${Math.min(0.85, d.o + near * 0.45).toFixed(3)})`;
      ctx.beginPath();
      ctx.arc(d.x, d.y, d.r + near * 1.2, 0, Math.PI * 2);
      ctx.fill();
    }
  }

  function frame(now) {
    if (!running) return;
    const dt = lastTime ? Math.min(50, now - lastTime) : 16;
    lastTime = now;
    draw(now, dt);
    rafId = window.requestAnimationFrame(frame);
  }

  function start() {
    if (running || reduced) return;
    running = true;
    lastTime = 0;
    rafId = window.requestAnimationFrame(frame);
  }

  function stop() {
    running = false;
    if (rafId) {
      window.cancelAnimationFrame(rafId);
      rafId = 0;
    }
  }

  function handleResize() {
    if (container.clientWidth === width && container.clientHeight === height) return;
    layout();
    if (reduced) {
      draw(0, 0);
    }
  }

  function handlePointerMove(e) {
    const rect = container.getBoundingClientRect();
    pointerX = e.clientX - rect.left;
    pointerY = e.clientY - rect.top;
  }

  function handlePointerLeave() {
    pointerX = OFF_SCREEN_COORD;
    pointerY = OFF_SCREEN_COORD;
  }

  layout();

  window.addEventListener('resize', handleResize);
  container.addEventListener('pointermove', handlePointerMove);
  container.addEventListener('pointerleave', handlePointerLeave);

  let resizeObserver = null;
  if (typeof window.ResizeObserver === 'function') {
    resizeObserver = new window.ResizeObserver(handleResize);
    resizeObserver.observe(container);
  }

  let intersectionObserver = null;
  if (reduced) {
    draw(0, 0);
  } else if (typeof window.IntersectionObserver === 'function') {
    intersectionObserver = new window.IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            start();
          } else {
            stop();
          }
        });
      },
      { threshold: 0.05 },
    );
    intersectionObserver.observe(container);
  } else {
    start();
  }

  function destroy() {
    stop();
    if (intersectionObserver) {
      intersectionObserver.disconnect();
      intersectionObserver = null;
    }
    if (resizeObserver) {
      resizeObserver.disconnect();
      resizeObserver = null;
    }
    window.removeEventListener('resize', handleResize);
    container.removeEventListener('pointermove', handlePointerMove);
    container.removeEventListener('pointerleave', handlePointerLeave);
    if (canvas.parentNode) {
      canvas.parentNode.removeChild(canvas);
    }
    mountedInstances.delete(container);
  }

  const instance = { canvas, destroy };
  mountedInstances.set(container, instance);
  return instance;
}

/**
 * Initialize ambient particle canvases on all `[data-ambient]` elements under `root`.
 * Returns a cleanup function that tears down every mounted instance.
 */
function init(root = document) {
  const instances = Array.from(root.querySelectorAll('[data-ambient]'))
    .map((el) => mountAmbientParticles(el))
    .filter(Boolean);

  return () => {
    instances.forEach((instance) => instance.destroy());
  };
}

export default { init, mount: mountAmbientParticles };
