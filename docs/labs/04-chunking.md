# Lab 04: Chunking and overlap

**Goal:** compare chunk sizes and overlaps without changing the document.

## Steps

1. Chunking Studio → *ExampleCloud MySQL Troubleshooting Runbook*.
2. Preview the default: heading-aware recursive, `CHUNK_SIZE_TOKENS=500`, `CHUNK_OVERLAP_TOKENS=80`.
   The runbook gives 5 chunks spanning pages 1–4 (sections are shorter than 500 tokens, so
   headings decide the boundaries).
3. **Compare** with `fixed_token`, size 120, overlap 40. Look at: total chunks, min/max tokens,
   **Chunk tokens (with overlap)** (larger than the document's tokens), overlap %, and
   **Vector storage (est.)** = chunks × 4 096 bytes (float32) or × 4 104 bytes (pgvector values).
4. Click a chunk: highlighted overlap, page span, heading path, token count, character offsets.

Previews never write: the published, searchable chunk set stays unchanged until you approve and
publish a new one.

## Validation

`overlap < size`; size plus the context prefix must fit the embedding limit; oversized chunks are
warned about and rejected by the embedding service, never silently truncated.

## Strategies

`heading_recursive` (default), `recursive` (LangChain splitter with the BGE-M3 length function),
`fixed_token`, `heading`, `paragraph`, `table`, `ticket`, `parent_child`, `semantic` (experimental).
Every strategy keeps page spans.

## សេចក្ដីពន្យល់ជាភាសាខ្មែរ

Chunk គឺជាបំណែកអត្ថបទដែលត្រូវបានបង្កប់ (embed) និងស្វែងរក។ Overlap ធ្វើឲ្យអត្ថបទខ្លះស្ទួនគ្នា
ដើម្បីកុំឲ្យបាត់បរិបទនៅព្រំដែន ប៉ុន្តែវាបង្កើនចំនួន token និងទំហំផ្ទុក។
