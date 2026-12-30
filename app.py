import html
import os
import re
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import List, Literal

import streamlit as st
from google import genai
from google.genai import types
from pydantic import BaseModel, Field
from streamlit.errors import StreamlitSecretNotFoundError
from weasyprint import HTML

MAX_ZEICHEN = 800000

# Optional: GitHub-Knowledge-Base als Datenquelle (mit lokalem Fallback)
GITHUB_GUIDES = {
    "de": "https://raw.githubusercontent.com/<OWNER>/<REPO>/<BRANCH>/knowledge/geo_writing_guide_de.md",
    "en": "https://raw.githubusercontent.com/<OWNER>/<REPO>/<BRANCH>/knowledge/geo_writing_guide_en.md",
}
LOCAL_GUIDES = {
    "de": Path(__file__).parent / "knowledge" / "geo_writing_guide_de.md",
    "en": Path(__file__).parent / "knowledge" / "geo_writing_guide_en.md",
}

st.set_page_config(
    page_title="GEO- & Semantik-Auditor",
    page_icon="🚀",
    layout="wide",
)


# ==============================================================================
# 1. API-KEY-LOADER (STREAMLIT SECRETS FIRST)
# ==============================================================================
def get_gemini_api_key() -> str:
    """Liest GEMINI_API_KEY primär aus Streamlit Secrets (mit Env-Fallback)."""
    try:
        secret_key = st.secrets.get("GEMINI_API_KEY", "")
        if secret_key and str(secret_key).strip():
            return str(secret_key).strip()
    except StreamlitSecretNotFoundError:
        pass

    return os.getenv("GEMINI_API_KEY", "").strip()


def get_github_token() -> str:
    try:
        token = st.secrets.get("GITHUB_TOKEN", "")
        if token and str(token).strip():
            return str(token).strip()
    except StreamlitSecretNotFoundError:
        pass
    return os.getenv("GITHUB_TOKEN", "").strip()


@st.cache_data(ttl=3600, show_spinner=False)
def load_github_playbook(lang_code: str, token: str = "") -> tuple[str, str]:
    """Lädt das GEO-Playbook von GitHub (Raw), mit Fallback auf lokale Datei."""
    url = GITHUB_GUIDES.get(lang_code, "")
    if url and "<OWNER>" not in url:
        try:
            headers = {"User-Agent": "streamlit-geo-auditor/1.0"}
            if token:
                headers["Authorization"] = f"Bearer {token}"
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=8) as resp:
                content = resp.read().decode("utf-8").strip()
                if content:
                    return content, f"GitHub ({lang_code.upper()})"
        except Exception:
            pass

    local_path = LOCAL_GUIDES.get(lang_code)
    if local_path and local_path.exists():
        content = local_path.read_text(encoding="utf-8").strip()
        if content:
            return content, f"Lokal ({local_path.name})"

    return "", "Standard-Prompt (kein Playbook geladen)"


