/**
 * Tool Registry
 * 所有工具的声明式定义：分组、接受的文件类型、接口、参数与结果说明。
 * 文字不写在这里：名称、说明、字段标签等按 id 从语言表读取（见 decorate()），切换语言后立即生效。
 */

import { formatBytes } from './utils/file-helper.js';
import { t } from './i18n/index.js';

export const PDF = ['.pdf'];
export const IMAGES = ['.png', '.jpg', '.jpeg', '.bmp', '.webp', '.tif', '.tiff'];
export const OFFICE = ['.doc', '.docx', '.rtf', '.odt', '.wps', '.xls', '.xlsx', '.xlsm', '.csv', '.ods', '.et', '.ppt', '.pptx', '.odp', '.dps'];
export const WORD_DOCS = ['.docx', '.doc', '.wps', '.rtf'];
export const WATERMARK_DOCS = ['.pdf', ...WORD_DOCS];
export const OOXML = ['.docx', '.xlsx', '.xlsm', '.pptx'];
export const OFFICE_ALL = ['.docx', '.xlsx', '.xlsm', '.pptx', '.doc', '.xls', '.ppt'];
export const TEXT_DOCS = ['.pdf', '.docx', '.xlsx', '.xlsm', '.pptx', '.txt', '.md', '.csv'];
export const OFD = ['.ofd'];
export const INVOICES = ['.pdf', '.ofd', ...IMAGES];

export const GROUPS = ['from-pdf', 'to-pdf', 'pages', 'edit', 'mark', 'security', 'recognize', 'daily'].map((id) => ({
  id,
  get name() { return t(`group.${id}.name`); },
  get desc() { return t(`group.${id}.desc`); },
}));

/*
 * 字段：name / type / default / required / advanced；
 * hint、placeholder 为 true 时从语言表取 field.<工具>.<字段>.hint / .placeholder；
 * options 只写取值，显示文字为 field.<工具>.<字段>.<取值>；localDefault 表示默认值也随语言变化。
 */
