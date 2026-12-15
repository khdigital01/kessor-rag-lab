# Lab 01: PDF extraction

**Goal:** see how text, pages and headings come out of a PDF, and what happens to scanned PDFs.

## Steps

1. Documents → *ExampleCloud MySQL Troubleshooting Runbook (synthetic)* → **Extracted text**.
2. Note the page markers (4 pages) and the headings `1. MySQL Connection Refused` … `4. Replication Lag and Upgrades`.
3. The PDF repeats a header (`ExampleCloud Database Runbook (synthetic)`) and a footer
   (`SYNTHETIC - Internal use - Page N`) on every page. They are **not** in the extracted text:
   lines that repeat on most pages are removed (`PDF_STRIP_REPEATED_LINES=true`). Technical lines
   (IPs, error codes, versions) are never treated as headers.
4. Open the **Processing log**: scan → extract → chunk events, with no document content.

## Scanned PDFs

A page without a usable text layer is OCR'd with Tesseract (English + Khmer). If OCR is disabled or
the page limit is reached, the document **fails with `ocr_required`** instead of being indexed as an
empty "successful" document.

## API

`GET /api/v1/documents/{id}/extracted-text` returns text, pages, sections and blocks.

## Check yourself

* Why would a repeated footer hurt keyword search? (It matches every query that contains "internal"
  or "page" and adds noise to every chunk.)

## សេចក្ដីពន្យល់ជាភាសាខ្មែរ

ប្រព័ន្ធទាញអត្ថបទពី PDF តាមទំព័រ ហើយរក្សាលេខទំព័រ និងចំណងជើង។ បន្ទាត់ក្បាលទំព័រ និងជើងទំព័រ
ដែលដដែលៗត្រូវបានដកចេញ។ PDF ដែលស្កេន (គ្មានអត្ថបទ) ត្រូវបាន OCR ឬបរាជ័យដោយ `ocr_required`។
