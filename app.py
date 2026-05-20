import streamlit as st
import fitz  # PyMuPDF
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

# ---------------------------
# Regex Patterns
# ---------------------------

# Fix 3 – include Unicode right-quote (U+2018/U+2019) used by the PDF
# Fix 2 – UNCLOSED_RE handles missing closing ] before the colon
_CHAR_CLASS = r"[a-zA-Z\s\(\)@\-\'\u2018\u2019\.]"

SPEAKER_RE = re.compile(
    rf"^([A-Z]{_CHAR_CLASS}+?)(?:\s*\[([^\]]*)\])?\s*:\s*(.*)",
    re.MULTILINE | re.DOTALL,
)

UNCLOSED_RE = re.compile(
    rf"^([A-Z]{_CHAR_CLASS}+?)\s*\[([A-Z]{_CHAR_CLASS}+?)\s*:\s*(.*)",
    re.MULTILINE | re.DOTALL,
)

# Fix 1 – signals that the bracket contains a personal name, not a constituency
_NAME_SIGNALS = ("bin ", "binti ", "Dato", "Datuk", "Tan Sri", "Tun ", "Dr. ")


def _is_personal_name(text: str) -> bool:
    return any(sig in text for sig in _NAME_SIGNALS)


def _parse_speaker_block(text: str) -> dict | None:
    """
    Returns a dict with keys: speaker, role, constituency, speech
    or None if the block doesn't start with a speaker line.

    Fix 1: when the bracket content looks like a personal name
           (contains 'bin', 'Dato', etc.) the outer text is a
           ministerial/official role; the bracket holds the real name.
    Fix 2: also matches blocks where the closing ] is absent
           (OCR/PDF artefact seen in Timbalan PM entry).
    Fix 3: regex allows Unicode right-quotes in names.
    """
    m = SPEAKER_RE.match(text)
    if m:
        outer  = m.group(1).replace("\n", " ").strip()
        bracket = (m.group(2) or "").replace("\n", " ").strip()
        speech  = (m.group(3) or "").strip()

        if bracket and _is_personal_name(bracket):
            # Fix 1: bracket = real name, outer = ministerial role
            return {"speaker": bracket, "role": outer, "constituency": "", "speech": speech}
        return {"speaker": outer, "role": "", "constituency": bracket, "speech": speech}

    # Fix 2: try unclosed-bracket fallback
    m2 = UNCLOSED_RE.match(text)
    if m2:
        outer  = m2.group(1).replace("\n", " ").strip()
        bracket = m2.group(2).replace("\n", " ").strip()
        speech  = (m2.group(3) or "").strip()

        if _is_personal_name(bracket):
            return {"speaker": bracket, "role": outer, "constituency": "", "speech": speech}
        return {"speaker": outer, "role": "", "constituency": bracket, "speech": speech}

    return None


# ---------------------------
# PDF Processing
# ---------------------------
def process_hansard_pdf(file_bytes: bytes, start_page: int, end_page: int) -> list[dict]:
    """
    Extract speaker turns from a Hansard PDF.

    Improvements over v1
    --------------------
    Fix 1  Name-in-bracket: ministerial roles like
           "Perdana Menteri [Dato' Seri Anwar bin Ibrahim]:" are now
           correctly mapped — real name becomes Speaker, role goes to
           the new Role column instead of the Constituency column.
    Fix 2  Unclosed bracket: entries like
           "Timbalan Perdana Menteri [Dato' Seri Dr. Ahmad Zahid bin Hamidi:"
           (missing closing ]) are no longer silently dropped.
    Fix 3  Unicode apostrophe U+2019 is now included in the regex so
           names containing curly-quote Dato' match correctly.
    Fix 4  Constituency back-fill: a lookup table is built during the
           first pass; entries that appear without a constituency bracket
           are filled from the lookup in a second pass.
    """
    transcript: list[dict] = []
    # Fix 4 – build speaker → constituency lookup during extraction
    constituency_lookup: dict[str, str] = {}

    with fitz.open(stream=file_bytes, filetype="pdf") as doc:
        start_idx = max(0, start_page - 1)
        end_idx   = min(len(doc), end_page)

        current_speaker      = None
        current_role         = ""
        current_constituency = ""
        current_speech: list[str] = []
        current_page         = start_idx + 1

        for i in range(start_idx, end_idx):
            page   = doc[i]
            blocks = page.get_text("blocks")

            for block in blocks:
                text = block[4].strip()
                if not text:
                    continue
                # Skip standalone page numbers or DR./■ header artefacts
                if re.match(r"^\d+$", text) or text.startswith(("DR.", "■")):
                    continue

                parsed = _parse_speaker_block(text)

                if parsed:
                    # Flush previous speaker
                    if current_speaker:
                        transcript.append(
                            {
                                "Speaker":      current_speaker,
                                "Role":         current_role,
                                "Constituency": current_constituency,
                                "Speech":       "\n".join(current_speech).strip(),
                                "Page":         current_page,
                            }
                        )

                    current_speaker      = parsed["speaker"]
                    current_role         = parsed["role"]
                    current_constituency = parsed["constituency"]
                    current_page         = i + 1

                    # Fix 4 – record constituency whenever we see one
                    if current_constituency:
                        constituency_lookup[current_speaker] = current_constituency

                    current_speech = [parsed["speech"]] if parsed["speech"] else []

                else:
                    if current_speaker:
                        current_speech.append(text.replace("\n", " "))

        # Flush last speaker
        if current_speaker:
            transcript.append(
                {
                    "Speaker":      current_speaker,
                    "Role":         current_role,
                    "Constituency": current_constituency,
                    "Speech":       "\n".join(current_speech).strip(),
                    "Page":         current_page,
                }
            )

    # Fix 4 – back-fill missing constituencies from lookup
    for entry in transcript:
        if not entry["Constituency"] and entry["Speaker"] in constituency_lookup:
            entry["Constituency"] = constituency_lookup[entry["Speaker"]]

    return transcript


