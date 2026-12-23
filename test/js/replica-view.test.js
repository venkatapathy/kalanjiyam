import { resolveVerticalOverlaps } from '../../kalanjiyam/static/js/page-document.js';
import { ReplicaView } from '../../kalanjiyam/static/js/replica-view.js';

describe('resolveVerticalOverlaps', () => {
  test('pushes down vertically overlapping blocks while keeping columns side-by-side', () => {
    const rects = [
      [40, 40, 550, 140],
      [40, 110, 280, 190],
      [310, 110, 550, 190],
      [40, 180, 280, 240],
    ];
    const resolved = resolveVerticalOverlaps(rects, { minGap: 2 });

    expect(resolved[0]).toEqual([40, 40, 550, 140]);
    expect(resolved[1]).toEqual([40, 142, 280, 222]);
    expect(resolved[2]).toEqual([310, 142, 550, 222]);
    expect(resolved[3]).toEqual([40, 224, 280, 284]);
  });

  test('does not shift non-overlapping blocks', () => {
    const rects = [
      [50, 50, 900, 150],
      [50, 150, 900, 250],
    ];
    const resolved = resolveVerticalOverlaps(rects, { minGap: 2 });
    expect(resolved).toEqual(rects);
  });
});

describe('ReplicaView overlap resolution', () => {
  beforeEach(() => {
    document.body.innerHTML = '<div id="replica-root"></div>';
    localStorage.clear();
  });

  test('expands overflowing block and pushes colliding block below without marking initial render edited', () => {
    const container = document.getElementById('replica-root');
    const view = new ReplicaView(container);

    const doc = {
      page_width: 1000,
      page_height: 1000,
      blocks: [
        {
          id: 'b1',
          type: 'paragraph',
          bbox: [50, 100, 950, 150],
          content: 'Long translated text that needs more height',
          reading_order: 1,
          manually_edited: false,
        },
        {
          id: 'b2',
          type: 'paragraph',
          bbox: [50, 160, 950, 220],
          content: 'Next paragraph below',
          reading_order: 2,
          manually_edited: false,
        },
      ],
    };

    view.setDocument(doc, true);

    const page = container.querySelector('.ocr-replica-page');
    const el1 = container.querySelector('[data-block-id="b1"]');
    const el2 = container.querySelector('[data-block-id="b2"]');

    Object.defineProperty(page, 'clientHeight', { configurable: true, value: 1000 });
    Object.defineProperty(el1, 'clientHeight', { configurable: true, value: 50 });
    Object.defineProperty(el1, 'scrollHeight', { configurable: true, value: 120 });
    Object.defineProperty(el2, 'clientHeight', { configurable: true, value: 60 });
    Object.defineProperty(el2, 'scrollHeight', { configurable: true, value: 60 });

    const expanded = view.adjustBlockHeightToContent('b1', { markEdited: false, reflow: true });
    expect(expanded).toBe(true);

    // b1 expanded from y2=150 to y2=220 and was NOT marked manually_edited
    expect(view.document.blocks[0].bbox[3]).toBe(220);
    expect(view.document.blocks[0].manually_edited).toBe(false);

    // b2 was pushed below b1's new bottom (220 + gap >= 222) and preserved its 60px height
    expect(view.document.blocks[1].bbox[1]).toBeGreaterThanOrEqual(222);
    expect(view.document.blocks[1].bbox[3] - view.document.blocks[1].bbox[1]).toBe(60);
    expect(parseFloat(el2.style.top)).toBeGreaterThanOrEqual(22.2);
  });
});
