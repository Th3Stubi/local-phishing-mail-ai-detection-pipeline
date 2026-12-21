# Pipeline: steps and results

This page describes what happens in the project, step by step, and what you have after each step. It is updated at milestones. All numbers are counts only, never mail content.

## Overview

| # | Step | Result after this step | Status |
|---|---|---|---|
| 1 | Raw data | mbox/eml files in `data/raw/` (not in Git) | manual |
| 2 | Parse and clean | one cleaned `.eml` per email in `data/interim/`, plus `metadata.csv` | done |
| 3 | Mail text and URL placeholders | the text the reader saw, links replaced by `{{URL_n}}` | done |
| 4 | Q0 text table | `q0.jsonl`: one row per usable mail; rejects with reasons | done |
| 5 | LLM rewrite | `q1.jsonl` (errors fixed) and `q2.jsonl` (professional), every answer checked | done |
| 6 | Review | summary, list and side-by-side view of Q0/Q1/Q2 | done |
| 7 | Language error count | errors per 100 words for Q0, Q1 and Q2 (LanguageTool) | done |
| 8 | Baseline classifier | detection results per level: text, metadata, hybrid | planned |

Q0 is the original text and needs no rewrite. Q3 (personalized) is optional.

All data folders are in `.gitignore`. Every rejected mail is logged with a reason code and numbers only.

## 1. Raw data

- **What happens:** The raw files are downloaded or copied by hand to `data/raw/`. They are never changed, opened in a mail program, or put into Git or a cloud sync.
- **Input:** public corpora. First source: Nazario Phishing Corpus (CC-BY-4.0), one mbox file per year, starting with 2015.
- **Output:** files in `data/raw/`. Source, license, retrieval date and SHA-256 of each file are listed in `data/README.md`.
- **Rules:** never open links or attachments. Only emails from before 2022-12-01.
- **Command:** none yet (a download script is planned).
- **Status:** manual.

## 2. Parse and clean

- **What happens:** Each email is read from an mbox file or a folder of `.eml` files. Placeholder entries, emails without a valid `Date` header, emails from 2022-12-01 or later, and duplicates are dropped. Attachments are removed. Headers stay as they are.
- **Input:** one mbox file or one folder with `.eml` files.
- **Output:**
  - `data/interim/<sha256>.eml`: one cleaned email per file. The SHA-256 of the cleaned email is the key that links Q0, Q1 and Q2 of one mail.
  - `data/processed/metadata.csv`: columns `source`, `year`, `hash`
- **Rules and checks:** see [parser.md](parser.md).
- **Command:** `python -m phishpipe.parser data/raw/<file-or-folder>`
- **Status:** done.

## 3. Mail text and URL placeholders

- **What happens:** For each email, the pipeline takes the text the reader saw:
  - If the email has an HTML part, the HTML is turned into plain text (Python standard library). A link becomes `TEXT (URL)`, or just `URL` if the link text is empty or the same as the target. Scripts, styles and images are dropped.
  - If there is no HTML part, or the HTML has no text, the `text/plain` part is used.
  - The column `text_source` (`html` or `plain`) records which part was used, so results can be reported per source.
- **URL placeholders:** every link (`http://`, `https://`, `www.`, and link targets in HTML) is replaced by `{{URL_1}}`, `{{URL_2}}`, ... in text order. The URLs are kept in a separate list. `mailto:`, `tel:`, `javascript:` and `#` links are not URLs. Email addresses stay in the text.
- **Why:** the LLM never sees real links or headers. Headers and URLs stay 100% unchanged in every level (K2).
- **Status:** done.

## 4. Q0 text table

- **What happens:** For every row in `metadata.csv`, the mail text is extracted (step 3), checked and written as one row.
- **Output:** `data/processed/texts/q0.jsonl`, one JSON object per line: `hash`, `level`, `text_source`, `text` (with placeholders), `urls` (list). The text with real URLs can always be rebuilt from `text` and `urls`.
- **Reject reasons** (logged in `q0_rejected.jsonl`):

  | Reason | Meaning |
  |---|---|
  | `missing_file` | the `.eml` file is missing (for example removed by a virus scanner) |
  | `no_text` | neither HTML nor plain text has words |
  | `placeholder_conflict` | the original already contains `{{URL_n}}` |
  | `too_short` | fewer than 10 words (`q0_filter.min_words`) |
  | `not_english` | lingua (offline language detection) gives English a confidence below 0.5 (`q0_filter.min_english_confidence`) |

- **Command:** `python -m phishpipe.text_table`
- **Status:** done.

## 5. LLM rewrite (Q1, Q2)

- **What happens:** A local model through Ollama rewrites only the masked text, once per level.
  - **Q1** fixes spelling, grammar and punctuation only.
  - **Q2** rewrites the email in a professional style. Purpose, sender, facts, requests, urgency and warnings stay the same. Nothing is added.
- **Model and settings** (`config.yaml`): `gemma4:e4b`, `num_ctx` 4096, temperature 0 for both levels, seed 42, thinking mode off. Prompts are files in `prompts/`.
- **Edge lines:** lines that contain only a placeholder at the start or end of a text (for example a logo link) are held back and put back unchanged after the rewrite. The model tended to drop them.
- **Checks on every answer** (Python, never the LLM). A failed answer is rejected and logged; the original is never used instead:

  | Reason | Meaning |
  |---|---|
  | `input_too_long` | prompt and text longer than `max_input_chars` (7000); not sent |
  | `input_truncated` | Ollama cut the input silently (too many characters per prompt token) |
  | `answer_cut_off` | the answer hit the context limit |
  | `refusal` | the model refused |
  | `preamble` | an intro, subject line, outro or code fence was added |
  | `invented_content` | a new year, copyright line or "[... placeholder]" that is not in the original |
  | `empty_text` | no real text in the answer |
  | `missing_placeholder`, `duplicate_placeholder`, `unknown_placeholder`, `malformed_placeholder` | a placeholder is missing, repeated, unknown or broken |
  | `extra_url`, `url_mismatch` | the model added a URL, or a URL is not identical after it is put back |

