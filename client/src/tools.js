/**
 * Tool Registry
 * 所有工具的声明式定义：分组、接受的文件类型、接口、参数与结果说明。界面由 views/tool.js 统一渲染。
 */

import { formatBytes } from './utils/file-helper.js';

export const PDF = ['.pdf'];
export const IMAGES = ['.png', '.jpg', '.jpeg', '.bmp', '.webp', '.tif', '.tiff'];
export const OFFICE = ['.doc', '.docx', '.rtf', '.odt', '.wps', '.xls', '.xlsx', '.xlsm', '.csv', '.ods', '.et', '.ppt', '.pptx', '.odp', '.dps'];
export const OOXML = ['.docx', '.xlsx', '.xlsm', '.pptx'];
export const OFFICE_ALL = ['.docx', '.xlsx', '.xlsm', '.pptx', '.doc', '.xls', '.ppt'];
export const TEXT_DOCS = ['.pdf', '.docx', '.xlsx', '.xlsm', '.pptx', '.txt', '.md', '.csv'];

export const GROUPS = [
  { id: 'from-pdf', name: 'PDF 转出', desc: '把 PDF 变回能编辑的文件' },
  { id: 'to-pdf', name: '转为 PDF', desc: 'Office 文档、图片一键成 PDF' },
  { id: 'pages', name: '页面整理', desc: '合并、拆分、挑页、旋转、压缩' },
  { id: 'mark', name: '水印与印章', desc: '加防泄密水印，去水印和红章' },
  { id: 'security', name: '密码与权限', desc: '加密、解密、解除编辑限制' },
  { id: 'recognize', name: '识别、比对与 AI', desc: '扫描件识字、两版文件找不同、AI 读文档' },
];

const PAGES_HINT = '例如 1, 3, 5-8；也可以在下方缩略图里点选';

