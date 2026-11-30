# Chunking

The chunking engine (`packages/chunking`) turns an extracted document into chunks whose token
lengths are measured with the **BGE-M3 tokenizer** (XLM-RoBERTa SentencePiece) — the same
tokenizer the embedding model uses. Character counts are reported separately and never used
as token counts.

## Input

Parsers produce an `ExtractedDocument` (`packages/shared/extracted.py`): normalized text plus
typed blocks (heading, paragraph, list, table, code, ticket) with character offsets, page
numbers, heading paths, sheet names and row numbers. Every chunk keeps `start_offset` and
`end_offset` into that text, so the Chunking Studio can highlight the source region.

## Strategies

| Key | Behaviour |
|---|---|
| `heading_recursive` (default) | Headings are boundaries between topics (the shallowest heading level that occurs at least twice). Small subsections of the same topic are packed together up to the chunk size and recorded in `metadata.sections`. Oversized sections are split recursively. |
| `recursive` | LangChain `RecursiveCharacterTextSplitter` with a token length function. Separators in order: paragraph, line, Khmer sentence marks `។` and `៕`, sentence punctuation, clause punctuation, space, zero-width space, character. |
| `fixed_token` | Windows of N tokens with an overlap, cut at exact tokenizer offsets. |
| `heading` | One chunk per heading section with its heading path; oversized sections are split recursively. |
| `paragraph` | Whole paragraphs merged up to the chunk size; only oversized paragraphs are split. |
| `ticket` | One chunk per support ticket (product, problem, symptoms, error codes, troubleshooting, root cause, resolution). Long tickets become several chunks that repeat the identifying header. |
| `table` | Groups whole rows, repeats the column header in every chunk, records sheet and source row range. A row is never split unless it alone exceeds the size. |
| `parent_child` | Large parent sections (context) plus small child chunks (searchable) linked by `parent_chunk_id`. Search ranks children; `include_parent` returns the parent text. |
| `semantic` (experimental) | Breaks where the cosine distance between adjacent sentence windows exceeds a percentile, using the local embedding service. No LLM. Interactive use only. |

Automatic processing uses `heading_recursive`, except JSON ticket exports (`ticket`) and
spreadsheets/CSV (`table`).

## Configuration

| Parameter | Default | Validation |
|---|---|---|
| `chunk_size` | 500 tokens | > 0 and ≤ 8064 (8192 model limit minus a 128-token prefix budget) |
| `chunk_overlap` | 80 tokens | ≥ 0 and < `chunk_size` (and < `child_chunk_size` for parent-child) |
| `min_chunk_size` | 40 tokens | < `chunk_size`; tiny trailing fragments of the same section are merged into the previous chunk, never across sections |
| `preserve_headings`, `preserve_paragraphs`, `preserve_table_headers` | on | |
| `include_document_title`, `include_section_title` | on | builds the context prefix `Document: …` / `Section: A > B` that is embedded with the chunk (not shown in the content) |
| `remove_empty` | on | empty chunks are dropped; the database also rejects empty revisions |
| `detect_duplicates`, `near_duplicate_threshold` | on, 0.9 | exact (normalized hash) and near duplicates (Jaccard on word 3-shingles, character 5-grams for short text) |
| `parent_chunk_size`, `child_chunk_size` | 1500, 250 | child < parent |
| `rows_per_chunk` | none | optional row cap for tables |
| `semantic_breakpoint_percentile` | 90 | 50–99 |

Every result reports measured statistics: original tokens, chunk count, average/median/min/max
tokens, overlap characters and percentage, coverage, exact and near duplicates, chunks below
the minimum or above the size, chunks with sensitive-content findings, a token histogram and the
number of chunks exceeding the embedding model limit (with the prefix).

## Chunk lifecycle

```mermaid
stateDiagram-v2
  [*] --> pending: generated (revision 1)
  pending --> edited: edit / split / merge (new revision)
  edited --> approved: approve
  pending --> approved: approve
  approved --> edited: edit (published revision keeps serving)
  pending --> excluded: exclude
  approved --> excluded: exclude (removed from search immediately)
  excluded --> pending: restore
```

* **Preview** (`chunk-preview`) computes chunks in memory and never writes.
* **Regenerate** (`chunk`) creates a new *draft* chunk set; older drafts of that version are
  discarded. The published set is untouched.
* **Split and merge** are allowed on drafts. To restructure a published set, create a draft
  from it (`clone`), which keeps review decisions and reuses vectors whose checksum is unchanged.
* **Edit a published chunk**: creates revision n+1 (new checksum, status `edited`). Search keeps
  serving the previous approved revision; after approval the new revision is embedded and
  `published_revision_id` moves in the same transaction as the vector insert. Use
  `remove_previous_immediately` when the old text must disappear at once.
* **Publish** requires every chunk to be approved or excluded and every approved chunk to have
  a vector for its current revision; with `embed_if_needed` the API starts the embedding job and
  publishes when it finishes.

## Khmer

* Text is NFC-normalized only; NFKC is avoided. Combining vowel signs and the COENG
  subscript sign are preserved (unit-tested).
* Zero-width space, ZWJ and ZWNJ are kept; BOM, soft hyphens and control characters are removed.
* Recursive splitting prefers `។` and `៕` before whitespace, so chunks end at sentence boundaries.
* Khmer OCR uses the local `tesseract-ocr-khm` model; PDF pages whose text layer is mostly
  unmapped glyphs are OCRed automatically.
* Khmer text in the fixtures is synthetic and should be reviewed by native speakers before it
  is used to judge retrieval quality.
