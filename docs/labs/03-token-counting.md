# Lab 03: Counting tokens

**Goal:** understand why token counts, not characters or pages, decide chunk sizes and budgets.

## Steps

1. In the Tokenizer Inspector compare character count, word count and token count for:
   `MySQL refuses` (13 chars, 2 words, 3 tokens), a Khmer sentence, and a CVE ID such as
   `CVE-2021-44228`.
2. Chunking Studio → any document: **Original tokens** is the document's token count;
   **Chunk tokens (with overlap)** counts overlapping text twice.

## Rules used by KESSOR RAG Lab

* Content tokens are counted with `add_special_tokens=False`; the embedding service adds 2
  (`<s>`, `</s>`) and rejects inputs over 8 192 tokens instead of truncating.
* LLM budgets use the **destination model's** tokenizer (or a labelled upper-bound estimate):
  a BGE-M3 count is not an LLM count.

## សេចក្ដីពន្យល់ជាភាសាខ្មែរ

ទំហំ chunk និងថវិកា prompt គិតជាចំនួន token ពិតប្រាកដ មិនមែនតួអក្សរ ឬពាក្យទេ។ ភាសាខ្មែរមិនមាន
ចន្លោះរវាងពាក្យ ដូច្នេះការរាប់ពាក្យមិនអាចប្រើបានទេ។
