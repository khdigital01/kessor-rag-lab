# Lab 11: Local and external LLMs

**Goal:** understand the three answer modes and where data goes.

| Mode | Where the prompt goes | Default |
|---|---|---|
| Retrieval only | nowhere | on |
| Local LLM | `rag-llm` inside the deployment (internal network) | off |
| External LLM | an external API over the internet | off, and denied for non-public content |

## Steps

1. Ask → switch modes. The banner states where data would go. With the defaults, local and external
   return `409 llm_disabled`; Prompt Preview still shows the exact payload.
2. Optional local model (needs RAM; CPU works but is slow):
   ```bash
   make llm-pull MODEL=<a model you chose>
   make llm-up
   # .env: RAG_LLM_ENABLED=true RAG_LLM_MODE=local_llm
   #       RAG_LOCAL_LLM_BASE_URL=http://rag-llm:11434/v1 RAG_LOCAL_LLM_MODEL=<same model>
   make restart
   ```
   Ask `MySQL refuses` in Local mode: answer with `[S1]`-style citations, validated against the
   selected sources. If the model fails you get `llm_error` and the evidence. **Never** an external
   fallback.
3. External mode is for `public` content only and needs `ALLOW_EXTERNAL_LLM=true`, an API key
   secret and the `llm.external` permission. Read [../security/EXTERNAL_LLM_POLICY.md](../security/EXTERNAL_LLM_POLICY.md) first.

Status in this repository: the provider path is tested with a mock provider; a real local model was
**not tested** here.

## សេចក្ដីពន្យល់ជាភាសាខ្មែរ

ម៉ូដ Retrieval only មិនផ្ញើអ្វីទៅម៉ូដែលទេ។ ម៉ូដ Local ផ្ញើ prompt ទៅម៉ូដែលនៅក្នុងប្រព័ន្ធរបស់អ្នក។
ម៉ូដ External ផ្ញើទិន្នន័យចេញក្រៅ ដូច្នេះត្រូវបិទជាលំនាំដើម ហើយអនុញ្ញាតតែទិន្នន័យសាធារណៈ។
