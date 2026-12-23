import HeaderEffects from '@/header-effects';

describe('HeaderEffects', () => {
  let originalMatchMedia;
  let originalInnerWidth;
  let originalScrollY;

  beforeEach(() => {
    originalMatchMedia = window.matchMedia;
    originalInnerWidth = window.innerWidth;
    originalScrollY = window.scrollY;

    Object.defineProperty(window, 'innerWidth', { configurable: true, value: 1000 });
    Object.defineProperty(window, 'scrollY', { configurable: true, value: 0 });
    window.matchMedia = jest.fn((query) => ({
      matches: query === '(hover: hover) and (pointer: fine)',
    }));
  });

  afterEach(() => {
    window.matchMedia = originalMatchMedia;
    Object.defineProperty(window, 'innerWidth', { configurable: true, value: originalInnerWidth });
    Object.defineProperty(window, 'scrollY', { configurable: true, value: originalScrollY });
    document.documentElement.classList.remove('scrolled');
    document.documentElement.style.removeProperty('--mx');
    document.documentElement.style.removeProperty('--edge');
  });

  test('toggles .scrolled class on scroll past threshold and cleans up on destroy', () => {
    const cleanup = HeaderEffects.init();
    expect(document.documentElement.classList.contains('scrolled')).toBe(false);

    Object.defineProperty(window, 'scrollY', { configurable: true, value: 24 });
    window.dispatchEvent(new Event('scroll'));
    expect(document.documentElement.classList.contains('scrolled')).toBe(true);

    Object.defineProperty(window, 'scrollY', { configurable: true, value: 0 });
    window.dispatchEvent(new Event('scroll'));
    expect(document.documentElement.classList.contains('scrolled')).toBe(false);

    cleanup();
  });

  test('updates --mx and --edge on pointermove near top and resets on pointerleave', () => {
    const cleanup = HeaderEffects.init();

    const moveNear = new MouseEvent('pointermove', { clientX: 250, clientY: 50 });
    document.dispatchEvent(moveNear);
    expect(document.documentElement.style.getPropertyValue('--mx')).toBe('25.0%');
    expect(document.documentElement.style.getPropertyValue('--edge')).toBe('1');

    const moveFar = new MouseEvent('pointermove', { clientX: 500, clientY: 300 });
    document.dispatchEvent(moveFar);
    expect(document.documentElement.style.getPropertyValue('--mx')).toBe('50.0%');
    expect(document.documentElement.style.getPropertyValue('--edge')).toBe('0');

    document.dispatchEvent(new MouseEvent('pointermove', { clientX: 600, clientY: 30 }));
    expect(document.documentElement.style.getPropertyValue('--edge')).toBe('1');
    document.dispatchEvent(new Event('pointerleave'));
    expect(document.documentElement.style.getPropertyValue('--edge')).toBe('0');

    cleanup();
    expect(document.documentElement.style.getPropertyValue('--mx')).toBe('');
    expect(document.documentElement.style.getPropertyValue('--edge')).toBe('');
  });

  test('skips pointer tracking when prefers-reduced-motion is enabled', () => {
    window.matchMedia = jest.fn((query) => ({
      matches: query === '(prefers-reduced-motion: reduce)' || query === '(hover: hover) and (pointer: fine)',
    }));

    const cleanup = HeaderEffects.init();
    document.dispatchEvent(new MouseEvent('pointermove', { clientX: 250, clientY: 50 }));

    expect(document.documentElement.style.getPropertyValue('--mx')).toBe('');
    expect(document.documentElement.style.getPropertyValue('--edge')).toBe('');

    cleanup();
  });
});