- **Output:** `q1.jsonl` and `q2.jsonl` (same fields as Q0 plus `run_id`), `q1_rejected.jsonl`, `q2_rejected.jsonl`, and `runs.jsonl`. Each run record has: model, model digest, Ollama version, seed, settings, prompt SHA-256 and temperature per level, counts and duration.
- **Runs:** rows are written one by one. A stopped run (Ctrl+C, crash) continues where it ended. Mails that already have a row or a reject are skipped. Test runs (`--limit`) go to a separate folder; only `--final` writes to `data/processed/texts/`.
- **Commands:**
  - test: `python -m phishpipe.rewrite --levels Q1,Q2 --limit 20`
  - full: `python -m phishpipe.rewrite --levels Q1,Q2 --final`
- **Status:** done.

## 6. Review

- **What happens:** Prints results for a hand check. It only reads files.
- **Commands:**
  - summary: `python -m phishpipe.review --dir data/processed/texts`
  - list of mails: `python -m phishpipe.review --dir data/processed/texts --list`
  - one mail in all levels: `python -m phishpipe.review --dir data/processed/texts <hash prefix>`
- **Status:** done.

## 7. Language error count

- **What happens:** LanguageTool counts language errors in Q0, Q1 and Q2 of every mail that has all three levels. This checks that the errors really drop from Q0 to Q2 (K3).
- **Tool:** LanguageTool 6.6 (official release, LGPL-2.1), started as a local server through `language_tool_python` 3.4.0 (extra `quality`). It is downloaded once and needs Java. No remote server is used. Language: en-US.
- **Before counting:** each placeholder becomes its own neutral URL (`https://example.com/<n>`).
- **Not counted:** spelling hits on names, acronyms and codes (ALL CAPS, CamelCase, digits, addresses). They stay the same in every level. They are counted separately (`ignored_name_or_code` per mail, raw total `errors_all` in the summary).
- **Output** (in the texts folder, numbers only):
  - `error_counts.csv`: one row per mail and level with words, errors, ignored hits and errors per category
  - `error_summary.json`: per level mails, words, errors, errors per 100 words (all words together), median of the per-mail rate, mails without errors, categories per 100 words, plus the LanguageTool version
- **Command:** `python -m phishpipe.error_count [--dir DIR]`
- **Status:** done.

## 8. Baseline classifier

- **What happens:** A simple classifier (TF-IDF with logistic regression) is tested on each level in three variants: **text** (only the mail text), **metadata** (only headers and links), and **hybrid** (text and metadata together).
- **Why hybrid:** it shows whether metadata can make up for the loss when the rewritten text no longer looks suspicious.
- **Data split:** many mails share the same text with different headers. Train and test are split by text group, so the same text is never in both.
- **Output:** precision, recall and F1 per level (and per source where possible).
- **Status:** planned. Needs a source of legitimate emails (open).

## Results: Nazario 2015

Final run on 2026-12-20, prompts `89b5c0d98ee8` (Q1) and `7f6294bd6233` (Q2), temperature 0.

| Step | Count |
|---|---|
| Emails in the raw file | 307 |
| Written by the parser | 305 |
| Q0 rows | 271 (247 html, 24 plain) |
| Q0 rejects | 13 `no_text`, 11 `not_english`, 9 `too_short`, 1 `missing_file` |
| Q1 accepted | 270 (1 `invented_content`) |
| Q2 accepted | 262 (6 `missing_placeholder`, 2 `invented_content`, 1 `duplicate_placeholder`) |
| Mails with Q0, Q1 and Q2 | 261 |

- **Different texts:** many mails share the same text with different headers. The 271 Q0 mails have only 182 different texts; 129 mails are in 40 groups of the same or nearly the same text (word 3-gram Jaccard >= 0.8).
- **How much the text changes** (word similarity, 1 = identical, median): Q0 to Q1 0.96, Q1 to Q2 0.69. Q2 is about 10% longer than Q0 (median).
- **Speed:** about 3.4 s per mail and level, about 31 minutes for Q1 and Q2 of all 271 mails.
- **Hand check:** 50 random mails checked, Q1 and Q2 fine in all 50. 19 outliers (very different length or similarity) checked; they showed the non-English mails, which led to the language filter.
- **Language errors** (LanguageTool 6.6, en-US, 261 mails with all three levels, names and codes not counted):

  | Level | Errors per 100 words | Median per mail (per 100 words) | Mails without errors |
  |---|---|---|---|
  | Q0 | 2.12 | 1.28 | 91 |
  | Q1 | 0.50 | 0 | 182 |
  | Q2 | 0.27 | 0 | 213 |

  Grammar drops from 0.29 (Q0) to 0.12 (Q1) and 0.00 (Q2), typos from 0.79 to 0.19 and 0.15, typography from 0.42 to 0.02 and 0.03 per 100 words. Q1 keeps the brand spoof "Pay Pal" on purpose, so a few grammar hits stay. Part of the typography hits in Q0 (space before a bracket) may come from the HTML to text step (`TEXT (URL)`), not from the original mail.
- **Repeatability:** with temperature 0, two runs of the same 20 mails gave identical Q1 texts (20 of 20). Q2 texts were identical in 12 of 20; the other 8 were very similar (word similarity median 0.96). The cause is small number differences in Ollama between runs. The stored dataset and `runs.jsonl` are the reference.