const TOOL_DEFS = [
  // ---------- PDF 转出 ----------
  {
    id: 'pdf-to-word', group: 'from-pdf', icon: 'W',
    accept: PDF, endpoint: '/api/convert/pdf-to-docx', output: '.docx',
    info: (r) => t(r.method === 'ocr' ? 'info.pdf-to-word.ocr' : 'info.pdf-to-word.layout'),
    fields: [
      { name: 'mode', type: 'segmented', default: 'auto', hint: true, options: ['auto', 'layout', 'ocr'] },
      { name: 'start_page', hint: true, type: 'number', advanced: true },
      { name: 'end_page', hint: true, type: 'number', advanced: true },
    ],
  },
  {
    id: 'pdf-to-excel', group: 'from-pdf', icon: 'X',
    accept: PDF, endpoint: '/api/convert/pdf-to-xlsx', output: '.xlsx',
    info: (r) => t('info.pdf-to-excel', { n: r.table_count }),
  },
  {
    id: 'pdf-to-ppt', group: 'from-pdf', icon: 'P',
    accept: PDF, endpoint: '/api/convert/pdf-to-pptx', output: '.pptx',
    info: (r) => t('info.pdf-to-ppt', { n: r.slides_count }),
  },
  {
    id: 'pdf-to-images', group: 'from-pdf', icon: '▣',
    accept: PDF, endpoint: '/api/pdf/to-images', output: '.zip',
    fields: [{ name: 'dpi', type: 'segmented', default: '200', options: ['150', '200', '300'] }],
    info: (r) => t('info.pdf-to-images', { n: r.image_count }),
  },
  {
    id: 'pdf-to-long-image', group: 'from-pdf', icon: '▯',
    accept: PDF, endpoint: '/api/convert/pdf-to-long-image', output: '.png',
    fields: [{ name: 'dpi', type: 'segmented', default: '150', options: ['100', '150', '200'] }],
    info: (r) => t('info.pdf-to-long-image', { n: r.page_count }),
  },
  {
    id: 'pdf-to-text', group: 'from-pdf', icon: 'T',
    accept: PDF, endpoint: '/api/convert/pdf-to-txt', output: '.txt',
    info: (r) => t(r.ocr_pages ? 'info.pdf-to-text.ocr' : 'info.pdf-to-text', { n: r.char_count, ocr: r.ocr_pages }),
  },

  // ---------- 转为 PDF ----------
  {
    id: 'office-to-pdf', group: 'to-pdf', icon: '⇢',
    accept: OFFICE, endpoint: '/api/convert/office-to-pdf', output: '.pdf', requires: 'office_to_pdf',
    info: (r) => t('info.office-to-pdf', { engine: ({ libreoffice: 'LibreOffice', msoffice: 'Microsoft Office', wps: 'WPS' })[r.engine] || r.engine }),
  },
  {
    id: 'images-to-pdf', group: 'to-pdf', icon: '⊞',
    accept: IMAGES, endpoint: '/api/pdf/from-images', output: '.pdf', mode: 'many', fileField: 'files', minFiles: 1,
    info: (r) => t('info.pages', { n: r.page_count }),
  },
  {
    id: 'ofd-to-pdf', group: 'to-pdf', icon: 'O',
    accept: OFD, endpoint: '/api/convert/ofd-to-pdf', output: '.pdf',
    info: (r) => t(r.seals ? 'info.ofd-to-pdf.seals' : 'info.pages', { n: r.page_count, seals: r.seals }),
  },

  // ---------- 页面整理 ----------
  {
    id: 'merge', group: 'pages', icon: '⧉',
    accept: PDF, endpoint: '/api/pdf/merge', output: '.pdf', mode: 'many', fileField: 'files', minFiles: 2,
    info: (r) => t('info.merge', { files: r.input_count, pages: r.total_pages }),
  },
  {
    id: 'split', group: 'pages', icon: '✂',
    accept: PDF, endpoint: '/api/pdf/split', output: '.zip',
    info: (r) => t('info.split', { n: r.file_count }),
  },
  {
    id: 'extract', group: 'pages', icon: '⇱',
    accept: PDF, endpoint: '/api/pdf/extract', output: '.pdf', thumbs: 'pages',
    fields: [{ name: 'pages', type: 'text', required: true, hint: 'pagesHint', placeholder: true }],
    info: (r) => t('info.extract', { n: r.pages_extracted }),
  },
  {
    id: 'delete-pages', group: 'pages', icon: '⌫',
    accept: PDF, endpoint: '/api/pdf/delete-pages', output: '.pdf', thumbs: 'pages',
    fields: [{ name: 'pages', type: 'text', required: true, hint: 'pagesHint', placeholder: true }],
    info: (r) => t('info.delete-pages', { n: r.remaining_pages }),
  },
  {
    id: 'rotate', group: 'pages', icon: '↻',
    accept: PDF, endpoint: '/api/pdf/rotate', output: '.pdf', thumbs: 'pages',
    fields: [
      { name: 'angle', type: 'segmented', default: '90', options: ['90', '180', '270'] },
      { name: 'pages', type: 'text', hint: true, placeholder: true },
    ],
    info: (r) => t('info.rotate', { n: r.rotated_count }),
  },
  {
    id: 'resize', group: 'pages', icon: '⤢',
    accept: PDF, endpoint: '/api/pdf/resize', output: '.pdf', thumbs: 'pages', replaceable: true,
    fields: [
      { name: 'size', type: 'select', default: 'A4', options: ['A4', 'A3', 'A5', 'B5', 'Letter', 'Legal', 'custom'] },
      { name: 'orientation', type: 'segmented', default: 'auto', options: ['auto', 'portrait', 'landscape'] },
      { name: 'fit', type: 'segmented', default: 'fit', hint: true, options: ['fit', 'fill', 'none'] },
      { name: 'pages', type: 'text', hint: true, placeholder: true },
      { name: 'width_mm', type: 'number', hint: true, advanced: true },
      { name: 'height_mm', type: 'number', advanced: true },
      { name: 'margin_mm', type: 'number', hint: true, advanced: true },
    ],
    info: (r) => t('info.resize', { n: r.resized_count, size: r.size }),
  },
  {
    id: 'crop', group: 'pages', icon: '⌗',
    accept: PDF, custom: 'pageedit', replaceable: true,
    info: (r) => t('info.crop', { n: r.cropped_count }),
  },
  {
    id: 'compress', group: 'pages', icon: '⇲',
    accept: PDF, endpoint: '/api/pdf/compress', output: '.pdf', replaceable: true,
    fields: [{ name: 'quality', type: 'segmented', default: '75', options: ['85', '75', '50'] }],
    info: (r) => t('info.compress', { from: formatBytes(r.original_size), to: formatBytes(r.compressed_size), pct: r.reduction_percent }),
  },

  // ---------- 编辑与签名 ----------
  {
    id: 'edit-pdf', group: 'edit', icon: '✎',
    accept: PDF, custom: 'pageedit', replaceable: true,
    info: (r) => t('info.edit-pdf', { n: r.item_count }),
  },
  {
    id: 'sign', group: 'edit', icon: '✍',
    accept: PDF, custom: 'pageedit', replaceable: true,
    info: (r) => t('info.sign', { n: r.item_count }),
  },
  {
    id: 'stamp', group: 'edit', icon: '㊞',
    accept: PDF, custom: 'pageedit', replaceable: true,
    info: (r) => t('info.stamp', { n: r.item_count, pages: r.page_count }),
  },
  {
    id: 'annotate', group: 'edit', icon: '✐',
    accept: PDF, custom: 'pageedit', replaceable: true,
    info: (r) => t('info.annotate', { added: r.added, removed: r.removed }),
  },
  {
    id: 'header-footer', group: 'edit', icon: '☰',
    accept: PDF, endpoint: '/api/pdf/header-footer', output: '.pdf', thumbs: 'pages', replaceable: true,
    fields: [
      { name: 'header_left', type: 'text', placeholder: true, hint: true },
      { name: 'header_center', type: 'text', placeholder: true },
      { name: 'header_right', type: 'text', placeholder: true },
      { name: 'footer_left', type: 'text', placeholder: true },
      { name: 'footer_center', type: 'text', placeholder: true },
      { name: 'footer_right', type: 'text', placeholder: true },
      { name: 'pages', type: 'text', hint: true, placeholder: true },
      { name: 'divider', type: 'segmented', default: 'none', options: ['none', 'header', 'footer', 'both'], advanced: true },
      { name: 'size', type: 'number', default: '9', advanced: true },
      { name: 'margin_mm', type: 'number', default: '10', hint: true, advanced: true },
      { name: 'start', type: 'number', default: '1', hint: true, advanced: true },
    ],
    info: (r) => t('info.header-footer', { n: r.page_count }),
  },
  {
    id: 'page-numbers', group: 'edit', icon: '#',
    accept: PDF, endpoint: '/api/pdf/page-numbers', output: '.pdf', thumbs: 'pages', replaceable: true,
    fields: [
      { name: 'position', type: 'select', default: 'bottom-center', options: ['bottom-center', 'bottom-right', 'bottom-left', 'top-center', 'top-right', 'top-left'] },
      { name: 'format', type: 'select', default: 'n', options: ['n', 'n_total', 'dash', 'cn', 'cn_total', 'en', 'en_total'] },
      { name: 'pages', type: 'text', hint: true, placeholder: true },
      { name: 'start', type: 'number', default: '1', hint: true, advanced: true },
      { name: 'size', type: 'number', default: '10', advanced: true },
      { name: 'margin_mm', type: 'number', default: '10', hint: true, advanced: true },
    ],
    info: (r) => t('info.page-numbers', { n: r.numbered_count }),
  },

  {
    id: 'form-fill', group: 'edit', icon: '☑',
    accept: PDF, endpoint: '/api/pdf/form/fill', custom: 'form', replaceable: true,
    info: (r) => t(r.flattened ? 'info.form-fill.flat' : 'info.form-fill', { n: r.filled_count }),
  },

  // ---------- 水印与印章 ----------
  {
    id: 'add-watermark', group: 'mark', icon: '≋',
    accept: PDF, endpoint: '/api/pdf/watermark/add', output: '.pdf', replaceable: true,
    fields: [
      { name: 'text', type: 'text', localDefault: true, required: true },
      { name: 'opacity', type: 'segmented', default: '0.25', options: ['0.12', '0.25', '0.4'] },
      { name: 'size', hint: true, type: 'number', default: '32', advanced: true },
      { name: 'angle', hint: true, type: 'number', default: '45', advanced: true },
    ],
    info: (r) => t('info.add-watermark', { n: r.pages_watermarked }),
  },
  {
    id: 'remove-watermark', group: 'mark', icon: '⌀',
    accept: WATERMARK_DOCS, custom: 'watermark', replaceable: true,
    info: (r) => [
      r.removed_objects ? t('info.remove-watermark.objects', { n: r.removed_objects }) : '',
      r.cleaned_pages ? t('info.remove-watermark.pages', { n: r.cleaned_pages }) : '',
    ].filter(Boolean).join(t('wm.sep')),
  },
  {
    id: 'remove-stamp', group: 'mark', icon: '◎',
    accept: IMAGES, endpoint: '/api/pdf/watermark/remove-stamp', output: '.png', replaceable: true,
  },

  // ---------- 密码与权限 ----------
  {
    id: 'unlock', group: 'security', icon: '⊘', note: true,
    accept: ['.pdf', '.docx', '.xlsx', '.xlsm', '.pptx'], endpoint: '/api/pdf/remove-restrictions', replaceable: true,
    info: () => t('info.unlock'),
  },
  {
    id: 'set-password', group: 'security', icon: '⚿',
    accept: ['.pdf', ...OOXML], endpoint: '/api/pdf/encrypt',
    fields: [{ name: 'password', hint: true, type: 'password', required: true }],
    info: () => t('info.set-password'),
  },
  {
    id: 'remove-password', group: 'security', icon: '⚷',
    accept: ['.pdf', ...OFFICE_ALL], endpoint: '/api/pdf/decrypt',
    fields: [{ name: 'password', type: 'password', required: true }],
    info: () => t('info.remove-password'),
  },
  {
    id: 'recover-password', group: 'security', icon: '?', note: true,
    accept: ['.pdf', ...OFFICE_ALL], endpoint: '/api/pdf/crack-password', custom: 'crack',
    fields: [
      { name: 'mode', type: 'select', default: 'smart', options: ['smart', 'digits4', 'years'] },
      { name: 'hints', hint: true, type: 'text', placeholder: true },
    ],
  },

  {
    id: 'redact', group: 'security', icon: '▬',
    accept: PDF, custom: 'pageedit', replaceable: true,
    info: (r) => t('info.redact', { n: r.redacted_count, pages: r.page_count }),
  },

  // ---------- 识别与比对 ----------
  {
    id: 'ocr', group: 'recognize', icon: '◉',
    accept: ['.pdf', ...IMAGES], endpoint: '/api/ocr/recognize', custom: 'ocr',
  },
  {
    id: 'searchable-pdf', group: 'recognize', icon: '⌕',
    accept: PDF, endpoint: '/api/ocr/searchable-pdf', output: '.pdf', replaceable: true,
    info: (r) => t('info.searchable-pdf', { pages: r.pages_recognized, chars: r.char_count }),
  },
  {
    id: 'compare', group: 'recognize', icon: '⇄',
    accept: TEXT_DOCS, endpoint: '/api/diff/compare', custom: 'compare',
  },
  {
    id: 'table-to-excel', group: 'recognize', icon: '▦',
    accept: ['.pdf', ...IMAGES], endpoint: '/api/ocr/table-to-xlsx', output: '.xlsx',
    fields: [{ name: 'pages', type: 'text', hint: true, placeholder: true }],
    info: (r) => t('info.table-to-excel', { n: r.table_count, sheets: r.sheet_count }),
  },
  {
    id: 'ai', group: 'recognize', icon: '✦',
    accept: [...TEXT_DOCS, ...IMAGES], route: 'ai',
  },

  // ---------- 票据与证件照 ----------
  {
    id: 'invoice-ledger', group: 'daily', icon: '¥',
    accept: INVOICES, endpoint: '/api/invoice/ledger', output: '.xlsx', mode: 'many', fileField: 'files', minFiles: 1,
    info: (r) => [
      t('info.invoice-ledger', { n: r.count, total: r.total.toFixed(2) }),
      r.duplicates ? t('info.invoice-ledger.dup', { n: r.duplicates }) : '',
      r.failed ? t('info.invoice-ledger.failed', { n: r.failed }) : '',
    ].filter(Boolean).join(t('wm.sep')),
  },
  {
    id: 'invoice-print', group: 'daily', icon: '⎙',
    accept: INVOICES, endpoint: '/api/invoice/print', output: '.pdf', mode: 'many', fileField: 'files', minFiles: 1,
    fields: [
      { name: 'per_page', type: 'segmented', default: '2', options: ['1', '2', '3', '4'] },
      { name: 'cut_lines', type: 'segmented', default: 'yes', options: ['yes', 'no'] },
      { name: 'pages', type: 'segmented', default: 'first', hint: true, options: ['first', 'all'], advanced: true },
    ],
    info: (r) => t('info.invoice-print', { n: r.invoice_count, pages: r.page_count }),
  },
  {
    id: 'id-photo', group: 'daily', icon: '☺', note: true,
    accept: IMAGES, endpoint: '/api/image/id-photo', output: '.jpg',
    fields: [
      { name: 'background', type: 'segmented', default: 'white', options: ['white', 'blue', 'red', 'gray'] },
      { name: 'size', type: 'select', default: 'one_inch', options: ['one_inch', 'small_one_inch', 'two_inch', 'small_two_inch'] },
      { name: 'layout', type: 'segmented', default: 'single', hint: true, options: ['single', 'sheet'] },
    ],
    info: (r) => t(r.count > 1 ? 'info.id-photo.sheet' : 'info.id-photo', { n: r.count, w: r.width, h: r.height }),
  },
];

