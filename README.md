# Hansard Extractor

A Streamlit app for extracting and structuring speaker turns from Malaysian Dewan Rakyat Hansard PDFs.

## Features

- Upload up to 3 Hansard PDFs simultaneously with configurable page ranges
- Accurate speaker detection — separates personal names, ministerial roles, and constituencies
- Exports to Excel (XLSX) and JSON
- Inline speaker filter for quick review

## Fixes in V2

| # | Issue | Fix |
|---|-------|-----|
| 1 | Ministerial role treated as speaker; real name misplaced to Constituency | Bracket content containing `bin`/`Dato`/etc. is now recognised as the personal name; the outer text goes to a new **Role** column |
| 2 | Entries with a missing closing `]` before the colon silently dropped | Added a fallback unclosed-bracket regex pattern |
| 3 | Unicode right-quote `'` (U+2019) in names caused regex mismatches | Added `\u2018\u2019` to the character class alongside ASCII apostrophes |
| 4 | Speakers appearing without a constituency bracket got a blank field | Two-pass extraction: first pass builds a speaker→constituency lookup; second pass back-fills blanks |

## Running locally

```bash
pip install -r requirements.txt
streamlit run app.py
```

## Deploying to Streamlit Community Cloud

1. Push this repo to GitHub.
2. Go to [share.streamlit.io](https://share.streamlit.io) → **New app**.
3. Select your repo, branch `main`, and set **Main file path** to `app.py`.
4. Click **Deploy**.

## Output columns

| Column | Description |
|--------|-------------|
| `Speaker` | Personal name of the member (e.g. `Dato' Seri Anwar bin Ibrahim`) |
| `Role` | Ministerial/official role where applicable (e.g. `Perdana Menteri dan Menteri Kewangan`) |
| `Constituency` | Parliamentary constituency (e.g. `Tambun`) |
| `Normalized_Speaker` | Speaker name with honorific prefixes stripped |
| `Speech` | Full speech text for that turn |
| `Page` | PDF page number where the turn begins |
| `Document_Name` | Source filename |

## Requirements

- Python 3.11+
- See `requirements.txt`
