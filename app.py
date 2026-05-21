import streamlit as st
import fitz          # PyMuPDF
import pandas as pd
import io
import re

# ---------------------------
# Page Configuration
# ---------------------------
st.set_page_config(
    page_title="Hansard Curator",
    page_icon="📜",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ---------------------------
# Custom Styling
# ---------------------------
st.markdown(
    """
<style>
.stApp { background-color: #0f172a; }
h1 { color: #f8fafc; text-align: center; margin-bottom: 0.5rem; }
h1 span { background: linear-gradient(135deg, #60a5fa, #c026d3);
          -webkit-background-clip: text; -webkit-text-fill-color: transparent; }
.stAlert { background-color: rgba(30,41,59,0.6) !important;
           border: 1px solid rgba(255,255,255,0.1) !important;
           backdrop-filter: blur(12px) !important; color: #f8fafc !important; }
.stButton>button { background: linear-gradient(135deg,#6366f1,#c026d3);
                   color: white; border: none; border-radius: 8px;
                   transition: transform .2s ease-in-out; }
.stButton>button:hover { transform: translateY(-2px);
                         box-shadow: 0 10px 15px -3px rgba(99,102,241,.5); }
</style>
""",
    unsafe_allow_html=True,
)

# ============================================================
# MP LOOKUP  (loaded from uploaded Excel)
# ============================================================

# Titles stripped from BOTH the Excel names and the PDF speaker strings
# so both sides normalise to the same bare name key
_STRIP_TITLES = [
    'YAB ', 'YB ',
    "DATO' WIRA DR. ", "DATO' WIRA ",
    "DATO' SERI DR. ", "DATO' SERI ", "DATO' SRI DR. ", "DATO' SRI ",
    "DATO' DR. ",      "DATO' ",
    'DATO\u2019 SERI DR. ', 'DATO\u2019 SERI ', 'DATO\u2019 SRI ', 'DATO\u2019 DR. ', 'DATO\u2019 ',
    'DATO\u2018 SERI DR. ', 'DATO\u2018 SERI ', 'DATO\u2018 SRI ', 'DATO\u2018 DR. ', 'DATO\u2018 ',
    'DATUK SERI DR. ', 'DATUK SERI ', 'DATUK DR. ', 'DATUK ',
    'TAN SRI ', 'TUN ',
    'DR. ', 'IR. ', 'TS. ',
    'TUAN HAJI ', 'TUAN ', 'PUAN HAJJAH ', 'PUAN ',
    'HAJI ', 'HAJJAH ',
    'A/P ', 'A/L ',
    'PANGLIMA ',
]

def _strip_titles(name: str) -> str:
    """Remove leading honorific/title prefixes, repeating until none remain."""
    n = name.strip()
    changed = True
    while changed:
        changed = False
        for t in sorted(_STRIP_TITLES, key=len, reverse=True):
            if n.upper().startswith(t.upper()):
                n = n[len(t):].strip()
                changed = True
    return n


def _normalise_key(name: str) -> str:
    """
    Produce a canonical uppercase key for matching:
    - strip titles
    - remove embedded honorifics after BIN (e.g. "bin Dato' Mohd" -> "bin Mohd")
    - normalise BINTE -> BINTI
    - collapse whitespace
    """
    k = _strip_titles(name).upper()
    # remove nested Dato'/Datuk/etc that appear AFTER bin/binti
    k = re.sub(r"DATO['\u2019\u2018]\s*(?:SERI\s+|SRI\s+)?", '', k)
    k = re.sub(r'\bBINTE\b', 'BINTI', k)
    k = re.sub(r'\s+', ' ', k).strip()
    return k


@st.cache_data(show_spinner=False)
def build_mp_lookup(excel_bytes: bytes) -> dict:
    """
    Build three indexes from the uploaded MP roster Excel:
      lookup        : normalised_key          -> {constituency, clean_name}
      tokens_index  : last_token(s)           -> [(key, entry)]  for unambiguous suffix match
      first_index   : first_token             -> [(key, entry)]  for women's names fallback
    """
    df = pd.read_excel(io.BytesIO(excel_bytes))

    # Accept any column naming; we need name + constituency
    name_col  = next(c for c in df.columns if 'NAMA' in c.upper() or 'NAME' in c.upper())
    const_col = next(c for c in df.columns if 'KAWASAN' in c.upper() or 'CONST' in c.upper()
                                                or 'PARLIMEN' in c.upper())

    lookup       = {}
    tokens_index = {}
    first_index  = {}

    for _, row in df.iterrows():
        raw   = str(row[name_col]).strip()
        const = str(row[const_col]).strip().title()
        key   = _normalise_key(raw)
        entry = {
            'constituency': const,
            'clean_name'  : _strip_titles(raw).title(),
        }
        lookup[key] = entry

        tokens = key.split()
        if tokens:
            # suffix indexes
            tokens_index.setdefault(tokens[-1], []).append((key, entry))
            if len(tokens) >= 2:
                tokens_index.setdefault(' '.join(tokens[-2:]), []).append((key, entry))
            # first-token index (women without bin/binti)
            first_index.setdefault(tokens[0], []).append((key, entry))

    return {'lookup': lookup, 'tokens': tokens_index, 'first': first_index}


def lookup_mp(pdf_name: str, indexes: dict) -> tuple[dict | None, str | None]:
    """
    Try to find a PDF speaker name in the MP roster with four strategies:
      1. Exact normalised key match
      2. BINTI-stripped match (handles women whose name in PDF differs from register)
      3. Unambiguous last-token match
      4. Unambiguous first-token match (women's given name when unique)
    Returns (entry_dict, method_string) or (None, None).
    """
    if not indexes:
        return None, None

    lookup       = indexes['lookup']
    tokens_index = indexes['tokens']
    first_index  = indexes['first']

    # 1. Exact
    k = _normalise_key(pdf_name)
    if k in lookup:
        return lookup[k], 'exact'

    # 2. BINTI-normalised (e.g. "Azalina Othman Said" vs "Azalina Binti Othman")
    k_nb = re.sub(r'\bBINTI\b\s*', '', k).strip()
    for lk, entry in lookup.items():
        lk_nb = re.sub(r'\bBINTI\b\s*', '', lk).strip()
        if k_nb == lk_nb and k_nb:
            return entry, 'binti_normalised'

    tokens = k.split()
    if not tokens:
        return None, None

    # 3. Unambiguous last-token
    candidates = tokens_index.get(tokens[-1], [])
    if len(candidates) == 1:
        return candidates[0][1], 'last_token'

    # 4. Unambiguous first-token (women's names, e.g. "Azalina")
    candidates = first_index.get(tokens[0], [])
    if len(candidates) == 1:
        return candidates[0][1], 'first_token'

    return None, None


# ============================================================
# PDF PARSING  (all four v1 bugs fixed)
# ============================================================

_CHAR = r"[a-zA-Z\s\(\)@\-\'\u2018\u2019\.]"

# Fix 3: include Unicode right-quote in character class
SPEAKER_RE = re.compile(
    rf"^([A-Z]{_CHAR}+?)(?:\s*\[([^\]]*)\])?\s*:\s*(.*)",
    re.MULTILINE | re.DOTALL,
)
# Fix 2: fallback for missing closing bracket
UNCLOSED_RE = re.compile(
    rf"^([A-Z]{_CHAR}+?)\s*\[([A-Z]{_CHAR}+?)\s*:\s*(.*)",
    re.MULTILINE | re.DOTALL,
)

_NAME_SIGNALS = ('bin ', 'binti ', 'Dato', 'Datuk', 'Tan Sri', 'Tun ', 'Dr. ')


def _is_personal_name(text: str) -> bool:
    return any(s in text for s in _NAME_SIGNALS)


def _parse_block(text: str) -> dict | None:
    """
    Parse a PDF text block into {speaker, role, constituency, speech}.

    Fix 1: when the bracket contains a personal name, the outer text is
           a ministerial role; swap them so Speaker = real name.
    Fix 2: also matches blocks with a missing closing ].
    Fix 3: regex allows Unicode curly-quotes in names.
    """
    m = SPEAKER_RE.match(text)
    if m:
        outer  = m.group(1).replace('\n', ' ').strip()
        bracket = (m.group(2) or '').replace('\n', ' ').strip()
        speech  = (m.group(3) or '').strip()
        if bracket and _is_personal_name(bracket):       # Fix 1
            return dict(speaker=bracket, role=outer, constituency='', speech=speech)
        return dict(speaker=outer, role='', constituency=bracket, speech=speech)

    m2 = UNCLOSED_RE.match(text)                         # Fix 2
    if m2:
        outer  = m2.group(1).replace('\n', ' ').strip()
        bracket = m2.group(2).replace('\n', ' ').strip()
        speech  = (m2.group(3) or '').strip()
        if _is_personal_name(bracket):
            return dict(speaker=bracket, role=outer, constituency='', speech=speech)
        return dict(speaker=outer, role='', constituency=bracket, speech=speech)

    return None


def process_hansard_pdf(
    file_bytes: bytes,
    start_page: int,
    end_page: int,
    mp_indexes: dict | None = None,
) -> list[dict]:
    """
    Extract speaker turns from a Hansard PDF.

    v3 improvements over v2
    -----------------------
    • MP roster lookup: if mp_indexes is supplied, every speaker is
      cross-referenced against the official Dewan Rakyat 15 MP list.
      Constituency is filled from the roster when the PDF bracket is
      absent.  A Roster_Match column records the match method
      (exact / binti_normalised / last_token / first_token / backfill / —).
    """
    transcript: list[dict] = []
    pdf_constituency_lookup: dict[str, str] = {}   # Fix 4: built during pass

    with fitz.open(stream=file_bytes, filetype='pdf') as doc:
        start_idx = max(0, start_page - 1)
        end_idx   = min(len(doc), end_page)

        cur_speaker = cur_role = cur_constituency = cur_roster_match = ''
        cur_speech: list[str] = []
        cur_page = start_idx + 1

        for i in range(start_idx, end_idx):
            for block in doc[i].get_text('blocks'):
                text = block[4].strip()
                if not text:
                    continue
                if re.match(r'^\d+$', text) or text.startswith(('DR.', '\u25a0')):
                    continue

                parsed = _parse_block(text)
                if parsed:
                    if cur_speaker:
                        transcript.append({
                            'Speaker'      : cur_speaker,
                            'Role'         : cur_role,
                            'Constituency' : cur_constituency,
                            'Roster_Match' : cur_roster_match,
                            'Speech'       : '\n'.join(cur_speech).strip(),
                            'Page'         : cur_page,
                        })

                    cur_speaker = parsed['speaker']
                    cur_role    = parsed['role']
                    cur_page    = i + 1

                    # --- Constituency resolution ---
                    pdf_const = parsed['constituency']

                    # Try MP roster first
                    roster_entry, method = lookup_mp(cur_speaker, mp_indexes or {})

                    if pdf_const:
                        # PDF bracket wins for the record value; roster just validates
                        cur_constituency  = pdf_const.title()
                        cur_roster_match  = method or '—'
                        pdf_constituency_lookup[cur_speaker] = cur_constituency
                    elif roster_entry:
                        cur_constituency  = roster_entry['constituency']
                        cur_roster_match  = method
                    else:
                        cur_constituency  = ''
                        cur_roster_match  = '—'

                    cur_speech = [parsed['speech']] if parsed['speech'] else []

                elif cur_speaker:
                    cur_speech.append(text.replace('\n', ' '))

        if cur_speaker:
            transcript.append({
                'Speaker'      : cur_speaker,
                'Role'         : cur_role,
                'Constituency' : cur_constituency,
                'Roster_Match' : cur_roster_match,
                'Speech'       : '\n'.join(cur_speech).strip(),
                'Page'         : cur_page,
            })

    # Fix 4: back-fill blanks from within-PDF observations
    for entry in transcript:
        if not entry['Constituency']:
            if entry['Speaker'] in pdf_constituency_lookup:
                entry['Constituency'] = pdf_constituency_lookup[entry['Speaker']]
                if entry['Roster_Match'] == '—':
                    entry['Roster_Match'] = 'backfill'

    return transcript


# ============================================================
# Normalize Speaker Names
# ============================================================

_NORMALIZE_TITLES = [
    'Yang Berhormat ', 'Yang Amat Berhormat ',
    "Dato\u2019 Seri ", "Dato\u2018 Seri ",
    "Dato' Seri ", "Dato' Sri ", 'Datuk Seri ',
    'Datuk ', "Dato\u2019 ", "Dato\u2018 ", "Dato' ",
    'Tan Sri ', 'Tun ',
    'Dr. ', 'Tuan ', 'Puan ',
    'Haji ', 'Hajjah ',
    'Panglima ', 'Ir. ', 'Ts. ',
]


def normalize_speakers(transcript: list[dict]) -> list[dict]:
    for entry in transcript:
        clean = entry['Speaker']
        for t in _NORMALIZE_TITLES:
            clean = re.compile(re.escape(t), re.IGNORECASE).sub('', clean)
        entry['Normalized_Speaker'] = clean.strip()
    return transcript


# ============================================================
# Excel Export
# ============================================================

def dataframe_to_xlsx(df: pd.DataFrame) -> bytes:
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        df.to_excel(writer, index=False, sheet_name='Transcript')
    return output.getvalue()


# ============================================================
# UI
# ============================================================

st.markdown("<h1>Hansard <span>Extractor</span></h1>", unsafe_allow_html=True)
st.markdown(
    "<p style='text-align:center;color:#94a3b8;margin-bottom:2rem;'>"
    "V3 — roster-enriched speaker detection</p>",
    unsafe_allow_html=True,
)

# ── Sidebar: MP roster upload ─────────────────────────────────────────────────
with st.sidebar:
    st.header("MP Roster (optional)")
    st.caption(
        "Upload the Dewan Rakyat member list Excel to enrich constituency detection. "
        "Expected columns: **NAMA PENUH** and **KAWASAN PARLIMEN**."
    )
    roster_file = st.file_uploader("Upload MP roster (.xlsx)", type=["xlsx"], key="roster")

mp_indexes: dict = {}
if roster_file:
    with st.spinner("Building MP lookup…"):
        mp_indexes = build_mp_lookup(roster_file.read())
    st.sidebar.success(f"Roster loaded — {len(mp_indexes['lookup'])} MPs indexed.")

# ── Main: Hansard PDF upload ──────────────────────────────────────────────────
uploaded_files = st.file_uploader(
    "Drag & Drop up to 3 Hansard PDFs",
    type=["pdf"],
    accept_multiple_files=True,
)

if uploaded_files:
    if len(uploaded_files) > 3:
        st.error("Maximum 3 Hansard PDFs allowed.")
    else:
        st.subheader("Configure Page Ranges")
        cols        = st.columns(len(uploaded_files))
        page_ranges = []

        for idx, file in enumerate(uploaded_files):
            with cols[idx]:
                st.write(f"**{file.name}**")
                rng = st.text_input(
                    "Page Range (e.g. 10-105)",
                    key=f"range_{idx}",
                    placeholder="10-105",
                )
                page_ranges.append(rng)

        if st.button("🚀 Process Documents", use_container_width=True):
            with st.spinner("Extracting text and detecting speakers…"):
                combined: list[dict] = []
                has_error = False

                for idx, file in enumerate(uploaded_files):
                    try:
                        s, e = page_ranges[idx].split("-")
                        start_p, end_p = int(s.strip()), int(e.strip())
                    except Exception:
                        st.error(f"Invalid page range for {file.name}. Use 'start-end'.")
                        has_error = True
                        break

                    try:
                        data = process_hansard_pdf(file.read(), start_p, end_p, mp_indexes)
                        for item in data:
                            item['Document_Name'] = file.name
                        combined.extend(data)
                    except Exception as ex:
                        st.error(f"Failed processing {file.name}: {ex}")
                        has_error = True
                        break

                if not has_error:
                    if not combined:
                        st.warning(
                            "No speaker segments found. "
                            "Check your page range — the table of contents and "
                            "cover pages usually don't contain speech."
                        )
                        st.stop()

                    combined = normalize_speakers(combined)
                    df = pd.DataFrame(combined)

                    # ── Summary metrics ───────────────────────────────────────
                    c1, c2, c3, c4, c5 = st.columns(5)
                    c1.metric("Segments",        len(df))
                    c2.metric("Unique speakers", df["Speaker"].nunique())
                    c3.metric("With constituency",
                              int((df["Constituency"] != "").sum()))
                    c4.metric("With role tag",
                              int((df["Role"] != "").sum()))
                    c5.metric("Roster-matched",
                              int((df["Roster_Match"] != "—").sum()))

                    st.success(
                        f"Processing complete — {len(df)} speech segments extracted."
                    )

                    # ── Filters ───────────────────────────────────────────────
                    with st.expander("🔎 Filter results"):
                        speakers    = sorted(df["Speaker"].unique().tolist())
                        sel_speakers = st.multiselect("Filter by speaker", speakers)
                        if sel_speakers:
                            df = df[df["Speaker"].isin(sel_speakers)]

                    # ── Preview ───────────────────────────────────────────────
                    st.subheader("Data Preview")
                    display_cols = [
                        "Speaker", "Normalized_Speaker", "Role",
                        "Constituency", "Roster_Match",
                        "Speech", "Page", "Document_Name",
                    ]
                    st.dataframe(df[display_cols], use_container_width=True, height=420)

                    # ── Export ────────────────────────────────────────────────
                    st.subheader("Export Options")
                    col_e1, col_e2 = st.columns(2)

                    with col_e1:
                        st.download_button(
                            "📥 Download Excel (XLSX)",
                            data=dataframe_to_xlsx(df[display_cols]),
                            file_name="hansard_export.xlsx",
                            mime=(
                                "application/vnd.openxmlformats-officedocument"
                                ".spreadsheetml.sheet"
                            ),
                            use_container_width=True,
                        )
                    with col_e2:
                        st.download_button(
                            "📥 Download JSON",
                            data=df[display_cols].to_json(
                                orient="records", indent=4, force_ascii=False
                            ),
                            file_name="hansard_export.json",
                            mime="application/json",
                            use_container_width=True,
                        )