/** 给工具和字段加上按当前语言取文字的 getter */
function decorate(tool) {
  Object.defineProperties(tool, {
    name: { get: () => t(`tool.${tool.id}.name`), enumerable: true },
    desc: { get: () => t(`tool.${tool.id}.desc`), enumerable: true },
  });
  if (tool.note) {
    Object.defineProperty(tool, 'note', { get: () => t(`tool.${tool.id}.note`), enumerable: true });
  }
  for (const f of tool.fields || []) {
    const base = `field.${tool.id}.${f.name}`;
    const hint = f.hint;
    const placeholder = f.placeholder;
    const values = f.options;
    const fixedDefault = f.default;
    Object.defineProperties(f, {
      label: { get: () => t(`${base}.label`), enumerable: true },
      hint: { get: () => (hint === 'pagesHint' ? t('field.pagesHint') : hint ? t(`${base}.hint`) : ''), enumerable: true },
      placeholder: { get: () => (placeholder ? t(`${base}.placeholder`) : ''), enumerable: true },
      options: { get: () => (values ? values.map((v) => [v, t(`${base}.${v}`)]) : undefined), enumerable: true },
      default: { get: () => (f.localDefault ? t(`${base}.default`) : fixedDefault), enumerable: true },
    });
  }
  return tool;
}

