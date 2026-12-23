import AmbientParticles, { mountAmbientParticles } from '@/ambient-particles';

describe('AmbientParticles', () => {
  let mockCtx;
  let originalGetContext;
  let originalMatchMedia;
  let originalIntersectionObserver;
  let originalResizeObserver;
  let originalRAF;
  let originalCAF;
  let originalDPR;
  let intersectionCallback;
  let resizeCallback;
  let rafQueue;
  let ioDisconnect;
  let roDisconnect;

  function createFooter(width = 1040, height = 300) {
    document.body.innerHTML = `
      <footer class="site-foot" data-ambient="dark">
        <div class="wrap">Footer content</div>
      </footer>
    `;
    const footer = document.querySelector('[data-ambient="dark"]');
    Object.defineProperty(footer, 'clientWidth', { configurable: true, value: width });
    Object.defineProperty(footer, 'clientHeight', { configurable: true, value: height });
    footer.getBoundingClientRect = () => ({
      left: 0,
      top: 0,
      width,
      height,
      right: width,
      bottom: height,
    });
    return footer;
  }

  beforeEach(() => {
    mockCtx = {
      clearRect: jest.fn(),
      setTransform: jest.fn(),
      beginPath: jest.fn(),
      arc: jest.fn(),
      fill: jest.fn(),
      fillStyle: '',
    };

    originalGetContext = HTMLCanvasElement.prototype.getContext;
    HTMLCanvasElement.prototype.getContext = jest.fn(() => mockCtx);

    originalDPR = window.devicePixelRatio;
    Object.defineProperty(window, 'devicePixelRatio', { configurable: true, value: 3 });

    originalMatchMedia = window.matchMedia;
    window.matchMedia = jest.fn(() => ({ matches: false }));

    ioDisconnect = jest.fn();
    originalIntersectionObserver = window.IntersectionObserver;
    window.IntersectionObserver = jest.fn((cb) => {
      intersectionCallback = cb;
      return {
        observe: jest.fn(),
        disconnect: ioDisconnect,
      };
    });

    roDisconnect = jest.fn();
    originalResizeObserver = window.ResizeObserver;
    window.ResizeObserver = jest.fn((cb) => {
      resizeCallback = cb;
      return {
        observe: jest.fn(),
        disconnect: roDisconnect,
      };
    });

    rafQueue = [];
    originalRAF = window.requestAnimationFrame;
    originalCAF = window.cancelAnimationFrame;
    window.requestAnimationFrame = jest.fn((cb) => {
      rafQueue.push(cb);
      return rafQueue.length;
    });
    window.cancelAnimationFrame = jest.fn();
  });

  afterEach(() => {
    HTMLCanvasElement.prototype.getContext = originalGetContext;
    Object.defineProperty(window, 'devicePixelRatio', { configurable: true, value: originalDPR });
    window.matchMedia = originalMatchMedia;
    window.IntersectionObserver = originalIntersectionObserver;
    window.ResizeObserver = originalResizeObserver;
    window.requestAnimationFrame = originalRAF;
    window.cancelAnimationFrame = originalCAF;
  });

  test('mounts an aria-hidden canvas scaled to DPR capped at 2 and populates area-scaled particles', () => {
    const footer = createFooter(1040, 260); // 1040 * 260 / 5200 = 52 particles
    const cleanup = AmbientParticles.init();

    const canvas = footer.querySelector('canvas.ambient');
    expect(canvas).not.toBeNull();
    expect(footer.firstChild).toBe(canvas);
    expect(canvas.getAttribute('aria-hidden')).toBe('true');
    expect(canvas.width).toBe(2080);
    expect(canvas.height).toBe(520);
    expect(canvas.style.width).toBe('1040px');
    expect(canvas.style.height).toBe('260px');
    expect(mockCtx.setTransform).toHaveBeenCalledWith(2, 0, 0, 2, 0, 0);

    // Trigger intersection -> draw one animation frame
    intersectionCallback([{ isIntersecting: true }]);
    expect(window.requestAnimationFrame).toHaveBeenCalledTimes(1);
    rafQueue[0](100);

    expect(mockCtx.clearRect).toHaveBeenCalledWith(0, 0, 1040, 260);
    expect(mockCtx.arc).toHaveBeenCalledTimes(52);

    cleanup();
  });

  test('pauses animation when off-screen and caps particles at 220', () => {
    createFooter(2000, 1000); // 2,000,000 / 5200 > 220 -> capped at 220
    const cleanup = AmbientParticles.init();

    intersectionCallback([{ isIntersecting: true }]);
    expect(window.requestAnimationFrame).toHaveBeenCalledTimes(1);
    rafQueue[0](16);
    expect(mockCtx.arc).toHaveBeenCalledTimes(220);

    intersectionCallback([{ isIntersecting: false }]);
    expect(window.cancelAnimationFrame).toHaveBeenCalled();

    cleanup();
  });

  test('renders a single static frame and skips rAF when prefers-reduced-motion is enabled', () => {
    window.matchMedia = jest.fn(() => ({ matches: true }));
    createFooter(520, 200); // 520 * 200 / 5200 = 20 particles

    const cleanup = AmbientParticles.init();

    expect(window.requestAnimationFrame).not.toHaveBeenCalled();
    expect(window.IntersectionObserver).not.toHaveBeenCalled();
    expect(mockCtx.arc).toHaveBeenCalledTimes(20);

    cleanup();
  });

  test('responds to container resize and pointer interaction', () => {
    const footer = createFooter(520, 200);
    const instance = mountAmbientParticles(footer);

    // Calling mount again returns the same instance without adding a second canvas
    expect(mountAmbientParticles(footer)).toBe(instance);
    expect(footer.querySelectorAll('canvas.ambient')).toHaveLength(1);

    intersectionCallback([{ isIntersecting: true }]);
    rafQueue[0](16);
    rafQueue[1](32);

    footer.dispatchEvent(new MouseEvent('pointermove', { clientX: 100, clientY: 100 }));
    rafQueue[2](48);
    footer.dispatchEvent(new MouseEvent('pointerleave'));

    // Resize container
    Object.defineProperty(footer, 'clientWidth', { configurable: true, value: 1040 });
    Object.defineProperty(footer, 'clientHeight', { configurable: true, value: 260 });
    resizeCallback();

    expect(instance.canvas.width).toBe(2080);
    expect(instance.canvas.height).toBe(520);

    instance.destroy();
  });

  test('cleans up listeners, observers, animation frames, and canvas on destroy', () => {
    const footer = createFooter(520, 200);
    const removeWindowSpy = jest.spyOn(window, 'removeEventListener');
    const removeFooterSpy = jest.spyOn(footer, 'removeEventListener');

    const instance = mountAmbientParticles(footer);
    intersectionCallback([{ isIntersecting: true }]);
    instance.destroy();

    expect(window.cancelAnimationFrame).toHaveBeenCalled();
    expect(ioDisconnect).toHaveBeenCalled();
    expect(roDisconnect).toHaveBeenCalled();
    expect(removeWindowSpy).toHaveBeenCalledWith('resize', expect.any(Function));
    expect(removeFooterSpy).toHaveBeenCalledWith('pointermove', expect.any(Function));
    expect(removeFooterSpy).toHaveBeenCalledWith('pointerleave', expect.any(Function));
    expect(footer.querySelector('canvas.ambient')).toBeNull();

    removeWindowSpy.mockRestore();
    removeFooterSpy.mockRestore();
  });
});
