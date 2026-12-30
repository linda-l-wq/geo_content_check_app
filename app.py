import html
import os
import re
from datetime import datetime
from typing import List, Literal

import streamlit as st
from google import genai
from google.genai import types
from pydantic import BaseModel, Field
from weasyprint import HTML

MAX_ZEICHEN = 8000

st.set_page_config(
    page_title="GEO- & Semantik-Auditor",
    page_icon="🚀",
    layout="wide",
)

# ==============================================================================
# 1. PYDANTIC-SCHEMAS & SYSTEM-PROMPT
# ==============================================================================
class GeoStelle(BaseModel):
    position_hinweis: str
    original_zitat: str
    prioritaet: Literal["HOCH", "MITTEL", "NIEDRIG"]
    geo_kategorie: Literal[
        "Fehlendes Direct-Answer-Snippet",
        "Vage Aussage statt Statistik/Zahlen",
        "Fehlende Quellen-/Autoritätsbelege",
        "Unklare Entitäten & Semantik (vage Begriffe/Bezüge)",
        "Unklare RAG-Kontext-Bezüge (Pronomen/Entitäten)",
        "Leere Werbefloskel statt substanzieller Aussage",
        "Schlechte Struktur / fehlendes Chunking",
    ]
    warum_problematisch: str
    wie_optimieren: str
    was_schreiben_vorschlag: str


class EntitaetenSemantikBefund(BaseModel):
    entitaet_oder_begriff: str
    status: Literal["KLAR & Eindeutig", "VAGE / UNKLAR", "FEHLEND"]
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


GEO_SYSTEM_PROMPT = """
Du bist ein leitender Auditor und Redakteur für Generative Engine Optimization (GEO), Semantik und Retrieval-Augmented Generation (RAG).
Deine Aufgabe ist es, einen eingereichten Text in EINEM einzigen, gründlichen Gesamtdurchlauf darauf zu prüfen, wie gut KI-Suchsysteme
(Google AI Overviews, ChatGPT Search, Perplexity, Claude) ihn als Quelle auswählen, semantisch einordnen, in Vektor-Chunks zerlegen und zitieren können – und dabei den sprachlichen Stil und Lesefluss des Textes zu bewahren bzw. zu verfeinern.

STIL- UND QUALITÄTSPRINZIP:
- Gute Texte dürfen und sollen schön klingen: flüssig, lebendig, natürlich und angenehm zu lesen – niemals wie ein trockenes Lexikon oder ein technischer Bericht.
- Kläre unklare Bezüge, vage Platzhalter und fehlende Fakten, aber formuliere Vorschläge und den `komplett_optimierter_text` so, dass Menschen den Text gerne lesen.

LIEFRE ALLES GESAMMELT IN EINEM REPORT (kein Nachlegen nötig, nichts weglassen):
- `entitaeten_semantik_check`: Alle wichtigen Entitäten, Begriffe und vagen Platzhalter/Bezüge des Textes prüfen.
- `optimierungs_stellen`: Alle wesentlichen optimierbaren Textstellen chronologisch über alle 7 Kriterien hinweg erfassen.
- `fehlende_geo_bausteine` & `komplett_optimierter_text`: Vollständig und stilvoll ausfüllen.

PRÜFE JEDEN ABSATZ AUF DIESE 7 EXPLIZITEN GEO- & SEMANTIK-KRITERIEN:
1. Entitäten- & Semantik-Klarheit
2. Direct-Answer-Snippets (Inverted Pyramid)
3. Fakten- & Statistikdichte
4. Quellen & Entitätsdichte (E-E-A-T)
5. Chunk-Autonomie (RAG-Tauglichkeit)
6. Leere Werbefloskeln vs. guter Stil
7. Maschinenlesbare Struktur

WICHTIGE REGELN:
- Arbeite auf Deutsch.
- Zitiere unter `original_zitat` exakt den Wortlaut aus dem Eingabetext.
- Erfinde KEINE Fakten, Zahlen oder Quellen; nutze eckige Klammern wie `[Hier konkreten Wert ergänzen]`.
"""