export const TOOLS = TOOL_DEFS.map(decorate);

export const TOOL_MAP = Object.fromEntries(TOOLS.map((tool) => [tool.id, tool]));

export function extOf(name) {
  const i = (name || '').lastIndexOf('.');
  return i >= 0 ? name.slice(i).toLowerCase() : '';
}

export function toolsForFile(name) {
  const ext = extOf(name);
  return TOOLS.filter((tool) => tool.accept.includes(ext));
}

/** 能在阅读器里打开的文件 */
export const VIEWABLE = ['.pdf', '.ofd', ...IMAGES, ...OFFICE, '.txt', '.md'];

export function kindLabel(name) {
  const ext = extOf(name);
  if (ext === '.pdf') return 'PDF';
  if (ext === '.ofd') return 'OFD';
  if (['.doc', '.docx', '.rtf', '.odt', '.wps'].includes(ext)) return 'Word';
  if (['.xls', '.xlsx', '.xlsm', '.csv', '.ods', '.et'].includes(ext)) return 'Excel';
  if (['.ppt', '.pptx', '.odp', '.dps'].includes(ext)) return 'PPT';
  if (IMAGES.includes(ext)) return t('kind.image');
  if (['.zip'].includes(ext)) return t('kind.zip');
  if (['.html'].includes(ext)) return t('kind.report');
  return ext.replace('.', '').toUpperCase() || t('kind.file');
}