# ---------------------------
# Normalize Speaker Names
# ---------------------------
_TITLES = [
    "Yang Berhormat ", "Yang Amat Berhormat ",
    "Dato\u2019 Seri ", "Dato\u2018 Seri ",
    "Dato' Seri ", "Dato' Sri ", "Datuk Seri ",
    "Datuk ", "Dato\u2019 ", "Dato\u2018 ", "Dato' ",
    "Tan Sri ", "Tun ",
    "Dr. ", "Tuan ", "Puan ",
    "Haji ", "Hajjah ",
    "Panglima ", "Ir. ", "Ts. ",
]


def normalize_speakers(transcript: list[dict]) -> list[dict]:
    for entry in transcript:
        clean = entry["Speaker"]
        for title in _TITLES:
            clean = re.compile(re.escape(title), re.IGNORECASE).sub("", clean)
        entry["Normalized_Speaker"] = clean.strip()
    return transcript


# ---------------------------
# Excel Export
# ---------------------------
def dataframe_to_xlsx(df: pd.DataFrame) -> bytes:
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="Transcript")
    return output.getvalue()


# ---------------------------
# UI
# ---------------------------
st.markdown("<h1>Hansard <span>Extractor</span></h1>", unsafe_allow_html=True)
st.markdown(
    "<p style='text-align:center;color:#94a3b8;margin-bottom:2rem;'>V2 — "
    "improved speaker detection, role/name separation, constituency back-fill</p>",
    unsafe_allow_html=True,
)

uploaded_files = st.file_uploader(
    "Drag & Drop up to 3 PDFs here",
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
                    "Page Range (e.g. 15-50)",
                    key=f"range_{idx}",
                    placeholder="15-50",
                )
                page_ranges.append(rng)

        if st.button("🚀 Process Documents", use_container_width=True):
            with st.spinner("Extracting text and detecting speakers…"):
                combined_transcript: list[dict] = []
                has_error = False

                for idx, file in enumerate(uploaded_files):
                    try:
                        start_str, end_str = page_ranges[idx].split("-")
                        start_p = int(start_str.strip())
                        end_p   = int(end_str.strip())
                    except Exception:
                        st.error(f"Invalid page range for {file.name}. Use 'start-end'.")
                        has_error = True
                        break

                    try:
                        file_bytes = file.read()
                        transcript = process_hansard_pdf(file_bytes, start_p, end_p)
                        for item in transcript:
                            item["Document_Name"] = file.name
                        combined_transcript.extend(transcript)
                    except Exception as e:
                        st.error(f"Failed processing {file.name}: {e}")
                        has_error = True
                        break

                if not has_error:
                    combined_transcript = normalize_speakers(combined_transcript)

                    # ── Summary metrics ──────────────────────────────────────
                    df = pd.DataFrame(combined_transcript)

                    col_m1, col_m2, col_m3, col_m4 = st.columns(4)
                    col_m1.metric("Total segments",    len(df))
                    col_m2.metric("Unique speakers",   df["Speaker"].nunique())
                    col_m3.metric("With constituency", int((df["Constituency"] != "").sum()))
                    col_m4.metric("With role tag",     int((df["Role"] != "").sum()))

                    st.success(
                        f"Processing complete — {len(combined_transcript)} speech segments extracted."
                    )

                    # ── Filters ───────────────────────────────────────────────
                    with st.expander("🔎 Filter results"):
                        speakers = sorted(df["Speaker"].unique().tolist())
                        sel_speakers = st.multiselect("Filter by speaker", speakers)
                        if sel_speakers:
                            df = df[df["Speaker"].isin(sel_speakers)]

                    # ── Preview ───────────────────────────────────────────────
                    st.subheader("Data Preview")
                    # Show Role column only when it has data
                    display_cols = ["Speaker", "Role", "Constituency", "Speech", "Page", "Document_Name"]
                    st.dataframe(df[display_cols], use_container_width=True, height=420)

                    # ── Export ────────────────────────────────────────────────
                    st.subheader("Export Options")
                    col_e1, col_e2 = st.columns(2)

                    with col_e1:
                        xlsx_data = dataframe_to_xlsx(df[display_cols])
                        st.download_button(
                            "📥 Download Excel (XLSX)",
                            data=xlsx_data,
                            file_name="hansard_export.xlsx",
                            mime=(
                                "application/vnd.openxmlformats-officedocument"
                                ".spreadsheetml.sheet"
                            ),
                            use_container_width=True,
                        )

                    with col_e2:
                        json_str = df[display_cols].to_json(orient="records", indent=4, force_ascii=False)
                        st.download_button(
                            "📥 Download JSON",
                            data=json_str,
                            file_name="hansard_export.json",
                            mime="application/json",
                            use_container_width=True,
                        )
