# Lab 09: Hybrid search and Reciprocal Rank Fusion

**Goal:** combine semantic and keyword results and explain the final ranking.

## Steps

1. Search Lab → **Hybrid**, query `10.40.8.15`. The header shows both retrievers ran
   (`semantic: ran, 30 candidates`, `keyword: ran, N candidates`).
2. Open **Why was this selected?** on the top result. Measured:

| list | rank | contribution 1/(60+rank) |
|---|---|---|
| semantic | 4 | 1/64 = 0.015625 |
| keyword | 1 | 1/61 = 0.016393 |
| **RRF** | | **0.032018 → final rank 1** |

3. Learning Lab → **RRF calculator**: change `k` (e.g. 10, 60, 200) and watch the order change. The
   calculator recomputes in the browser from the measured ranks and says so.
4. Use **Compare** to run semantic, keyword and hybrid on the same question side by side.

## Rules

* `RRF(chunk) = Σ 1/(k + rank)`, ranks start at 1, `RRF_K=60`.
* A chunk missing from one list gets 0 from that list.
* Results are deduplicated by chunk ID; ties break by score, then best individual rank, then chunk ID.
* Defaults: `SEMANTIC_TOP_K=30`, `KEYWORD_TOP_K=30`, `HYBRID_TOP_K=20` (configurable per request and
  in `.env`).

## សេចក្ដីពន្យល់ជាភាសាខ្មែរ

Hybrid search ដំណើរការទាំងការស្វែងរកតាមអត្ថន័យ និងតាមពាក្យគន្លឹះ ហើយបញ្ចូលលទ្ធផលដោយ RRF៖
chunk ដែលមានចំណាត់ថ្នាក់ល្អក្នុងបញ្ជីទាំងពីរ ទទួលបានពិន្ទុខ្ពស់បំផុត។
