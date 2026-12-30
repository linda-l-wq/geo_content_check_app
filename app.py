import html
import os
import re
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import List, Literal
from urllib.parse import urlparse

import streamlit as st
import streamlit.components.v1 as components
from google import genai
from google.genai import types
from pydantic import BaseModel, Field
from streamlit.errors import StreamlitSecretNotFoundError

try:
    from weasyprint import HTML as WeasyHTML

    WEASYPRINT_AVAILABLE = True
except Exception:
    WeasyHTML = None
    WEASYPRINT_AVAILABLE = False

MAX_ZEICHEN = 15000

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
# 1. API-KEY-LOADER & GITHUB-PLAYBOOK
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

    return "", "Standard-Prompt"


# ==============================================================================
# 2. TEXT-EXTRAKTION (RICH-PASTE, DATEI & URL)
# ==============================================================================
def html_zu_strukturiertem_text(raw_html: str) -> str:
    """Extrahiert Haupttext und erhält H1–H6 sowie Listen grob als Markdown."""
    cleaned = re.sub(
        r"<(script|style|noscript|svg|nav|footer|header|aside)[^>]*>.*?</\1>",
        " ",
        raw_html,
        flags=re.S | re.I,
    )
    main_match = re.search(
        r"<(main|article)[^>]*>(.*?)</\1>", cleaned, flags=re.S | re.I
    )
    if main_match:
        cleaned = main_match.group(2)

    cleaned = re.sub(
        r"<h([1-6])[^>]*>(.*?)</h\1>",
        lambda m: f"\n\n{'#' * int(m.group(1))} {re.sub(r'<[^>]+>', ' ', m.group(2)).strip()}\n\n",
        cleaned,
        flags=re.S | re.I,
    )
    cleaned = re.sub(
        r"<li[^>]*>(.*?)</li>",
        lambda m: f"\n- {re.sub(r'<[^>]+>', ' ', m.group(1)).strip()}",
        cleaned,
        flags=re.S | re.I,
    )
    cleaned = re.sub(
        r"</(p|div|tr|blockquote|section|pre)>", "\n\n", cleaned, flags=re.I
    )
    cleaned = re.sub(r"<br\s*/?>", "\n", cleaned, flags=re.I)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)

    text = html.unescape(cleaned)
    text = re.sub(r"[ \t\r]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text


def extrahiere_text_aus_upload(uploaded_file) -> tuple[str, str]:
    """Gibt (text_fuer_audit, format_hinweis) aus einer hochgeladenen Datei zurück."""
    raw = uploaded_file.getvalue().decode("utf-8", errors="replace")
    suffix = Path(uploaded_file.name).suffix.lower()
    if suffix in {".html", ".htm"}:
        return html_zu_strukturiertem_text(raw), "HTML → strukturiert"
    return raw, suffix.lstrip(".") or "text"


@st.cache_data(ttl=1800, show_spinner=False)
def lade_text_von_url(url: str) -> tuple[str, str]:
    """Lädt eine URL und gibt (extrahierter_text, status_info) zurück."""
    cleaned_url = url.strip()
    parsed = urlparse(cleaned_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Bitte eine gültige http:// oder https:// URL eingeben.")

    req = urllib.request.Request(
        cleaned_url,
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; GEO-Auditor/1.0)",
            "Accept": "text/html,text/plain,text/markdown;q=0.9,*/*;q=0.8",
        },
    )
    with urllib.request.urlopen(req, timeout=12) as resp:
        content_type = (resp.headers.get("Content-Type") or "").lower()
        raw = resp.read().decode("utf-8", errors="replace")

    if "html" in content_type or "<html" in raw[:500].lower():
        return html_zu_strukturiertem_text(raw), "URL (HTML → strukturiert)"
    return raw.strip(), "URL (Text/Markdown)"


