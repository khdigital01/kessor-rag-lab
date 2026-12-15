# Lab 10: Context builder

**Goal:** see which retrieved chunks would go into a prompt, and why others are left out.

## Steps

1. Ask → mode **Retrieval only** → `MySQL refuses` → **Ask**. Evidence tab: selected sources S1…S5
   with document, page and scores; an evidence verdict (sufficient or not, with the reason).
2. Click **Preview prompt** (works even while LLMs are disabled; nothing is sent). Look at:
   * selected chunk IDs and **excluded** chunks with reasons (`beyond_final_top_k`,
     `duplicate_or_overlapping`, `token_budget`, `prompt_injection_suspected`);
   * token estimate, input budget = context window − reserved output tokens;
   * the exact messages (`system`, `user`).
3. Retrieval trace tab: every stage with its time.

## Settings

`FINAL_TOP_K=5`, `LLM_MAX_CONTEXT_TOKENS=8192`, `LLM_RESERVED_OUTPUT_TOKENS=1024`,
`LLM_MIN_EVIDENCE_SIMILARITY=0.5`.

## សេចក្ដីពន្យល់ជាភាសាខ្មែរ

Context builder ជ្រើសរើស chunk ដែលពាក់ព័ន្ធបំផុត ដកចេញនូវអ្វីដែលស្ទួន ហើយគោរពថវិកា token
របស់ម៉ូដែល។ វាកត់ត្រាហេតុផលដែល chunk នីមួយៗត្រូវបានដកចេញ។
