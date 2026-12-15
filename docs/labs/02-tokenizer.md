# Lab 02: The BGE-M3 tokenizer

**Goal:** see how a sentence becomes token IDs, and why IDs and scores are not meanings.

## Steps

1. Learning Lab → **Tokenizer Inspector**. Enter `MySQL refuses`. Run.
2. Measured on this deployment (pinned revision `5617a9f6…`):

| # | piece | token ID | Unigram score | text span |
|---|---|---|---|---|
| — | `<s>` | 0 | special | |
| 1 | `▁MySQL` | 157146 | −13.902755 | `MySQL` |
| 2 | `▁refuse` | 128120 | −13.655518 | ` refuse` |
| 3 | `s` | 7 | −5.072622 | `s` |
| — | `</s>` | 2 | special | |

   13 characters, 2 whitespace-separated words, **3 content tokens** (5 with special tokens).
3. Try `MySQL បដិសេធការតភ្ជាប់` → `▁MySQL · ▁ · បដិសេធ · ការ · ត · ភ្ជាប់` (6 tokens). Khmer has
   no spaces, so "word count" is meaningless for it; only the tokenizer count is used.

## Concepts

* **Token ID** = position of the piece in the vocabulary array (`model.vocab` in `tokenizer.json`,
  250 002 entries). It identifies the piece. It is **not** a vector.
* **Unigram score** = the learned log-probability of that piece. The tokenizer chooses the
  segmentation with the highest total score. It is **not** a cosine similarity.
* `▁` marks the start of a word (a preceding space).
* The model later turns the whole sequence into one 1024-number vector (Lab 05).

## API

`POST /api/v1/lab/tokenize {"text": "MySQL refuses", "add_special_tokens": true}`

## សេចក្ដីពន្យល់ជាភាសាខ្មែរ

Tokenizer បំបែកអត្ថបទជាបំណែកតូចៗ (token)។ លេខ ID គឺទីតាំងរបស់បំណែកនៅក្នុងវាក្យសព្ទ មិនមែនជា
អត្ថន័យទេ។ ពិន្ទុ Unigram ជួយជ្រើសរើសរបៀបបំបែក មិនមែនជាភាពស្រដៀងគ្នា (cosine) ទេ។