# ==============================================================================
# 2. SPRACHKONFIGURATION (DE / EN)
# ==============================================================================
UI_TEXT = {
    "de": {
        "title": "🚀 GEO- & Semantik-Auditor",
        "caption": "Gesamt-Audit in einem Durchlauf – Prüfung & Ausgabe wählbar in Deutsch oder Englisch.",
        "sidebar_header": "Einstellungen",
        "lang_label": "Sprache (Check & Ausgabe)",
        "use_gh_label": "GitHub-Playbook als Datenquelle nutzen",
        "model_label": "KI-Modell",
        "query_label": "Ziel-Suchanfrage / Keyword (optional)",
        "focus_label": "Stil & Schwerpunkt (optional)",
        "text_label": "Dein Text",
        "text_placeholder": f"Text einfügen (50 bis {MAX_ZEICHEN:,} Zeichen)...",
        "char_count": "Zeichen",
        "start_btn": "Gesamt-Audit starten",
        "spinner": "Führe GEO-Audit durch & generiere PDF...",
        "err_key": "Kein `GEMINI_API_KEY` gefunden. Bitte in `.streamlit/secrets.toml` oder Streamlit-Secrets hinterlegen.",
        "err_short": "Bitte mindestens 50 Zeichen eingeben.",
        "err_long": "Text zu lang",
        "metric_score": "GEO-Score",
        "metric_spots": "Textstellen",
        "download_pdf": "📄 PDF herunterladen",
        "tabs": ["Entitäten", "Textstellen", "Bausteine", "Master-Text"],
        "master_label": "Optimierter Text",
        "pdf_super": "Generative Engine Optimization (GEO) • Gesamt-Audit",
        "pdf_query": "Ziel-Suchanfrage",
        "pdf_focus": "Prüf-Schwerpunkt",
        "pdf_source": "Datenquelle",
        "pdf_date": "Erstellt am",
        "pdf_summary": "Gesamtbewertung",
        "pdf_sec1": "1. Entitäten- & Semantik-Check",
        "pdf_sec2": "2. Konkrete Textstellen-Optimierung",
        "pdf_sec3": "3. Fehlende strukturelle GEO-Bausteine",
        "pdf_sec4": "4. Komplett GEO-optimierte Master-Vorlage",
        "pdf_page": "Seite",
        "pdf_of": "von",
        "default_query": "Allgemeine KI-Sichtbarkeit",
        "default_focus": "Alle 7 GEO- & Semantik-Kriterien",
        "sys_prompt": """
Du bist ein leitender Auditor und Redakteur für Generative Engine Optimization (GEO), Semantik und RAG.
Prüfe den eingereichten Text in EINEM Durchlauf und liefere ALLE Ausgaben (inkl. JSON-Felder, Kategorien, Begründungen und Master-Text) ausschließlich auf DEUTSCH.

Stil- und Qualitätsprinzip:
- Flüssig, lebendig, natürlich und angenehm zu lesen – keine leeren Werbefloskeln, keine erfundenen Zahlen/Quellen.
- Nutze [Platzhalter] für fehlende Fakten oder Quellen.
- Prüfe alle 7 Kriterien: Entitäten-/Semantik-Klarheit, Direct-Answer-Snippets, Fakten-/Statistikdichte, E-E-A-T/Quellen, Chunk-Autonomie, Werbefloskeln vs. Stil, maschinenlesbare Struktur.
""",
    },
    "en": {
        "title": "🚀 GEO & Semantic Auditor",
        "caption": "Full single-pass audit – check & output selectable in English or German.",
        "sidebar_header": "Settings",
        "lang_label": "Language (Check & Output)",
        "use_gh_label": "Use GitHub playbook as data source",
        "model_label": "AI Model",
        "query_label": "Target search query / keyword (optional)",
        "focus_label": "Style & focus (optional)",
        "text_label": "Your text",
        "text_placeholder": f"Paste your text (50 to {MAX_ZEICHEN:,} characters)...",
        "char_count": "Characters",
        "start_btn": "Run full audit",
        "spinner": "Running GEO audit & generating PDF...",
        "err_key": "No `GEMINI_API_KEY` found. Please add it to `.streamlit/secrets.toml` or Streamlit Secrets.",
        "err_short": "Please enter at least 50 characters.",
        "err_long": "Text too long",
        "metric_score": "GEO Score",
        "metric_spots": "Issues",
        "download_pdf": "📄 Download PDF",
        "tabs": ["Entities", "Passages", "Blocks", "Master Text"],
        "master_label": "Optimized text",
        "pdf_super": "Generative Engine Optimization (GEO) • Full Audit",
        "pdf_query": "Target Query",
        "pdf_focus": "Focus",
        "pdf_source": "Data Source",
        "pdf_date": "Generated on",
        "pdf_summary": "Executive Summary",
        "pdf_sec1": "1. Entity & Semantic Check",
        "pdf_sec2": "2. Passage-Level Optimizations",
        "pdf_sec3": "3. Missing Structural GEO Blocks",
        "pdf_sec4": "4. Complete GEO-Optimized Master Draft",
        "pdf_page": "Page",
        "pdf_of": "of",
        "default_query": "General AI visibility",
        "default_focus": "All 7 GEO & semantic criteria",
        "sys_prompt": """
You are a senior editor and auditor for Generative Engine Optimization (GEO), semantics, and RAG.
Audit the submitted text in ONE pass and produce ALL outputs (including categories, rationales, suggestions, and the master draft) strictly in ENGLISH.

Style & quality rules:
- Fluent, natural, readable prose—no empty marketing fluff, no fabricated stats or sources.
- Use [brackets] for missing facts or citations.
- Evaluate all 7 criteria: entity/semantic clarity, direct-answer snippets, fact/metric density, E-E-A-T/sources, chunk autonomy, fluff vs. style, machine-readable structure.
""",
    },
}