export const TOOLS = [
  // ---------- PDF 转出 ----------
  {
    id: 'pdf-to-word', group: 'from-pdf', icon: 'W', name: 'PDF 转 Word',
    desc: '还原段落和表格；扫描件会自动识别成可编辑文字',
    accept: PDF, endpoint: '/api/convert/pdf-to-docx', output: '.docx',
    info: (r) => (r.method === 'ocr' ? '扫描件：已识别成可编辑文字' : '已按原版式转换'),
    fields: [
      { name: 'mode', label: '转换方式', type: 'segmented', default: 'auto',
        hint: '扫描件、拍照件请用「识别文字」，否则 Word 里只有一张图片',
        options: [['auto', '自动判断'], ['layout', '保留原版式'], ['ocr', '识别文字']] },
      { name: 'start_page', label: '起始页', hint: '留空表示从第 1 页开始', type: 'number', advanced: true },
      { name: 'end_page', label: '结束页', hint: '留空表示转换到最后一页', type: 'number', advanced: true },
    ],
  },
  {
    id: 'pdf-to-excel', group: 'from-pdf', icon: 'X', name: 'PDF 表格转 Excel',
    desc: '识别页面里的表格，导出为可编辑的单元格',
    accept: PDF, endpoint: '/api/convert/pdf-to-xlsx', output: '.xlsx',
    info: (r) => `识别到 ${r.table_count} 个表格`,
  },
  {
    id: 'pdf-to-ppt', group: 'from-pdf', icon: 'P', name: 'PDF 转 PPT',
    desc: '每页生成一张幻灯片，方便放进演示里',
    accept: PDF, endpoint: '/api/convert/pdf-to-pptx', output: '.pptx',
    info: (r) => `共 ${r.slides_count} 张幻灯片`,
  },
  {
    id: 'pdf-to-images', group: 'from-pdf', icon: '▣', name: 'PDF 转图片',
    desc: '每页导出一张 PNG，打包成 ZIP',
    accept: PDF, endpoint: '/api/pdf/to-images', output: '.zip',
    fields: [{ name: 'dpi', label: '清晰度', type: 'segmented', default: '200',
      options: [['150', '标准'], ['200', '清晰'], ['300', '打印级']] }],
    info: (r) => `共 ${r.image_count} 张图片`,
  },
  {
    id: 'pdf-to-long-image', group: 'from-pdf', icon: '▯', name: 'PDF 转长图',
    desc: '所有页面竖向拼成一张长图，适合手机分享',
    accept: PDF, endpoint: '/api/convert/pdf-to-long-image', output: '.png',
    fields: [{ name: 'dpi', label: '清晰度', type: 'segmented', default: '150',
      options: [['100', '小体积'], ['150', '标准'], ['200', '清晰']] }],
    info: (r) => `拼接了 ${r.page_count} 页`,
  },
  {
    id: 'pdf-to-text', group: 'from-pdf', icon: 'T', name: 'PDF 提取文字',
    desc: '导出全文纯文本 .txt，扫描页自动识别',
    accept: PDF, endpoint: '/api/convert/pdf-to-txt', output: '.txt',
    info: (r) => `共 ${r.char_count} 个字符${r.ocr_pages ? `，其中 ${r.ocr_pages} 页是识别出来的` : ''}`,
  },

  // ---------- 转为 PDF ----------
  {
    id: 'office-to-pdf', group: 'to-pdf', icon: '⇢', name: 'Office 转 PDF',
    desc: 'Word、Excel、PPT、WPS 文档转成 PDF，版式不走样',
    accept: OFFICE, endpoint: '/api/convert/office-to-pdf', output: '.pdf', requires: 'office_to_pdf',
    info: (r) => `转换引擎：${({ libreoffice: 'LibreOffice', msoffice: 'Microsoft Office', wps: 'WPS' })[r.engine] || r.engine}`,
  },
  {
    id: 'images-to-pdf', group: 'to-pdf', icon: '⊞', name: '图片合成 PDF',
    desc: '多张照片或扫描图按顺序合成一个 PDF',
    accept: IMAGES, endpoint: '/api/pdf/from-images', output: '.pdf', mode: 'many', fileField: 'files', minFiles: 1,
    info: (r) => `共 ${r.page_count} 页`,
  },

  // ---------- 页面整理 ----------
  {
    id: 'merge', group: 'pages', icon: '⧉', name: '合并 PDF',
    desc: '多个 PDF 按顺序拼成一个，可拖动调整顺序',
    accept: PDF, endpoint: '/api/pdf/merge', output: '.pdf', mode: 'many', fileField: 'files', minFiles: 2,
    info: (r) => `${r.input_count} 个文件，共 ${r.total_pages} 页`,
  },
  {
    id: 'split', group: 'pages', icon: '✂', name: '拆分 PDF',
    desc: '每一页拆成单独的 PDF，打包成 ZIP',
    accept: PDF, endpoint: '/api/pdf/split', output: '.zip',
    info: (r) => `拆成 ${r.file_count} 个文件`,
  },
  {
    id: 'extract', group: 'pages', icon: '⇱', name: '提取页面',
    desc: '只保留需要的页，生成新的 PDF',
    accept: PDF, endpoint: '/api/pdf/extract', output: '.pdf', thumbs: 'pages',
    fields: [{ name: 'pages', label: '要保留的页', hint: PAGES_HINT, type: 'text', required: true, placeholder: '1, 3, 5-8' }],
    info: (r) => `提取了 ${r.pages_extracted} 页`,
  },
  {
    id: 'delete-pages', group: 'pages', icon: '⌫', name: '删除页面',
    desc: '去掉空白页、广告页或不需要的页',
    accept: PDF, endpoint: '/api/pdf/delete-pages', output: '.pdf', thumbs: 'pages',
    fields: [{ name: 'pages', label: '要删除的页', hint: PAGES_HINT, type: 'text', required: true, placeholder: '2, 4' }],
    info: (r) => `剩余 ${r.remaining_pages} 页`,
  },
  {
    id: 'rotate', group: 'pages', icon: '↻', name: '旋转页面',
    desc: '纠正扫描歪倒的页面，可只转部分页',
    accept: PDF, endpoint: '/api/pdf/rotate', output: '.pdf', thumbs: 'pages',
    fields: [
      { name: 'angle', label: '旋转方向', type: 'segmented', default: '90',
        options: [['90', '顺时针 90°'], ['180', '180°'], ['270', '逆时针 90°']] },
      { name: 'pages', label: '只旋转这些页', hint: '留空表示全部页面；' + PAGES_HINT, type: 'text', placeholder: '全部' },
    ],
    info: (r) => `已旋转 ${r.rotated_count} 页`,
  },
  {
    id: 'compress', group: 'pages', icon: '⇲', name: '压缩 PDF',
    desc: '压缩图片、清理冗余，让文件更小更好发',
    accept: PDF, endpoint: '/api/pdf/compress', output: '.pdf', replaceable: true,
    fields: [{ name: 'quality', label: '压缩力度', type: 'segmented', default: '75',
      options: [['85', '轻度·画质优先'], ['75', '均衡'], ['50', '极限·体积优先']] }],
    info: (r) => `${formatBytes(r.original_size)} → ${formatBytes(r.compressed_size)}，减小 ${r.reduction_percent}%`,
  },

  // ---------- 水印与印章 ----------
  {
    id: 'add-watermark', group: 'mark', icon: '≋', name: '添加水印',
    desc: '每页铺上防泄密文字水印，可调透明度和角度',
    accept: PDF, endpoint: '/api/pdf/watermark/add', output: '.pdf', replaceable: true,
    fields: [
      { name: 'text', label: '水印文字', type: 'text', default: '内部文件 严禁外传', required: true },
      { name: 'opacity', label: '透明度', type: 'segmented', default: '0.25',
        options: [['0.12', '淡'], ['0.25', '适中'], ['0.4', '醒目']] },
      { name: 'size', label: '字号', hint: '默认 32', type: 'number', default: '32', advanced: true },
      { name: 'angle', label: '倾斜角度', hint: '默认 45°', type: 'number', default: '45', advanced: true },
    ],
    info: (r) => `已为 ${r.pages_watermarked} 页加水印`,
  },
  {
    id: 'remove-watermark', group: 'mark', icon: '⌀', name: '去除文字水印',
    desc: '输入水印上的文字，从电子版 PDF 中无损擦除',
    accept: PDF, endpoint: '/api/pdf/watermark/remove', output: '.pdf', replaceable: true,
    fields: [{ name: 'keywords', label: '水印文字', hint: '多个用英文逗号分隔', type: 'text', required: true, placeholder: '内部资料, 草稿' }],
    info: (r) => `擦除了 ${r.removed_instances} 处水印`,
  },
  {
    id: 'remove-stamp', group: 'mark', icon: '◎', name: '去除红色印章',
    desc: '消除扫描图片上的红章并修补底下的文字',
    accept: IMAGES, endpoint: '/api/pdf/watermark/remove-stamp', output: '.png', replaceable: true,
  },

  // ---------- 密码与权限 ----------
  {
    id: 'unlock', group: 'security', icon: '⊘', name: '解除编辑限制',
    desc: '不用原密码，解除禁止编辑、打印、复制和工作表保护',
    accept: ['.pdf', '.docx', '.xlsx', '.xlsm', '.pptx'], endpoint: '/api/pdf/remove-restrictions', replaceable: true,
    note: '适用于能打开查看、但不能修改/打印/复制的文件。打开就要密码的文件，请用「移除打开密码」或「找回打开密码」。',
    info: (r) => r.message,
  },
  {
    id: 'set-password', group: 'security', icon: '⚿', name: '设置打开密码',
    desc: '给 PDF、Word、Excel、PPT 加打开密码',
    accept: ['.pdf', ...OOXML], endpoint: '/api/pdf/encrypt',
    fields: [{ name: 'password', label: '新密码', hint: '打开文件时需要输入；请自己记好，忘记无法恢复', type: 'password', required: true }],
    info: () => 'PDF 使用 AES-256 加密；Office 文件使用标准加密，Office 和 WPS 都能打开',
  },
  {
    id: 'remove-password', group: 'security', icon: '⚷', name: '移除打开密码',
    desc: '输入一次已知密码，导出永久免密的副本',
    accept: ['.pdf', ...OFFICE_ALL], endpoint: '/api/pdf/decrypt',
    fields: [{ name: 'password', label: '当前密码', type: 'password', required: true }],
    info: () => '已导出免密副本',
  },
  {
    id: 'recover-password', group: 'security', icon: '?', name: '找回打开密码',
    desc: '忘了自己文件的密码？在本机尝试常见密码与数字组合',
    accept: ['.pdf', ...OFFICE_ALL], endpoint: '/api/pdf/crack-password', custom: 'crack',
    note: '只用于找回你自己有权访问的文件。复杂的随机密码在数学上无法找回。',
    fields: [
      { name: 'mode', label: '尝试范围', type: 'select', default: 'smart',
        options: [['smart', '常见弱口令 + 年份'], ['digits4', '4 位纯数字（0000–9999）'], ['years', '生日与年份组合']] },
      { name: 'hints', label: '可能的线索', hint: '姓名拼音、缩写、生日等，用逗号分隔，会自动组合', type: 'text', placeholder: 'zhang, 2023' },
    ],
  },

  // ---------- 识别与比对 ----------
  {
    id: 'ocr', group: 'recognize', icon: '◉', name: '文字识别 OCR',
    desc: '识别图片和扫描件里的文字，章下的字也能认，可导出 Word',
    accept: ['.pdf', ...IMAGES], endpoint: '/api/ocr/recognize', custom: 'ocr',
  },
  {
    id: 'searchable-pdf', group: 'recognize', icon: '⌕', name: '扫描件转可搜索 PDF',
    desc: '外观不变，文字可以选中、复制和搜索',
    accept: PDF, endpoint: '/api/ocr/searchable-pdf', output: '.pdf', replaceable: true,
    info: (r) => `识别了 ${r.pages_recognized} 页，共 ${r.char_count} 个字`,
  },
  {
    id: 'compare', group: 'recognize', icon: '⇄', name: '文档比对',
    desc: '两版文件逐行找不同，Word 和 PDF 也能互相比',
    accept: TEXT_DOCS, endpoint: '/api/diff/compare', custom: 'compare',
  },
  {
    id: 'ai', group: 'recognize', icon: '✦', name: 'AI 读文档',
    desc: '摘要、翻译、润色、提取合同要点、针对文档提问',
    accept: [...TEXT_DOCS, ...IMAGES], route: 'ai',
  },
];

