import {
  isMarkdownTable,
  plainTextToHtmlTable,
  documentToFlowHtml,
  documentToPlainText,
  escapeNonHtmlAngles,
  fromOcrPayload,
  blocksFromFlowHtml,
} from '@/page-document.js';
import { createRichEditor, getEditorContent, getEditorMarkdown, setEditorContent } from '@/rich-editor.js';

describe('Markdown Table Parsing and Rendering', () => {
  beforeEach(() => {
    document.body.innerHTML = '<div id="rich-editor"></div>';
  });

  test('isMarkdownTable detects various Markdown table patterns', () => {
    const standardTable = '| Header 1 | Header 2 |\n|---|---|\n| Cell 1 | Cell 2 |';
    expect(isMarkdownTable(standardTable)).toBe(true);

    const alignedTable = '| Header 1 | Header 2 |\n| :--- | ---: |\n| Cell 1 | Cell 2 |';
    expect(isMarkdownTable(alignedTable)).toBe(true);

    const nonTable = 'This is just some regular text with a | pipe in it.';
    expect(isMarkdownTable(nonTable)).toBe(false);

    const empty = '';
    expect(isMarkdownTable(empty)).toBe(false);
  });

  test('plainTextToHtmlTable generates valid HTML table with th and td', () => {
    const markdownTable = '| Name | Age | Formula |\n| :--- | :--- | :--- |\n| Alice | 30 | x = y^2 |\n| Bob | 25 | E = mc^2 |';
    const html = plainTextToHtmlTable(markdownTable);

    expect(html).toContain('<table class="ocr-detected-table">');
    expect(html).toContain('<th>Name</th>');
    expect(html).toContain('<th>Age</th>');
    expect(html).toContain('<th>Formula</th>');
    expect(html).toContain('<td>Alice</td>');
    expect(html).toContain('<td>30</td>');
    expect(html).toContain('<td>Bob</td>');
  });

  test('documentToFlowHtml transforms markdown tables into table markup with data-block-id', () => {
    const doc = {
      content_format: 'blocks',
      blocks: [
        {
          id: 'b1',
          type: 'paragraph',
          content: 'Introductory text.',
          reading_order: 1,
        },
        {
          id: 'b2',
          type: 'paragraph',
          content: '| Col A | Col B |\n|---|---|\n| Val 1 | Val 2 |',
          reading_order: 2,
        },
      ],
    };

    const flowHtml = documentToFlowHtml(doc);
    expect(flowHtml).toContain('<p data-block-id="b1">Introductory text.</p>');
    expect(flowHtml).toContain('<div class="ocr-detected-table-wrap" data-block-id="b2">');
    expect(flowHtml).toContain('<table class="ocr-detected-table">');
    expect(flowHtml).toContain('<th>Col A</th>');
    expect(flowHtml).toContain('<td>Val 1</td>');
  });

  test('fromOcrPayload sets type to table when payload text contains markdown table', () => {
    const payload = {
      text: '| Engine | Accuracy |\n|---|---|\n| Gemma | 98% |',
      page_width: 800,
      page_height: 1000,
    };

    const pageDoc = fromOcrPayload(payload);
    expect(pageDoc.blocks).toHaveLength(1);
    expect(pageDoc.blocks[0].type).toBe('table');
  });

  test('blocksFromFlowHtml extracts table blocks with preserved block IDs', () => {
    const html = '<p data-block-id="b1">Paragraph 1</p><table data-block-id="b2"><tr><th>Header</th></tr><tr><td>Data</td></tr></table>';
    const previousBlocks = [
      { id: 'b1', type: 'paragraph', bbox: [10, 10, 100, 50] },
      { id: 'b2', type: 'table', bbox: [10, 60, 200, 150] },
    ];

    const blocks = blocksFromFlowHtml(html, previousBlocks);
    expect(blocks).toHaveLength(2);
    expect(blocks[0].id).toBe('b1');
    expect(blocks[0].type).toBe('paragraph');
    expect(blocks[1].id).toBe('b2');
    expect(blocks[1].type).toBe('table');
    expect(blocks[1].content).toContain('<table');
  });

  test('createRichEditor mounts TipTap with Markdown extension and parses markdown tables', () => {
    const editor = createRichEditor('rich-editor', {
      content: '| Col 1 | Col 2 |\n|---|---|\n| Val 1 | Val 2 |',
    });

    const html = getEditorContent(editor);
    expect(html).toContain('<table');
    expect(html).toContain('<th');
    expect(html).toContain('Col 1');
    expect(html).toContain('<td');
    expect(html).toContain('Val 1');

    editor.destroy();
  });

  test('documentToFlowHtml includes figure blocks with img tags and skips decorative chrome', () => {
    const doc = {
      content_format: 'blocks',
      blocks: [
        { id: 'hdr', type: 'running-header', content: 'Chapter 1', reading_order: 1 },
        { id: 'empty-fig', type: 'figure', content: '[Figure]', reading_order: 2 },
        {
          id: 'fig1',
          type: 'figure',
          content: '<img class="max-w-full h-auto rounded-lg" src="/static/fig1.jpg">',
          reading_order: 3,
          bbox: [20, 40, 220, 180],
        },
        { id: 'p1', type: 'paragraph', content: 'Body text.', reading_order: 4 },
        { id: 'pg', type: 'page-number', content: '12', reading_order: 5 },
      ],
    };

    const flowHtml = documentToFlowHtml(doc);
    expect(flowHtml).not.toContain('Chapter 1');
    expect(flowHtml).not.toContain('[Figure]');
    expect(flowHtml).not.toContain('>12<');
    expect(flowHtml).toContain('<p data-block-id="fig1"><img class="max-w-full h-auto rounded-lg" src="/static/fig1.jpg"></p>');
    expect(flowHtml).toContain('<p data-block-id="p1">Body text.</p>');

    const editor = createRichEditor('rich-editor', { content: flowHtml });
    const roundTripped = blocksFromFlowHtml(getEditorContent(editor), doc.blocks);
    editor.destroy();

    expect(roundTripped).toHaveLength(2);
    expect(roundTripped[0].id).toBe('fig1');
    expect(roundTripped[0].type).toBe('figure');
    expect(roundTripped[0].bbox).toEqual([20, 40, 220, 180]);
    expect(roundTripped[0].content).toContain('<img');
    expect(roundTripped[0].content).toContain('/static/fig1.jpg');
    expect(roundTripped[1].id).toBe('p1');
    expect(roundTripped[1].type).toBe('paragraph');
  });

  test('blocksFromFlowHtml infers figure type for new image-only paragraphs', () => {
    const blocks = blocksFromFlowHtml(
      '<p><img src="/static/new.png"></p><p>Caption text</p>',
      [],
    );
    expect(blocks).toHaveLength(2);
    expect(blocks[0].type).toBe('figure');
    expect(blocks[0].content).toContain('/static/new.png');
    expect(blocks[1].type).toBe('paragraph');
  });

  test('documentToPlainText and documentToFlowHtml preserve angle-bracket placeholders', () => {
    const doc = {
      content_format: 'blocks',
      blocks: [
        {
          id: 'b1',
          type: 'paragraph',
          content: '<img src="/static/sig.png"> Sign: <Name of External Examiner>',
          reading_order: 1,
        },
      ],
    };

    expect(documentToPlainText(doc)).toBe('Sign: <Name of External Examiner>');
    const flowHtml = documentToFlowHtml(doc);
    expect(flowHtml).toContain('<img src="/static/sig.png">');
    expect(flowHtml).toContain('Sign: &lt;Name of External Examiner&gt;');
    expect(escapeNonHtmlAngles('<b>OK</b> <Name of External Examiner>')).toBe(
      '<b>OK</b> &lt;Name of External Examiner&gt;',
    );

    const editor = createRichEditor('rich-editor', { content: flowHtml });
    const roundTripped = blocksFromFlowHtml(getEditorContent(editor), doc.blocks);
    editor.destroy();

    expect(documentToPlainText({ content_format: 'blocks', blocks: roundTripped })).toBe(
      'Sign: <Name of External Examiner>',
    );
  });
});
