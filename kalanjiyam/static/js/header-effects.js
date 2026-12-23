const SCROLL_THRESHOLD_PX = 8;
const EDGE_PROXIMITY_PX = 140;

function matchesMedia(query) {
  return Boolean(window.matchMedia && window.matchMedia(query).matches);
}

/**
 * Bind BharatGen-style header scroll state (`.scrolled`) and pointer-tracked
 * edge light (`--mx`, `--edge`) on the document root.
 * Returns a cleanup function that removes listeners and resets state.
 */
function init() {
  const root = document.documentElement;
  let isScrolled = null;

  function handleScroll() {
    const nextScrolled = window.scrollY > SCROLL_THRESHOLD_PX;
    if (nextScrolled !== isScrolled) {
      isScrolled = nextScrolled;
      root.classList.toggle('scrolled', nextScrolled);
    }
  }

  window.addEventListener('scroll', handleScroll, { passive: true });
  handleScroll();

  const canTrackPointer = matchesMedia('(hover: hover) and (pointer: fine)')
    && !matchesMedia('(prefers-reduced-motion: reduce)');

  let edgeLit = false;

  function setEdge(nextLit) {
    if (nextLit === edgeLit) return;
    edgeLit = nextLit;
    root.style.setProperty('--edge', nextLit ? '1' : '0');
  }

  function handlePointerMove(e) {
    if (e.pointerType && e.pointerType !== 'mouse') return;
    const vw = window.innerWidth;
    if (vw > 0) {
      root.style.setProperty('--mx', `${((e.clientX / vw) * 100).toFixed(1)}%`);
    }
    setEdge(e.clientY < EDGE_PROXIMITY_PX);
  }

  function handlePointerOut() {
    setEdge(false);
  }

  if (canTrackPointer) {
    document.addEventListener('pointermove', handlePointerMove, { passive: true });
    document.addEventListener('pointerleave', handlePointerOut);
    window.addEventListener('blur', handlePointerOut);
  }

  return () => {
    window.removeEventListener('scroll', handleScroll);
    root.classList.remove('scrolled');
    if (canTrackPointer) {
      document.removeEventListener('pointermove', handlePointerMove);
      document.removeEventListener('pointerleave', handlePointerOut);
      window.removeEventListener('blur', handlePointerOut);
      root.style.removeProperty('--mx');
      root.style.removeProperty('--edge');
    }
  };
}

export default { init };