# ==============================================================================
# 3. PYDANTIC-SCHEMAS (Structured Output)
# ==============================================================================
class GeoStelle(BaseModel):
    position_hinweis: str
    original_zitat: str
    prioritaet: Literal["HOCH", "MITTEL", "NIEDRIG", "HIGH", "MEDIUM", "LOW"]
    geo_kategorie: str
    warum_problematisch: str
    wie_optimieren: str
    was_schreiben_vorschlag: str


class EntitaetenSemantikBefund(BaseModel):
    entitaet_oder_begriff: str
    status: str
    semantische_pruefung: str
    empfohlene_prazisierung: str


class FehlenderBaustein(BaseModel):
    baustein_titel: str
    warum_wichtig: str
    fertige_vorlage: str


class GeoAuditReport(BaseModel):
    dokument_titel: str
    geo_score: int = Field(ge=0, le=100)
    executive_summary: str
    entitaeten_semantik_check: List[EntitaetenSemantikBefund]
    optimierungs_stellen: List[GeoStelle]
    fehlende_geo_bausteine: List[FehlenderBaustein]
    komplett_optimierter_text: str


# ==============================================================================
# 4. HILFSFUNKTIONEN & PDF-EXPORT
# ==============================================================================
def bereinige_dateinamen(titel: str) -> str:
    ersetzungen = {"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss"}
    sauber = titel.strip()
    for alt, neu in ersetzungen.items():
        sauber = sauber.replace(alt, neu)
    sauber = re.sub(r"[^a-zA-Z0-9_-]+", "_", sauber).strip("_")
    return sauber[:45] if sauber else "Text"


def ermittle_verfuegbares_modell(client: genai.Client, wunsch_modell: str) -> str:
    verfuegbar = []
    for m in client.models.list():
        name = getattr(m, "name", "")
        aktionen = getattr(m, "supported_actions", []) or []
        if "generateContent" in aktionen and "gemini" in name.lower():
            kurz = name.replace("models/", "")
            if not any(x in kurz for x in ("tts", "image", "embedding", "robotics", "computer-use")):
                verfuegbar.append(kurz)
    if wunsch_modell in verfuegbar:
        return wunsch_modell
    for bevorzugt in ["gemini-3.5-flash-lite", "gemini-3.5-flash", "gemini-3-flash-preview", "gemini-2.5-flash"]:
        if bevorzugt in verfuegbar:
            return bevorzugt
    return verfuegbar[0] if verfuegbar else wunsch_modell


