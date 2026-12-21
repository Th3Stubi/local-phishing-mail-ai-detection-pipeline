# Detection Pipeline for AI-Rewritten Phishing Emails

Modern LLMs write phishing texts that are error-free and convincing. Classic text-based and pattern-based filters lose clues such as spelling mistakes. This project builds a reproducible test dataset, created locally, to measure how much detection suffers when the text is rewritten.

## Idea
Real phishing emails from before modern LLMs are read in. **Headers and links stay unchanged, only the text** is rewritten by a local LLM in quality levels:

| Level | Content |
|---|---|
| Q0 | original |
| Q1 | language errors fixed |
| Q2 | rewritten in a professional style |
| Q3 | personalized, very convincing (optional) |

## Goals and success criteria
- **K1 Dataset:** at least 1,000 phishing emails for each of Q0, Q1 and Q2, plus at least 1,000 legitimate emails
- **K2 Unchanged:** headers and links stay 100% identical in all levels (checked automatically)
- **K3 Traceable:** model and prompts documented for each level, a sample checked by hand, language errors drop from Q0 to Q2
- **K4 First detection test:** a simple classifier is tested on each level
- **K5 Repeatable:** runs locally without cloud services, with a fixed seed, and can be followed from the instructions

### Status (2026-12-21)

| Criterion | Status |
|---|---|
| K1 Dataset | open: Nazario 2015 gives 271 Q0 mails (182 different texts), 261 of them with Q1 and Q2; more years to come; legitimate emails: source open |
| K2 Unchanged | done: links are replaced by placeholders and checked after every rewrite; headers are never sent to the LLM and never changed |
| K3 Traceable | done: model, prompt hash and settings are logged per run; 50 of 50 sample mails checked by hand (Q1 and Q2 fine); language errors per 100 words drop from 2.12 (Q0) to 0.50 (Q1) and 0.27 (Q2) |
| K4 First detection test | open |
| K5 Repeatable | partly: local only, fixed seed, temperature 0; one command for the whole pipeline open |

Not part of this repo: the comparison of detection methods and the answer to the research question (planned for the bachelor thesis). Also out of scope: attachments and images, gateway integration, cloud services.

## Pipeline overview
Details, reject reasons and results: [docs/pipeline.md](docs/pipeline.md).

1. Put raw data (mbox/eml) into `data/raw/` and record its hash
2. Parse, clean, remove duplicates (one `.eml` per email)
3. Take the text the reader saw (HTML turned into text, else plain text), replace links with `{{URL_n}}`
4. Build the Q0 table; drop texts that are empty, too short or not English
5. Rewrite the text with a local LLM (Q1, Q2); Python checks every answer (placeholders, URLs, refusals, invented content, cut input or answer)
6. Count language errors per level with LanguageTool (local)
7. Baseline classifier (text, metadata, hybrid), results per level (planned)

## Data
The data is **not** stored in this repo. It only contains code, configuration, prompts, source information and hashes (`data/README.md`).

- Phishing: [Nazario Phishing Corpus](https://monkey.org/~jose/phishing/), CC-BY-4.0 (credit required). Only emails from before December 2022 are used, at first just the year 2015.
- Legitimate emails: **open**
- Origin and license of the original emails must be checked before any dataset is published. The generated emails are used locally for research only and are never sent.

## Setup
Requirements: Python 3.12 or newer, [Ollama](https://ollama.com/download), a GPU with at least 6 GB VRAM.

1. Clone the repo, create a virtual environment and install: `pip install -e .[dev,llm,lang,quality]`
   - `dev`: tests and linter, `llm`: Ollama client, `lang`: language detection (lingua, about 170 MB, works offline), `quality`: language error count (downloads LanguageTool 6.6 once, about 250 MB, needs Java)
2. Download the model: `ollama pull gemma4:e4b`
3. Put the raw data into `data/raw/` (download script: **open**)

Model name, prompts, temperatures, filters and paths are set in `config.yaml`.

## Commands
Run in the project folder, in this order:

```
python -m phishpipe.parser data/raw/<file-or-folder>       # parse and clean -> data/interim/, metadata.csv
python -m phishpipe.text_table                             # Q0 table -> data/processed/texts/q0.jsonl
python -m phishpipe.llm --level Q1                         # quick check of model and prompt (made-up text)
python -m phishpipe.rewrite --levels Q1,Q2 --limit 20      # test run -> data/processed/trial/
python -m phishpipe.rewrite --levels Q1,Q2 --final         # full run -> data/processed/texts/
python -m phishpipe.review --dir data/processed/texts      # summary; add --list or a hash prefix
python -m phishpipe.error_count                            # language errors per level -> error_counts.csv, error_summary.json
```

A rewrite run can be stopped with Ctrl+C; the same command continues where it ended. One command for the whole pipeline: **open**.

Tests and linter: `pytest` and `ruff check src tests`.

See [docs/concept.md](docs/concept.md) for the full concept and [docs/parser.md](docs/parser.md) for the parser rules.

## License
TBD
