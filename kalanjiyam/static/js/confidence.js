/* OCR confidence for a page, its boxes, and the lines inside each box.
 *
 * A missing score is always null and is shown as "no score", never as 0%. */

export const CONFIDENCE_LOW = 0.5;
export const CONFIDENCE_REVIEW = 0.75;

/** 'low' | 'mid' | 'high', or 'none' when there is no score. */
export function confidenceBand(score) {
  if (score == null) return 'none';
  if (score < CONFIDENCE_LOW) return 'low';
  return score < CONFIDENCE_REVIEW ? 'mid' : 'high';
}

/** Rounds down, so that only a perfect score reads 100%. */
export function formatConfidence(score) {
  return score == null ? '–' : `${Math.floor(score * 100 + 1e-9)}%`;
}

/** The OCR score of a block, or null if there is none to trust. */
export function blockConfidence(block) {
  if (!block || block.confidence == null || block.manually_edited) return null;
  // LLM runs used to store a placeholder 1.0 without any line scores
  const isPlaceholder = block.confidence === 1
    && !block.words?.length
    && String(block.source?.model || '').endsWith('/vllm');
  return isPlaceholder ? null : block.confidence;
}

function plainText(content) {
  return String(content || '')
    .replace(/<br\s*\/?>|<\/(?:tr|p|li|div|h[1-6])>/gi, '\n')
    .replace(/<[^<>]*>/g, ' ')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .replace(/&#(?:39|x27);/g, "'")
    .replace(/&nbsp;/g, ' ')
    .replace(/&amp;/g, '&');
}

/* Comparable form: no spaces, and the dandas and quotes that saving rewrites
 * mapped back to a single spelling. */
function compact(text) {
  return String(text || '')
    .normalize('NFC')
    .replace(/\s+/g, '')
    .replace(/॥/g, '||')
    .replace(/।/g, '|')
    .replace(/[“”]/g, '"')
    .replace(/[‘’]/g, "'");
}

function meanScore(items) {
  const weight = (item) => Math.max(1, compact(item.text).length);
  const total = items.reduce((sum, item) => sum + weight(item), 0);
  if (!total) return null;
  return items.reduce((sum, item) => sum + item.confidence * weight(item), 0) / total;
}

function linesFromGeometry(words) {
  const lines = [];
  words.forEach((word) => {
    const [, y1, , y2] = word.bbox;
    const center = (y1 + y2) / 2;
    const line = lines[lines.length - 1];
    if (line && center >= line.y1 && center <= line.y2) {
      line.words.push(word);
      line.y1 = Math.min(line.y1, y1);
      line.y2 = Math.max(line.y2, y2);
    } else {
      lines.push({ words: [word], y1, y2 });
    }
  });
  return lines.map((line) => line.words);
}

function linesFromText(content, words) {
  const lines = plainText(content)
    .split('\n')
    .map((text) => ({ text: compact(text), words: [] }))
    .filter((line) => line.text);
  let row = 0;
  let pos = 0;
  words.forEach((word) => {
    const needle = compact(word.text);
    if (!needle) return;
    for (let i = row; i < lines.length; i += 1) {
      const at = lines[i].text.indexOf(needle, i === row ? pos : 0);
      if (at !== -1) {
        lines[i].words.push(word);
        row = i;
        pos = at + needle.length;
        return;
      }
    }
  });
  return lines.map((line) => line.words).filter((line) => line.length);
}

/** [{ text, confidence }] for each line of a block, in reading order. */
export function blockLines(block) {
  if (blockConfidence(block) == null) return [];
  const words = (block.words || []).filter((w) => w && w.text && w.confidence != null);
  if (!words.length) return [];
  const hasGeometry = words.every((w) => Array.isArray(w.bbox) && w.bbox.length === 4);
  const lines = hasGeometry ? linesFromGeometry(words) : linesFromText(block.content, words);
  return lines.map((line) => ({
    text: line.map((w) => w.text).join(' '),
    confidence: meanScore(line),
  }));
}

/** Everything the confidence panel shows for one page. */
export function pageConfidence(doc) {
  const boxes = [...(doc?.blocks || [])]
    .sort((a, b) => (a.reading_order || 0) - (b.reading_order || 0))
    .map((block, i) => ({
      id: block.id,
      number: i + 1,
      type: block.type || 'paragraph',
      text: plainText(block.content).replace(/\s+/g, ' ').trim(),
      edited: !!block.manually_edited,
      confidence: blockConfidence(block),
      lines: blockLines(block),
    }));
  const scored = boxes.filter((box) => box.confidence != null);
  return { score: meanScore(scored), scored: scored.length, boxes };
}