def erstelle_geo_pdf_bytes(
    report: GeoAuditReport,
    lang_code: str,
    ziel_suchanfrage: str,
    zusatz_fokus: str,
    source_label: str,
) -> bytes:
    t = UI_TEXT[lang_code]
    jetzt = datetime.now().strftime("%d.%m.%Y %H:%M")
    score = max(0, min(100, int(report.geo_score)))

    if score >= 75:
        score_color, score_bg = "#15803d", "#dcfce7"
    elif score >= 45:
        score_color, score_bg = "#b45309", "#fef3c7"
    else:
        score_color, score_bg = "#b91c1c", "#fee2e2"

    prio_styles = {
        "HOCH": ("#991b1b", "#fee2e2"),
        "HIGH": ("#991b1b", "#fee2e2"),
        "MITTEL": ("#92400e", "#fef3c7"),
        "MEDIUM": ("#92400e", "#fef3c7"),
        "NIEDRIG": ("#1e40af", "#dbeafe"),
        "LOW": ("#1e40af", "#dbeafe"),
    }

    entitaeten_html = "".join(
        f"""
        <div class="card">
            <div class="card-header">
                <span class="step-num">{html.escape(item.entitaet_oder_begriff)}</span>
                <span class="badge cat-badge">{html.escape(item.status)}</span>
            </div>
            <p class="text-block">{html.escape(item.semantische_pruefung)}</p>
            <div class="optimized-box pre-wrap">{html.escape(item.empfohlene_prazisierung)}</div>
        </div>
        """
        for item in report.entitaeten_semantik_check
    )

    stellen_html = "".join(
        f"""
        <div class="card">
            <div class="card-header">
                <span class="step-num">#{idx} &bull; {html.escape(s.position_hinweis)}</span>
                <span class="badge" style="color:{prio_styles.get(s.prioritaet.upper(), ('#374151','#f3f4f6'))[0]}; background:{prio_styles.get(s.prioritaet.upper(), ('#374151','#f3f4f6'))[1]};">{html.escape(s.prioritaet)}</span>
                <span class="badge cat-badge">{html.escape(s.geo_kategorie)}</span>
            </div>
            <div class="quote-box">“{html.escape(s.original_zitat)}”</div>
            <p class="text-block">{html.escape(s.warum_problematisch)}</p>
            <p class="text-block"><strong>{html.escape(s.wie_optimieren)}</strong></p>
            <div class="optimized-box pre-wrap">{html.escape(s.was_schreiben_vorschlag)}</div>
        </div>
        """
        for idx, s in enumerate(report.optimierungs_stellen, start=1)
    )

    bausteine_html = "".join(
        f"""
        <div class="card">
            <span class="step-num">+ {html.escape(b.baustein_titel)}</span>
            <p class="text-block">{html.escape(b.warum_wichtig)}</p>
            <div class="optimized-box pre-wrap">{html.escape(b.fertige_vorlage)}</div>
        </div>
        """
        for b in report.fehlende_geo_bausteine
    )

    full_html = f"""
    <!DOCTYPE html>
    <html lang="{lang_code}">
    <head>
        <meta charset="UTF-8">
        <style>
            @page {{
                size: A4;
                margin: 18mm 16mm;
                @bottom-right {{
                    content: "{t['pdf_page']} " counter(page) " {t['pdf_of']} " counter(pages);
                    font-family: 'DejaVu Sans', sans-serif;
                    font-size: 8.5pt;
                    color: #6b7280;
                }}
            }}
            body {{ font-family: 'DejaVu Sans', Arial, sans-serif; font-size: 9.5pt; line-height: 1.5; color: #1f2937; }}
            .header {{ border-bottom: 2px solid #111827; padding-bottom: 10px; margin-bottom: 16px; }}
            .super-title {{ font-size: 8.5pt; text-transform: uppercase; color: #4f46e5; font-weight: bold; }}
            h1 {{ font-size: 17pt; margin: 4px 0; }}
            .meta {{ font-size: 8.5pt; color: #4b5563; }}
            .summary-grid {{ display: table; width: 100%; background: #f9fafb; border: 1px solid #e5e7eb; border-radius: 6px; padding: 12px; margin-bottom: 18px; }}
            .score-cell {{ display: table-cell; width: 110px; text-align: center; background: {score_bg}; color: {score_color}; border-radius: 6px; padding: 10px; }}
            .score-num {{ font-size: 22pt; font-weight: bold; }}
            .exec-cell {{ display: table-cell; vertical-align: middle; padding-left: 14px; }}
            h2 {{ font-size: 12.5pt; border-bottom: 1px solid #d1d5db; margin-top: 20px; }}
            .card {{ border: 1px solid #d1d5db; border-radius: 6px; padding: 10px 12px; margin-bottom: 12px; break-inside: avoid; }}
            .step-num {{ font-weight: bold; display: block; margin-bottom: 4px; }}
            .badge {{ display: inline-block; padding: 2px 6px; border-radius: 4px; font-size: 7.5pt; font-weight: bold; margin-right: 4px; }}
            .cat-badge {{ background: #eef2ff; color: #3730a3; }}
            .quote-box {{ background: #fff1f2; border-left: 3px solid #e11d48; padding: 6px 9px; font-style: italic; margin-bottom: 6px; }}
            .optimized-box {{ background: #ecfdf5; border-left: 3px solid #10b981; padding: 7px 9px; }}
            .pre-wrap {{ white-space: pre-wrap; word-wrap: break-word; }}
            .master-box {{ background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 6px; padding: 12px; white-space: pre-wrap; font-size: 9pt; }}
        </style>
    </head>
    <body>
        <div class="header">
            <div class="super-title">{html.escape(t["pdf_super"])}</div>
            <h1>{html.escape(report.dokument_titel)}</h1>
            <div class="meta">
                <strong>{html.escape(t["pdf_query"])}:</strong> {html.escape(ziel_suchanfrage or t["default_query"])}<br>
                <strong>{html.escape(t["pdf_focus"])}:</strong> {html.escape(zusatz_fokus or t["default_focus"])}<br>
                <strong>{html.escape(t["pdf_source"])}:</strong> {html.escape(source_label)}<br>
                <strong>{html.escape(t["pdf_date"])}:</strong> {jetzt}
            </div>
        </div>
        <div class="summary-grid">
            <div class="score-cell"><div class="score-num">{score}/100</div><div>{html.escape(t["metric_score"])}</div></div>
            <div class="exec-cell"><strong>{html.escape(t["pdf_summary"])}:</strong><br>{html.escape(report.executive_summary)}</div>
        </div>
        <h2>{html.escape(t["pdf_sec1"])}</h2>{entitaeten_html}
        <h2>{html.escape(t["pdf_sec2"])}</h2>{stellen_html}
        <h2>{html.escape(t["pdf_sec3"])}</h2>{bausteine_html}
        <h2 style="page-break-before: always;">{html.escape(t["pdf_sec4"])}</h2>
        <div class="master-box">{html.escape(report.komplett_optimierter_text)}</div>
    </body>
    </html>
    """
    return HTML(string=full_html).write_pdf()