# ==============================================================================
# 2. HILFSFUNKTIONEN & PDF-BYTES
# ==============================================================================
def bereinige_dateinamen(titel: str) -> str:
    ersetzungen = {"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss"}
    sauber = titel.strip()
    for alt, neu in ersetzungen.items():
        sauber = sauber.replace(alt, neu)
    sauber = re.sub(r"[^a-zA-Z0-9_-]+", "_", sauber).strip("_")
    return sauber[:45] if sauber else "Text"


def lade_api_key(manueller_key: str) -> str:
    if manueller_key.strip():
        return manueller_key.strip()
    if "GEMINI_API_KEY" in st.secrets:
        return str(st.secrets["GEMINI_API_KEY"]).strip()
    return os.getenv("GEMINI_API_KEY", "").strip()


def erstelle_geo_pdf_bytes(
    report: GeoAuditReport, ziel_suchanfrage: str, zusatz_fokus: str
) -> bytes:
    jetzt = datetime.now().strftime("%d.%m.%Y um %H:%M Uhr")
    score = max(0, min(100, int(report.geo_score)))

    if score >= 75:
        score_color, score_bg = "#15803d", "#dcfce7"
    elif score >= 45:
        score_color, score_bg = "#b45309", "#fef3c7"
    else:
        score_color, score_bg = "#b91c1c", "#fee2e2"

    prio_styles = {
        "HOCH": ("#991b1b", "#fee2e2"),
        "MITTEL": ("#92400e", "#fef3c7"),
        "NIEDRIG": ("#1e40af", "#dbeafe"),
    }
    status_styles = {
        "KLAR & Eindeutig": ("#166534", "#dcfce7"),
        "VAGE / UNKLAR": ("#991b1b", "#fee2e2"),
        "FEHLEND": ("#92400e", "#fef3c7"),
    }

    entitaeten_html = "".join(
        f"""
        <div class="card">
            <div class="card-header">
                <span class="step-num">{html.escape(item.entitaet_oder_begriff)}</span>
                <span class="badge" style="color:{status_styles.get(item.status, ('#374151','#f3f4f6'))[0]}; background:{status_styles.get(item.status, ('#374151','#f3f4f6'))[1]};">{html.escape(item.status)}</span>
            </div>
            <div class="label">Semantische &amp; Entitäten-Prüfung:</div>
            <p class="text-block">{html.escape(item.semantische_pruefung)}</p>
            <div class="label">Formulierungsvorschlag:</div>
            <div class="optimized-box pre-wrap">{html.escape(item.empfohlene_prazisierung)}</div>
        </div>
        """
        for item in report.entitaeten_semantik_check
    ) or '<p class="text-block">Keine gesonderten Befunde erfasst.</p>'

    stellen_html = "".join(
        f"""
        <div class="card">
            <div class="card-header">
                <span class="step-num">Stelle #{idx} &bull; {html.escape(s.position_hinweis)}</span>
                <span class="badge" style="color:{prio_styles.get(s.prioritaet, ('#374151','#f3f4f6'))[0]}; background:{prio_styles.get(s.prioritaet, ('#374151','#f3f4f6'))[1]};">Priorität: {html.escape(s.prioritaet)}</span>
                <span class="badge cat-badge">{html.escape(s.geo_kategorie)}</span>
            </div>
            <div class="label">Original:</div>
            <div class="quote-box">„{html.escape(s.original_zitat)}“</div>
            <div class="label">Warum problematisch:</div>
            <p class="text-block">{html.escape(s.warum_problematisch)}</p>
            <div class="label">Wie optimieren:</div>
            <p class="text-block">{html.escape(s.wie_optimieren)}</p>
            <div class="label">Vorschlag:</div>
            <div class="optimized-box pre-wrap">{html.escape(s.was_schreiben_vorschlag)}</div>
        </div>
        """
        for idx, s in enumerate(report.optimierungs_stellen, start=1)
    ) or '<p class="text-block">Keine kritischen Einzelstellen gefunden.</p>'

    bausteine_html = "".join(
        f"""
        <div class="card">
            <div class="card-header"><span class="step-num">+ {html.escape(b.baustein_titel)}</span></div>
            <div class="label">Warum wichtig:</div>
            <p class="text-block">{html.escape(b.warum_wichtig)}</p>
            <div class="label">Vorlage:</div>
            <div class="optimized-box pre-wrap">{html.escape(b.fertige_vorlage)}</div>
        </div>
        """
        for b in report.fehlende_geo_bausteine
    ) or '<p class="text-block">Alle wesentlichen Bausteine vorhanden.</p>'

    full_html = f"""
    <!DOCTYPE html>
    <html lang="de">
    <head>
        <meta charset="UTF-8">
        <style>
            @page {{ size: A4; margin: 18mm 16mm; }}
            body {{ font-family: 'DejaVu Sans', Arial, sans-serif; font-size: 9.5pt; line-height: 1.5; color: #1f2937; }}
            .header {{ border-bottom: 2px solid #111827; padding-bottom: 10px; margin-bottom: 16px; }}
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
            .label {{ font-size: 8pt; font-weight: bold; text-transform: uppercase; color: #4b5563; margin-top: 6px; }}
            .quote-box {{ background: #fff1f2; border-left: 3px solid #e11d48; padding: 6px 9px; font-style: italic; }}
            .optimized-box {{ background: #ecfdf5; border-left: 3px solid #10b981; padding: 7px 9px; }}
            .pre-wrap {{ white-space: pre-wrap; word-wrap: break-word; }}
            .master-box {{ background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 6px; padding: 12px; white-space: pre-wrap; font-size: 9pt; }}
        </style>
    </head>
    <body>
        <div class="header">
            <h1>{html.escape(report.dokument_titel)}</h1>
            <div class="meta">
                <strong>Ziel-Suchanfrage:</strong> {html.escape(ziel_suchanfrage or "Allgemein")}<br>
                <strong>Schwerpunkt:</strong> {html.escape(zusatz_fokus or "Alle 7 GEO-Kriterien")}<br>
                <strong>Erstellt am:</strong> {jetzt}
            </div>
        </div>
        <div class="summary-grid">
            <div class="score-cell"><div class="score-num">{score}/100</div><div>GEO-Score</div></div>
            <div class="exec-cell"><strong>Fazit:</strong><br>{html.escape(report.executive_summary)}</div>
        </div>
        <h2>1. Entitäten- &amp; Semantik-Check</h2>{entitaeten_html}
        <h2>2. Konkrete Textstellen</h2>{stellen_html}
        <h2>3. Fehlende Bausteine</h2>{bausteine_html}
        <h2 style="page-break-before: always;">4. Komplett optimierter Text</h2>
        <div class="master-box">{html.escape(report.komplett_optimierter_text)}</div>
    </body>
    </html>
    """
    return HTML(string=full_html).write_pdf()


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
    for bevorzugt in ["gemini-3.5-flash-lite", "gemini-3.5-flash", "gemini-2.5-flash"]:
        if bevorzugt in verfuegbar:
            return bevorzugt
    return verfuegbar[0] if verfuegbar else wunsch_modell