export const TOOL_MAP = Object.fromEntries(TOOLS.map((t) => [t.id, t]));

export function extOf(name) {
  const i = (name || '').lastIndexOf('.');
  return i >= 0 ? name.slice(i).toLowerCase() : '';
}

export function toolsForFile(name) {
  const ext = extOf(name);
  return TOOLS.filter((t) => t.accept.includes(ext));
}

/** 每种文件类型首页优先推荐的工具 */
export function recommendedFor(name) {
  const ext = extOf(name);
  if (ext === '.pdf') return ['pdf-to-word', 'compress', 'merge', 'searchable-pdf', 'add-watermark', 'ai'];
  if (OFFICE.includes(ext)) return ['office-to-pdf', 'set-password', 'unlock', 'compare', 'ai'];
  if (IMAGES.includes(ext)) return ['images-to-pdf', 'ocr', 'remove-stamp', 'ai'];
  return toolsForFile(name).map((t) => t.id).slice(0, 5);
}

/** 能在阅读器里打开的文件 */
export const VIEWABLE = ['.pdf', ...IMAGES, ...OFFICE, '.txt', '.md'];

export function kindLabel(name) {
  const ext = extOf(name);
  if (ext === '.pdf') return 'PDF';
  if (['.doc', '.docx', '.rtf', '.odt', '.wps'].includes(ext)) return 'Word';
  if (['.xls', '.xlsx', '.xlsm', '.csv', '.ods', '.et'].includes(ext)) return 'Excel';
  if (['.ppt', '.pptx', '.odp', '.dps'].includes(ext)) return 'PPT';
  if (IMAGES.includes(ext)) return '图片';
  if (['.zip'].includes(ext)) return '压缩包';
  if (['.html'].includes(ext)) return '报告';
  return ext.replace('.', '').toUpperCase() || '文件';
}