# ==============================================================================
# 5. STREAMLIT-UI & AUSFÜHRUNG
# ==============================================================================
with st.sidebar:
    st.header("Sprache / Language")
    lang_choice = st.radio(
        "Check & Ausgabe",
        options=["Deutsch", "English"],
        horizontal=True,
        label_visibility="collapsed",
    )
    lang_code = "de" if lang_choice == "Deutsch" else "en"
    t = UI_TEXT[lang_code]

    st.header(t["sidebar_header"])
    use_gh_playbook = st.checkbox(t["use_gh_label"], value=True)
    modell_name = st.text_input(t["model_label"], value="gemini-3.5-flash-lite").replace("models/", "").strip()
    ziel_frage = st.text_input(t["query_label"])
    zusatz_fokus = st.text_input(t["focus_label"])

st.title(t["title"])
st.caption(t["caption"])

rohtext = st.text_area(
    t["text_label"],
    height=280,
    placeholder=t["text_placeholder"],
)

col_btn, col_count = st.columns([2, 1])
with col_count:
    st.caption(f"{t['char_count']}: {len(rohtext):,} / {MAX_ZEICHEN:,}")
start_clicked = col_btn.button(t["start_btn"], type="primary", use_container_width=True)

if start_clicked:
    api_key = get_gemini_api_key()
    if not api_key:
        st.error(t["err_key"])
        st.stop()
    if len(rohtext.strip()) < 50:
        st.error(t["err_short"])
        st.stop()
    if len(rohtext) > MAX_ZEICHEN:
        st.error(f"{t['err_long']} ({len(rohtext):,} / {MAX_ZEICHEN:,}).")
        st.stop()

    playbook_text, source_label = ("", "Standard-Prompt")
    if use_gh_playbook:
        playbook_text, source_label = load_github_playbook(lang_code, get_github_token())

    effective_system_prompt = t["sys_prompt"]
    if playbook_text:
        effective_system_prompt = (
            f"{effective_system_prompt}\n\n"
            f"REFERENCE PLAYBOOK ({source_label}):\n{playbook_text}"
        )

    with st.spinner(t["spinner"]):
        client = genai.Client(api_key=api_key)
        user_prompt = f"""
        OUTPUT_LANGUAGE: {lang_choice}
        TARGET_QUERY: {ziel_frage or t["default_query"]}
        FOCUS: {zusatz_fokus or t["default_focus"]}

        TEXT:
        ---
        {rohtext}
        ---
        """
        config = types.GenerateContentConfig(
            system_instruction=effective_system_prompt,
            response_mime_type="application/json",
            response_schema=GeoAuditReport,
            temperature=0.35,
            max_output_tokens=16384,
        )

        try:
            response = client.models.generate_content(
                model=modell_name,
                contents=user_prompt,
                config=config,
            )
        except Exception as err:
            err_str = str(err).lower()
            if any(k in err_str for k in ("404", "not_found", "not found", "not supported")):
                fallback = ermittle_verfuegbares_modell(client, modell_name)
                if fallback == modell_name:
                    raise
                response = client.models.generate_content(
                    model=fallback,
                    contents=user_prompt,
                    config=config,
                )
            else:
                raise

        report = response.parsed or GeoAuditReport.model_validate_json(response.text)
        pdf_bytes = erstelle_geo_pdf_bytes(report, lang_code, ziel_frage, zusatz_fokus, source_label)
        zeitstempel = datetime.now().strftime("%Y%m%d_%H%M")
        dateiname = f"GEO_Audit_{lang_code.upper()}_{bereinige_dateinamen(report.dokument_titel)}_{zeitstempel}.pdf"

        st.session_state["geo_report"] = report
        st.session_state["geo_pdf_bytes"] = pdf_bytes
        st.session_state["geo_pdf_name"] = dateiname
        st.session_state["geo_lang"] = lang_code

