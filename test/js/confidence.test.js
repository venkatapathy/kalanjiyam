import {
  blockConfidence, blockLines, confidenceBand, formatConfidence, pageConfidence,
} from '../../kalanjiyam/static/js/confidence.js';

test('bands and formatting keep "no score" apart from zero', () => {
  expect([null, 0, 0.49, 0.5, 0.74, 0.75, 1].map(confidenceBand))
    .toEqual(['none', 'low', 'low', 'mid', 'mid', 'high', 'high']);
  expect(formatConfidence(null)).toBe('–');
  expect(formatConfidence(0)).toBe('0%');
  expect(formatConfidence(0.29)).toBe('29%');
  expect(formatConfidence(0.9996)).toBe('99%');
  expect(formatConfidence(1)).toBe('100%');
});

test('ignores edited blocks and the old LLM placeholder', () => {
  expect(blockConfidence({ confidence: 0.4, manually_edited: true })).toBeNull();
  expect(blockConfidence({ confidence: 1, source: { model: 'patram/vllm' } })).toBeNull();
  expect(blockConfidence({ confidence: 1, source: { model: 'surya/0.6' } })).toBe(1);
  expect(blockConfidence({ confidence: 1, source: { model: 'patram/vllm' }, words: [{ text: 'a', confidence: 1 }] })).toBe(1);
});

test('matches line-level scores to text whose dandas were rewritten', () => {
  const lines = blockLines({
    content: 'रामः । सीता ॥\nsecond line',
    confidence: 0.8,
    words: [
      { text: 'रामः | सीता ||', confidence: 0.6 },
      { text: 'second line', confidence: 0.9 },
    ],
  });
  expect(lines.map((l) => l.confidence)).toEqual([0.6, 0.9]);
});

test('groups words into lines by text, tolerating missing words', () => {
  const lines = blockLines({
    content: 'aa bb cc\ndd ee',
    confidence: 0.8,
    words: [
      { text: 'aa', confidence: 0.4 },
      { text: 'cc', confidence: 0.6 },
      { text: 'dd', confidence: 1 },
    ],
  });
  expect(lines).toHaveLength(2);
  expect(lines[0].text).toBe('aa cc');
  expect(lines[0].confidence).toBeCloseTo(0.5);
  expect(lines[1].confidence).toBe(1);
});

test('groups words into printed lines by geometry when content is reflowed', () => {
  const lines = blockLines({
    content: 'one two three',
    confidence: 0.8,
    words: [
      { text: 'one', confidence: 0.9, bbox: [0, 0, 30, 20] },
      { text: 'two', confidence: 0.7, bbox: [40, 2, 70, 21] },
      { text: 'three', confidence: 0.5, bbox: [0, 30, 50, 50] },
    ],
  });
  expect(lines.map((l) => l.text)).toEqual(['one two', 'three']);
  expect(lines[0].confidence).toBeCloseTo(0.8);
});

test('scores table rows', () => {
  const lines = blockLines({
    type: 'table',
    content: '<table><tr><td>A</td><td>B</td></tr><tr><td>1</td><td>2</td></tr></table>',
    confidence: 0.8,
    words: [{ text: 'A B', confidence: 0.9 }, { text: '1 2', confidence: 0.3 }],
  });
  expect(lines.map((l) => l.confidence)).toEqual([0.9, 0.3]);
});

test('page score is weighted by text length and skips unscored boxes', () => {
  const page = pageConfidence({
    blocks: [
      { id: 'b', reading_order: 2, content: 'a', confidence: 0.2 },
      { id: 'a', reading_order: 1, content: 'aaa', confidence: 1, words: [] },
      { id: 'f', reading_order: 3, type: 'figure', content: '', confidence: null },
      { id: 'e', reading_order: 4, content: 'typed', confidence: 0.1, manually_edited: true },
    ],
  });
  expect(page.boxes.map((b) => b.id)).toEqual(['a', 'b', 'f', 'e']);
  expect(page.score).toBeCloseTo(0.8);
  expect(page.scored).toBe(2);
  expect(pageConfidence({ blocks: [] }).score).toBeNull();
  expect(pageConfidence(null).boxes).toEqual([]);
});
