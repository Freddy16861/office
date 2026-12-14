# Froffice

**An offline, all-in-one office toolkit: 40 tools for PDF, Word, Excel, PPT, OFD and images, with OCR and an optional AI assistant. Files never leave your computer.**

[中文说明](README.zh-CN.md)

Froffice runs as a local web app. Drop a file into the workspace and it opens in a reader with the actions that fit its type: reorder, rotate or delete pages with undo and redo, convert, sign, stamp, add watermarks, OCR and more. The UI is in English (default) and Simplified Chinese.

## Tools (40)

| Group | Tools |
| --- | --- |
| From PDF | PDF to Word, PDF tables to Excel, PDF to PPT, PDF to images, PDF to long image, extract text |
| To PDF | Office (Word, Excel, PPT, WPS) to PDF, images to PDF, OFD to PDF (e-invoices and official documents, with seal appearance) |
| Pages | merge, split, extract, delete, rotate, resize, crop or trim margins, compress |
| Edit & sign | edit PDF (add text, images, shapes, highlight, white-out; move, resize or delete existing text and images), hand-drawn or image signature, stamps including cross-page seals, annotations, headers and footers, page numbers, fill PDF forms |
| Watermarks & seals | add watermark, remove watermark (deletes watermark objects in PDF and Word; repairs scans), remove red seals |
| Passwords | remove edit restrictions, set open password (AES-256 for PDF, Office standard encryption), remove a known password, try common weak passwords, redact by keyword, ID, phone, email or bank card |
| OCR, compare & AI | OCR, searchable PDF from scans, document compare across formats, scanned tables to Excel, AI document reader |
| Invoices & ID photos | invoice ledger to Excel with duplicate detection, invoice print layout, ID photos with background colour and sizes |

OCR uses PP-OCRv5. It reads through red seals and straightens sideways or upside-down pages first. Scanned PDFs convert to editable Word with headings and alignment kept.

## AI assistant

Summaries, key facts (parties, amounts, dates, risks in contracts), translation, rewriting and Q&A on a document. Connect a local model (Ollama, LM Studio) or any OpenAI-compatible API in Settings. The other tools do not need AI.

## Install (Windows or Ubuntu)

Python 3.10+ and Node.js 22.12+ (or 20.19+). Office-to-PDF needs LibreOffice, or Microsoft Office or WPS on Windows.

```bash
npm run setup        # create .venv, install Python and npm dependencies, build the client
npm run ocr:prepare  # download and verify the OCR models once
npm start            # serve http://127.0.0.1:4932/
```

On Windows you can double-click `start-server.bat` and `stop-server.bat` instead.

## Development and tests

```bash
npm test       # 20 API tests, including OCR, page orientation and reader edits
npm run dev    # Vite dev server on http://127.0.0.1:3000, proxying /api to 4932
npm run build  # rebuild client/dist after front-end changes
```

GitHub Actions runs the same install, build, OCR setup and tests on Windows and Ubuntu.

```text
client/src/   UI: workspace, reader, tool pages, AI assistant, settings; tools.js declares every tool
server/api/   routes: pdf, convert, ocr, diff, ai, system
server/services/  processing, text extraction, OCR and document sessions
```

## Notes

- Password recovery only tries common weak passwords and number patterns.
- Stamps and signatures are visual only; they are not digital signatures.
- Redaction removes text, image pixels and lines inside the box for good.

## License

This project's own code is [MIT](LICENSE). Dependencies such as RapidOCR/PP-OCRv5 and LibreOffice keep their own licenses.