if "geo_report" in st.session_state:
    report: GeoAuditReport = st.session_state["geo_report"]
    ui = UI_TEXT[st.session_state.get("geo_lang", lang_code)]
    st.divider()

    m1, m2, m3 = st.columns([1, 1, 2])
    m1.metric(ui["metric_score"], f"{report.geo_score}/100")
    m2.metric(ui["metric_spots"], len(report.optimierungs_stellen))
    m3.download_button(
        label=ui["download_pdf"],
        data=st.session_state["geo_pdf_bytes"],
        file_name=st.session_state["geo_pdf_name"],
        mime="application/pdf",
        use_container_width=True,
    )
    st.write(report.executive_summary)

    tab1, tab2, tab3, tab4 = st.tabs(ui["tabs"])
    with tab1:
        for item in report.entitaeten_semantik_check:
            with st.expander(f"{item.entitaet_oder_begriff} — {item.status}"):
                st.write(item.semantische_pruefung)
                st.success(item.empfohlene_prazisierung)
    with tab2:
        for i, s in enumerate(report.optimierungs_stellen, 1):
            with st.expander(f"#{i} {s.position_hinweis} [{s.prioritaet}]"):
                st.caption(s.geo_kategorie)
                st.markdown(f"> {s.original_zitat}")
                st.write(s.warum_problematisch)
                st.write(s.wie_optimieren)
                st.success(s.was_schreiben_vorschlag)
    with tab3:
        for b in report.fehlende_geo_bausteine:
            with st.expander(b.baustein_titel):
                st.write(b.warum_wichtig)
                st.code(b.fertige_vorlage, language=None)
    with tab4:
        st.text_area(ui["master_label"], value=report.komplett_optimierter_text, height=400)