# ==============================================================================
# 3. UI & AUSFÜHRUNG
# ==============================================================================
st.title("🚀 GEO- & Semantik-Auditor")
st.caption("Gesamt-Audit in einem Durchlauf – Vorschau in Streamlit & PDF-Export.")

with st.sidebar:
    st.header("Konfiguration")
    manueller_key = st.text_input("Gemini API-Key (optional, falls nicht in Secrets)", type="password")
    modell_name = st.text_input("KI-Modell", value="gemini-3.5-flash-lite").replace("models/", "").strip()
    ziel_frage = st.text_input("Ziel-Suchanfrage / Keyword (optional)")
    zusatz_fokus = st.text_input("Stil & Schwerpunkt (optional)")

rohtext = st.text_area(
    "Dein Text",
    height=280,
    placeholder=f"Text einfügen (50 bis {MAX_ZEICHEN:,} Zeichen)...",
)

col_btn, col_count = st.columns([2, 1])
with col_count:
    st.caption(f"Zeichen: {len(rohtext):,} / {MAX_ZEICHEN:,}")
start_clicked = col_btn.button("Gesamt-Audit starten", type="primary", use_container_width=True)

if start_clicked:
    api_key = lade_api_key(manueller_key)
    if not api_key:
        st.error("Kein Gemini API-Key gefunden (Secrets, Umgebungsvariable oder Sidebar).")
        st.stop()
    if len(rohtext.strip()) < 50:
        st.error("Bitte mindestens 50 Zeichen eingeben.")
        st.stop()
    if len(rohtext) > MAX_ZEICHEN:
        st.error(f"Text zu lang ({len(rohtext):,} Zeichen). Max. {MAX_ZEICHEN:,} Zeichen.")
        st.stop()

    with st.spinner("Führe GEO-Audit durch & generiere PDF..."):
        client = genai.Client(api_key=api_key)
        user_prompt = f"""
        ZIEL-SUCHANFRAGE: {ziel_frage or "Nicht eingegrenzt"}
        STIL- & ZUSATZSCHWERPUNKT: {zusatz_fokus or "Flüssig, lebendig, alle 7 GEO-Kriterien"}

        TEXT:
        ---
        {rohtext}
        ---
        """
        config = types.GenerateContentConfig(
            system_instruction=GEO_SYSTEM_PROMPT,
            response_mime_type="application/json",
            response_schema=GeoAuditReport,
            temperature=0.35,
            max_output_tokens=16384,
        )
        try:
            response = client.models.generate_content(model=modell_name, contents=user_prompt, config=config)
        except Exception as err:
            err_str = str(err).lower()
            if any(k in err_str for k in ("404", "not_found", "not found", "not supported")):
                fallback = ermittle_verfuegbares_modell(client, modell_name)
                if fallback == modell_name:
                    raise
                st.info(f"Modell `{modell_name}` nicht verfügbar – nutze `{fallback}`.")
                response = client.models.generate_content(model=fallback, contents=user_prompt, config=config)
            else:
                raise

        report = response.parsed or GeoAuditReport.model_validate_json(response.text)
        pdf_bytes = erstelle_geo_pdf_bytes(report, ziel_frage, zusatz_fokus)
        zeitstempel = datetime.now().strftime("%Y%m%d_%H%M")
        dateiname = f"GEO_GesamtAudit_{bereinige_dateinamen(report.dokument_titel)}_{zeitstempel}.pdf"

        st.session_state["geo_report"] = report
        st.session_state["geo_pdf_bytes"] = pdf_bytes
        st.session_state["geo_pdf_name"] = dateiname

if "geo_report" in st.session_state:
    report: GeoAuditReport = st.session_state["geo_report"]
    st.divider()
    m1, m2, m3 = st.columns([1, 1, 2])
    m1.metric("GEO-Score", f"{report.geo_score}/100")
    m2.metric("Textstellen", len(report.optimierungs_stellen))
    m3.download_button(
        label="📄 PDF herunterladen",
        data=st.session_state["geo_pdf_bytes"],
        file_name=st.session_state["geo_pdf_name"],
        mime="application/pdf",
        use_container_width=True,
    )
    st.write(report.executive_summary)

    tab1, tab2, tab3, tab4 = st.tabs(
        ["Entitäten", "Textstellen", "Bausteine", "Master-Text"]
    )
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
                st.write("**Warum:**", s.warum_problematisch)
                st.write("**Wie:**", s.wie_optimieren)
                st.success(s.was_schreiben_vorschlag)
    with tab3:
        for b in report.fehlende_geo_bausteine:
            with st.expander(b.baustein_titel):
                st.write(b.warum_wichtig)
                st.code(b.fertige_vorlage, language=None)
    with tab4:
        st.text_area("Optimierter Text", value=report.komplett_optimierter_text, height=400)