def rich_paste_editor(labels: dict, height: int = 240) -> str:
    """Ermöglicht Copy & Paste mit sichtbarer Formatierung (contenteditable)."""
    component_html = f"""
    <div style="font-family: system-ui, -apple-system, sans-serif;">
      <div style="display:flex; gap:6px; margin-bottom:8px; flex-wrap:wrap;">
        <button type="button" onclick="fmt('bold')" style="padding:4px 9px; border-radius:5px; border:1px solid #cbd5e1; background:#f8fafc; cursor:pointer;"><b>B</b></button>
        <button type="button" onclick="fmt('italic')" style="padding:4px 9px; border-radius:5px; border:1px solid #cbd5e1; background:#f8fafc; cursor:pointer;"><i>I</i></button>
        <button type="button" onclick="fmt('formatBlock','H2')" style="padding:4px 9px; border-radius:5px; border:1px solid #cbd5e1; background:#f8fafc; cursor:pointer;">H2</button>
        <button type="button" onclick="fmt('formatBlock','H3')" style="padding:4px 9px; border-radius:5px; border:1px solid #cbd5e1; background:#f8fafc; cursor:pointer;">H3</button>
        <button type="button" onclick="fmt('insertUnorderedList')" style="padding:4px 9px; border-radius:5px; border:1px solid #cbd5e1; background:#f8fafc; cursor:pointer;">• List</button>
        <button type="button" onclick="clearEditor()" style="padding:4px 9px; border-radius:5px; border:1px solid #cbd5e1; background:#fff; cursor:pointer;">{html.escape(labels["clear_btn"])}</button>
      </div>
      <div id="editor" contenteditable="true"
           style="min-height:{height}px; max-height:420px; overflow:auto; padding:12px;
                  border:1px solid #cbd5e1; border-radius:8px; background:#ffffff; color:#111827;
                  line-height:1.55;">
        {html.escape(labels["editor_placeholder"])}
      </div>
      <div style="margin-top:8px; display:flex; gap:10px; align-items:center; flex-wrap:wrap;">
        <button type="button" onclick="copyHtmlToClipboard()"
                style="padding:6px 12px; border-radius:6px; border:1px solid #4f46e5;
                       background:#4f46e5; color:#fff; cursor:pointer; font-weight:600;">
          {html.escape(labels["copy_html_btn"])}
        </button>
        <span id="status" style="font-size:12px; color:#4b5563;"></span>
      </div>
    </div>
    <script>
      function fmt(cmd, val = null) {{
        document.execCommand(cmd, false, val);
      }}
      function clearEditor() {{
        document.getElementById('editor').innerHTML = '';
      }}
      function copyHtmlToClipboard() {{
        const htmlContent = document.getElementById('editor').innerHTML;
        navigator.clipboard.writeText(htmlContent).then(() => {{
          document.getElementById('status').textContent = {labels["copied_msg"]!r};
        }}).catch(() => {{
          document.getElementById('status').textContent = {labels["copy_err_msg"]!r};
        }});
      }}
    </script>
    """
    components.html(component_html, height=height + 120, scrolling=False)
    return st.text_area(
        labels["paste_payload_label"],
        height=140,
        key="rich_paste_payload",
        placeholder=labels["paste_payload_placeholder"],
    )


