# Hansard Extractor

A Streamlit app for extracting and structuring speaker turns from Malaysian Dewan Rakyat Hansard PDFs.

## Features

- Upload up to 3 Hansard PDFs simultaneously with configurable page ranges
- Upload the official Dewan Rakyat MP roster Excel (sidebar) to enrich constituency detection
- Accurate speaker detection — separates personal names, ministerial roles, and constituencies
- `Roster_Match` column shows how each speaker was resolved (exact / binti_normalised / last_token / first_token / backfill)
- Speaker filter for quick review
- Exports to Excel (XLSX) and JSON

## Fixes from V1 → V3

| # | Issue | Fix |
|---|-------|-----|
| 1 | Ministerial role treated as speaker; real name misplaced to Constituency | Bracket content with `bin`/`Dato`/etc. is the real name; outer text → **Role** column |
| 2 | Entries with missing closing `]` silently dropped | Fallback unclosed-bracket regex |
| 3 | Unicode curly-quote `'` (U+2019) broke matching | Added `\u2018\u2019` to character class |
| 4 | Speakers without a bracket got blank constituency | Two-pass PDF + roster lookup + back-fill |
| 5 | Empty result caused `KeyError: 'Speaker'` crash | Guard with early `st.stop()` and warning |

## MP Roster enrichment (V3)

Upload `Ahli_Dewan_Rakyat_Parlimen_15_updated.xlsx` (or any file with **NAMA PENUH** + **KAWASAN PARLIMEN** columns) in the sidebar.

The roster lookup uses four strategies in order:
1. **Exact** — normalised key matches directly
2. **Binti-normalised** — handles women whose PDF name differs from the register (e.g. `Azalina Othman Said` ↔ `Azalina Binti Othman`)
3. **Last-token** — unambiguous family-name suffix match
4. **First-token** — unambiguous given-name match

With the roster, constituency coverage rises from ~35 % to ~75 % on a typical Hansard session.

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
5. Upload the MP roster Excel via the sidebar after the app loads (or commit it to the repo and load it programmatically).

## Output columns

| Column | Description |
|--------|-------------|
| `Speaker` | Personal name (e.g. `Dato' Seri Anwar bin Ibrahim`) |
| `Normalized_Speaker` | Name with honorific prefixes stripped |
| `Role` | Ministerial/official role where applicable |
| `Constituency` | Parliamentary constituency |
| `Roster_Match` | How constituency was resolved: `exact`, `binti_normalised`, `last_token`, `first_token`, `backfill`, or `—` |
| `Speech` | Full speech text for that turn |
| `Page` | PDF page number |
| `Document_Name` | Source filename |

## Requirements

- Python 3.11+
- See `requirements.txt`