# ==============================================================================
# 3. SPRACHKONFIGURATION (DE / EN)
# ==============================================================================
UI_TEXT = {
    "de": {
        "title": "🚀 GEO- & Semantik-Auditor",
        "caption": "Gesamt-Audit in einem Durchlauf – Prüfung & Ausgabe in Deutsch oder Englisch.",
        "sidebar_header": "Einstellungen",
        "use_gh_label": "GitHub-Playbook als Datenquelle nutzen",
        "model_label": "KI-Modell",
        "query_label": "Ziel-Suchanfrage / Keyword (optional)",
        "focus_label": "Stil & Schwerpunkt (optional)",
        "input_tabs": ["Formatiert / Text", "Datei-Upload", "URL"],
        "input_modes": ["Formatierter Editor (Copy & Paste)", "Markdown / Plaintext"],
        "editor_placeholder": "Hier formatierten Text einfügen (Strg+V / Cmd+V)...",
        "copy_html_btn": "HTML für Audit kopieren",
        "clear_btn": "Leeren",
        "copied_msg": "HTML kopiert – jetzt unten einfügen.",
        "copy_err_msg": "Kopieren fehlgeschlagen – bitte manuell markieren.",
        "paste_payload_label": "Übernommener Text / HTML für das Audit",
        "paste_payload_placeholder": "Nach 'HTML für Audit kopieren' hier einfügen (oder direkt Markdown/HTML einfügen)...",
        "text_label": "Dein Text (Markdown / strukturiert)",
        "text_placeholder": f"Text oder Markdown einfügen (50 bis {MAX_ZEICHEN:,} Zeichen)...",
        "upload_label": "Formatierte Datei laden (.md, .html, .txt)",
        "url_label": "Seiten-URL",
        "url_placeholder": "https://beispiel.de/artikel",
        "url_btn": "URL laden",
        "url_preview": "Extrahierter Inhalt (vor dem Audit prüfbar)",
        "preview_exp": "Formatierte Vorschau (Markdown)",
        "char_count": "Zeichen",
        "start_btn": "Gesamt-Audit starten",
        "spinner": "Führe GEO-Audit durch & erstelle Export...",
        "err_key": "Kein `GEMINI_API_KEY` gefunden. Bitte in `.streamlit/secrets.toml` oder Streamlit-Secrets hinterlegen.",
        "err_short": "Bitte mindestens 50 Zeichen eingeben.",
        "err_long": "Text zu lang",
        "err_url": "URL konnte nicht geladen werden",
        "metric_score": "GEO-Score",
        "metric_spots": "Textstellen",
        "download_pdf": "📄 PDF herunterladen",
        "download_html": "🌐 HTML-Report herunterladen (PDF-Fallback)",
        "pdf_fallback_info": "WeasyPrint ist in dieser Umgebung nicht verfügbar – Export läuft als HTML.",
        "tabs": ["Entitäten", "Textstellen", "Bausteine", "Master-Text"],
        "master_label": "Optimierter Text (Roh-Markdown)",
        "master_raw_exp": "Roh-Markdown zum Kopieren",
        "pdf_super": "Generative Engine Optimization (GEO) • Gesamt-Audit",
        "pdf_query": "Ziel-Suchanfrage",
        "pdf_focus": "Prüf-Schwerpunkt",
        "pdf_format": "Eingabeformat",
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
Prüfe den eingereichten Text in EINEM Durchlauf und liefere ALLE Ausgaben (inkl. Kategorien, Begründungen, Vorschlägen und Master-Text) ausschließlich auf DEUTSCH.

Stil- und Qualitätsprinzip:
- Flüssig, lebendig, natürlich und angenehm zu lesen – keine leeren Werbefloskeln, keine erfundenen Zahlen/Quellen.
- Nutze [Platzhalter] für fehlende Fakten oder Quellen.
- Prüfe alle 7 Kriterien: Entitäten-/Semantik-Klarheit, Direct-Answer-Snippets, Fakten-/Statistikdichte, E-E-A-T/Quellen, Chunk-Autonomie, Werbefloskeln vs. Stil, maschinenlesbare Struktur.
""",
    },
    "en": {
        "title": "🚀 GEO & Semantic Auditor",
        "caption": "Full single-pass audit – check & output in English or German.",
        "sidebar_header": "Settings",
        "use_gh_label": "Use GitHub playbook as data source",
        "model_label": "AI Model",
        "query_label": "Target search query / keyword (optional)",
        "focus_label": "Style & focus (optional)",
        "input_tabs": ["Formatted / Text", "File Upload", "URL"],
        "input_modes": ["Formatted Editor (Copy & Paste)", "Markdown / Plaintext"],
        "editor_placeholder": "Paste formatted text here (Ctrl+V / Cmd+V)...",
        "copy_html_btn": "Copy HTML for audit",
        "clear_btn": "Clear",
        "copied_msg": "HTML copied – paste it below.",
        "copy_err_msg": "Copy failed – please select manually.",
        "paste_payload_label": "Captured text / HTML for the audit",
        "paste_payload_placeholder": "Paste here after 'Copy HTML for audit' (or paste Markdown/HTML directly)...",
        "text_label": "Your text (Markdown / structured)",
        "text_placeholder": f"Paste text or Markdown (50 to {MAX_ZEICHEN:,} characters)...",
        "upload_label": "Upload formatted file (.md, .html, .txt)",
        "url_label": "Page URL",
        "url_placeholder": "https://example.com/article",
        "url_btn": "Fetch URL",
        "url_preview": "Extracted content (editable before audit)",
        "preview_exp": "Formatted preview (Markdown)",
        "char_count": "Characters",
        "start_btn": "Run full audit",
        "spinner": "Running GEO audit & building export...",
        "err_key": "No `GEMINI_API_KEY` found. Please add it to `.streamlit/secrets.toml` or Streamlit Secrets.",
        "err_short": "Please enter at least 50 characters.",
        "err_long": "Text too long",
        "err_url": "Failed to fetch URL",
        "metric_score": "GEO Score",
        "metric_spots": "Issues",
        "download_pdf": "📄 Download PDF",
        "download_html": "🌐 Download HTML report (PDF fallback)",
        "pdf_fallback_info": "WeasyPrint is unavailable in this environment – exporting HTML instead.",
        "tabs": ["Entities", "Passages", "Blocks", "Master Text"],
        "master_label": "Optimized text (raw Markdown)",
        "master_raw_exp": "Raw Markdown to copy",
        "pdf_super": "Generative Engine Optimization (GEO) • Full Audit",
        "pdf_query": "Target Query",
        "pdf_focus": "Focus",
        "pdf_format": "Input Format",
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
# 4. PYDANTIC-SCHEMAS (Structured Output)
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
# 5. HILFSFUNKTIONEN & EXPORT (HTML / PDF)
# ==============================================================================
def bereinige_dateinamen(titel: str) -> str:
    ersetzungen = {
        "ä": "ae", "ö": "oe", "ü": "ue",
        "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss",
    }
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
    for bevorzugt in [
        "gemini-3.5-flash-lite",
        "gemini-3.5-flash",
        "gemini-3-flash-preview",
        "gemini-2.5-flash",
    ]:
        if bevorzugt in verfuegbar:
            return bevorzugt
    return verfuegbar[0] if verfuegbar else wunsch_modell


def erstelle_report_html(
    report: GeoAuditReport,
    lang_code: str,
    ziel_suchanfrage: str,
    zusatz_fokus: str,
    format_hinweis: str,
    source_label: str,
) -> str:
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

    return f"""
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
                <strong>{html.escape(t["pdf_format"])}:</strong> {html.escape(format_hinweis)}<br>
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


def erstelle_geo_pdf_bytes(report_html: str) -> bytes | None:
    if not WEASYPRINT_AVAILABLE or WeasyHTML is None:
        return None
    try:
        return WeasyHTML(string=report_html).write_pdf()
    except Exception:
        return None


# ==============================================================================
# 6. STREAMLIT-UI & AUSFÜHRUNG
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
    modell_name = (
        st.text_input(t["model_label"], value="gemini-3.5-flash-lite")
        .replace("models/", "")
        .strip()
    )
    ziel_frage = st.text_input(t["query_label"])
    zusatz_fokus = st.text_input(t["focus_label"])

st.title(t["title"])
st.caption(t["caption"])

tab_txt, tab_file, tab_url = st.tabs(t["input_tabs"])

rohtext = ""
format_hinweis = "Markdown / Text"
source_url = ""

with tab_txt:
    mode = st.radio(
        "Input",
        options=t["input_modes"],
        horizontal=True,
        label_visibility="collapsed",
    )
    if mode == t["input_modes"][0]:
        raw_payload = rich_paste_editor(t)
        if raw_payload.strip():
            if "<" in raw_payload and ">" in raw_payload:
                rohtext = html_zu_strukturiertem_text(raw_payload)
                format_hinweis = "Rich-Paste (HTML → strukturiert)"
            else:
                rohtext = raw_payload
                format_hinweis = "Rich-Paste (Markdown/Text)"
    else:
        rohtext = st.text_area(
            t["text_label"],
            height=280,
            placeholder=t["text_placeholder"],
        )

with tab_file:
    uploaded = st.file_uploader(
        t["upload_label"],
        type=["md", "markdown", "html", "htm", "txt"],
    )
    if uploaded is not None:
        rohtext, format_hinweis = extrahiere_text_aus_upload(uploaded)
        st.caption(f"{uploaded.name} ({format_hinweis})")

with tab_url:
    url_input = st.text_input(t["url_label"], placeholder=t["url_placeholder"])
    if st.button(t["url_btn"]):
        try:
            fetched_text, fetched_fmt = lade_text_von_url(url_input)
            st.session_state["url_text"] = fetched_text
            st.session_state["url_format"] = fetched_fmt
            st.session_state["url_source"] = url_input.strip()
        except Exception as exc:
            st.error(f"{t['err_url']}: {exc}")

    if st.session_state.get("url_text"):
        source_url = st.session_state.get("url_source", "")
        format_hinweis = st.session_state.get("url_format", "URL")
        st.caption(source_url)
        rohtext = st.text_area(
            t["url_preview"],
            value=st.session_state["url_text"],
            height=220,
            key="url_preview_area",
        )
        st.session_state["url_text"] = rohtext

if rohtext.strip():
    with st.expander(t["preview_exp"], expanded=False):
        st.markdown(rohtext)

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
        INPUT_FORMAT: {format_hinweis}
        SOURCE_URL: {source_url or "n/a"}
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
        report_html = erstelle_report_html(
            report, lang_code, ziel_frage, zusatz_fokus, format_hinweis, source_label
        )
        pdf_bytes = erstelle_geo_pdf_bytes(report_html)

        zeitstempel = datetime.now().strftime("%Y%m%d_%H%M")
        basis_name = f"GEO_Audit_{lang_code.upper()}_{bereinige_dateinamen(report.dokument_titel)}_{zeitstempel}"

        st.session_state["geo_report"] = report
        st.session_state["geo_report_html"] = report_html
        st.session_state["geo_pdf_bytes"] = pdf_bytes
        st.session_state["geo_export_base"] = basis_name
        st.session_state["geo_lang"] = lang_code

if "geo_report" in st.session_state:
    report: GeoAuditReport = st.session_state["geo_report"]
    ui = UI_TEXT[st.session_state.get("geo_lang", lang_code)]
    base_name = st.session_state.get("geo_export_base", "GEO_Audit")
    pdf_bytes = st.session_state.get("geo_pdf_bytes")
    report_html = st.session_state.get("geo_report_html", "")

    st.divider()
    m1, m2, m3 = st.columns([1, 1, 2])
    m1.metric(ui["metric_score"], f"{report.geo_score}/100")
    m2.metric(ui["metric_spots"], len(report.optimierungs_stellen))

    if pdf_bytes:
        m3.download_button(
            label=ui["download_pdf"],
            data=pdf_bytes,
            file_name=f"{base_name}.pdf",
            mime="application/pdf",
            use_container_width=True,
        )
    else:
        st.caption(ui["pdf_fallback_info"])
        m3.download_button(
            label=ui["download_html"],
            data=report_html.encode("utf-8"),
            file_name=f"{base_name}.html",
            mime="text/html",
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
        st.markdown(report.komplett_optimierter_text)
        with st.expander(ui["master_raw_exp"]):
            st.text_area(
                ui["master_label"],
                value=report.komplett_optimierter_text,
                height=350,
            )
