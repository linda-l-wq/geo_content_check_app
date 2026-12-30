import gzip
import html
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import List, Literal
from urllib.parse imimport gzip
import html
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import List, Literal
from urllib.parse import urlparse

import streamlit as st
import streamlit.components.v1 as components
from google import genai
from google.genai import errors, types
from pydantic import BaseModel, Field
from streamlit.errors import StreamlitSecretNotFoundError

try:
    from weasyprint import HTML as WeasyHTML

    WEASYPRINT_AVAILABLE = True
except Exception:
    WeasyHTML = None
    WEASYPRINT_AVAILABLE = False

MAX_ZEICHEN = 30000
CHUNK_SIZE = 3200
MAX_CHUNKS = 12

GITHUB_GUIDES = {
    "de": "https://raw.githubusercontent.com/<OWNER>/<REPO>/<BRANCH>/knowledge/geo_writing_guide_de.md",
    "en": "https://raw.githubusercontent.com/<OWNER>/<REPO>/<BRANCH>/knowledge/geo_writing_guide_en.md",
}
LOCAL_GUIDES = {
    "de": Path(__file__).parent / "knowledge" / "geo_writing_guide_de.md",
    "en": Path(__file__).parent / "knowledge" / "geo_writing_guide_en.md",
}

HTML_TAG_RE = re.compile(
    r"<\s*/?\s*(p|h[1-6]|ul|ol|li|div|span|strong|em|b|i|br|blockquote|pre|code|table|tr|td|th|section|article)\b",
    re.I,
)

BLOCK_SPLIT_RE = re.compile(
    r"(</(?:p|h[1-6]|ul|ol|table|blockquote|pre)>)\s*",
    flags=re.I,
)

ALLOWED_FALLBACK_MODELS = [
    "gemini-2.5-flash-lite",
    "gemini-2.5-flash",
    "gemini-3-flash-preview",
    "gemini-3.1-flash-lite-preview",
    "gemini-2.0-flash",
    "gemini-2.0-flash-lite",
]

EXCLUDED_MODEL_KEYWORDS = (
    "banana",
    "tts",
    "image",
    "imagen",
    "veo",
    "lyria",
    "audio",
    "native-audio",
    "live",
    "embedding",
    "robotics",
    "computer-use",
    "aqa",
    "gemma",
    "learnlm",
    "thinking",
)

st.set_page_config(
    page_title="GEO- & Semantik-Auditor",
    page_icon="🚀",
    layout="wide",
)


# ==============================================================================
# 1. API-KEY-LOADER & GITHUB-PLAYBOOK
# ==============================================================================
def get_gemini_api_key() -> str:
    try:
        secret_key = st.secrets.get("GEMINI_API_KEY", "")
        if secret_key and str(secret_key).strip():
            return str(secret_key).strip()
    except (StreamlitSecretNotFoundError, Exception):
        pass
    return os.getenv("GEMINI_API_KEY", "").strip()


def get_github_token() -> str:
    try:
        token = st.secrets.get("GITHUB_TOKEN", "")
        if token and str(token).strip():
            return str(token).strip()
    except (StreamlitSecretNotFoundError, Exception):
        pass
    return os.getenv("GITHUB_TOKEN", "").strip()


@st.cache_data(ttl=3600, show_spinner=False)
def load_github_playbook(lang_code: str, token: str = "") -> tuple[str, str]:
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
# 2. ROBUSTE HTML-/WEBSEITEN-EXTRAKTION & AUTO-HTML KONVERTIERUNG
# ==============================================================================
def ist_html_inhalt(payload: str) -> bool:
    stripped = payload.strip()
    if not stripped:
        return False
    if stripped.lower().startswith(("<!doctype html", "<html")):
        return True
    return bool(HTML_TAG_RE.search(stripped))


def normalisiere_unicode_whitespace(text: str) -> str:
    """Ersetzt unsichtbare Sonder-Leerzeichen (&nbsp;, Zero-Width) durch echte Leerzeichen."""
    text = text.replace("\u00a0", " ").replace("\u202f", " ").replace("\u2007", " ")
    text = text.replace("\u200b", "").replace("\ufeff", "")
    return text


def _inline_format_zu_html(text: str) -> str:
    esc = html.escape(normalisiere_unicode_whitespace(text))
    esc = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", esc)
    esc = re.sub(r"__(.+?)__", r"<strong>\1</strong>", esc)
    esc = re.sub(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)", r"<em>\1</em>", esc)
    esc = re.sub(r"`([^`]+)`", r"<code>\1</code>", esc)
    return esc


class _WebArticleExtractor(HTMLParser):
    """
    DOM-Tiefen-basierter HTML-Extraktor für echte Webseiten (WordPress, Magazine, CMS).
    Vermeidet zu aggressive Klassen-Filter, die Artikel-Wrapper oder TOCs verschlucken.
    """

    SKIP_TAGS = {
        "script", "style", "noscript", "svg", "nav", "footer", "aside",
        "form", "button", "iframe", "canvas", "select", "option", "head",
    }
    NOISE_CLASS_KEYWORDS = (
        "cookie-banner", "cookie-consent", "gdpr", "cmplz", "borlabs",
        "popup", "modal", "newsletter-signup", "sidebar",
        "comment-respond", "comments-area", "share-buttons", "social-share",
        "breadcrumb", "pagination", "site-footer", "site-header",
        "toc", "table-of-contents", "accordion", "collapse", "toggle",
    )
    BLOCK_TAGS = {
        "h1", "h2", "h3", "h4", "h5", "h6",
        "p", "ul", "ol", "li", "blockquote", "pre",
        "table", "thead", "tbody", "tr", "th", "td",
    }
    INLINE_TAGS = {"strong", "em", "code"}
    VOID_TAGS = {
        "area", "base", "br", "col", "embed", "hr", "img", "input",
        "link", "meta", "param", "source", "track", "wbr",
    }

    def __init__(self, only_main: bool = False):
        super().__init__(convert_charrefs=True)
        self.only_main = only_main
        self.skip_depth = 0
        self.main_depth = 0
        self.out: List[str] = []

    def _is_noise_attrs(self, tag: str, attrs: list[tuple[str, str | None]]) -> bool:
        if tag in {"html", "body", "main", "article", "section", "div"}:
            return False
        attr_map = {k.lower(): (v or "").lower() for k, v in attrs}
        role = attr_map.get("role", "")
        if role in {"navigation", "banner", "contentinfo", "complementary", "dialog"}:
            return True
        ident = f"{attr_map.get('id', '')} {attr_map.get('class', '')}"
        if tag == "header" and any(k in ident for k in ("site-header", "masthead", "top-bar")):
            return True
        return any(kw in ident for kw in self.NOISE_CLASS_KEYWORDS)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in self.VOID_TAGS:
            if t == "br" and self.skip_depth == 0 and (not self.only_main or self.main_depth > 0):
                self.out.append("<br>\n")
            return

        if self.skip_depth > 0:
            self.skip_depth += 1
            return

        if t in self.SKIP_TAGS or self._is_noise_attrs(t, attrs):
            self.skip_depth = 1
            return

        if t in {"main", "article"}:
            self.main_depth += 1

        if self.only_main and self.main_depth == 0:
            return

        mapped = "strong" if t == "b" else ("em" if t == "i" else t)
        if mapped in self.BLOCK_TAGS:
            self.out.append(f"\n<{mapped}>")
        elif mapped in self.INLINE_TAGS:
            self.out.append(f"<{mapped}>")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in self.VOID_TAGS:
            return

        if self.skip_depth > 0:
            self.skip_depth -= 1
            return

        was_in_main = self.main_depth > 0
        if t in {"main", "article"} and self.main_depth > 0:
            self.main_depth -= 1

        if self.only_main and not was_in_main:
            return

        mapped = "strong" if t == "b" else ("em" if t == "i" else t)
        if mapped in self.BLOCK_TAGS:
            self.out.append(f"</{mapped}>\n")
        elif mapped in self.INLINE_TAGS:
            self.out.append(f"</{mapped}>")
        elif t in {"div", "section"}:
            self.out.append("\n")

    def handle_data(self, data: str) -> None:
        if self.skip_depth > 0:
            return
        if self.only_main and self.main_depth == 0:
            return
        cleaned = normalisiere_unicode_whitespace(data)
        cleaned = re.sub(r"[ \t\r\n]+", " ", cleaned)
        if cleaned and cleaned.strip():
            self.out.append(html.escape(cleaned))
        elif cleaned == " ":
            self.out.append(" ")

    def get_clean_html(self) -> str:
        raw = "".join(self.out)
        raw = re.sub(r"<(strong|em|code)>([ \t]+)", r"\2<\1>", raw)
        raw = re.sub(r"([ \t]+)</(strong|em|code)>", r"</\1>\2", raw)
        raw = re.sub(r"</?\s*/?\s*(?:strong|em|code|p|h[1-6])\s*>", "", raw)
        raw = re.sub(r"<(p|h[1-6]|li|strong|em|code|blockquote)>\s*</\1>", "", raw)
        raw = re.sub(r"<(ul|ol|table|thead|tbody|tr)>\s*</\1>", "", raw)
        raw = re.sub(r"[ \t]{2,}", " ", raw)
        raw = re.sub(r" *\n *", "\n", raw)
        raw = re.sub(r"\n{3,}", "\n\n", raw).strip()
        return raw


def extrahiere_sauberes_html_aus_webseite(raw_html: str) -> str:
    """
    Extrahiert den Hauptartikel als sauberes HTML. Falls <main>/<article> zu kurz
    oder nur ein Inhaltsverzeichnis ist, fällt sie automatisch auf den gesamten Body zurück.
    """
    p_main = _WebArticleExtractor(only_main=True)
    try:
        p_main.feed(raw_html)
        p_main.close()
    except Exception:
        pass
    main_html = p_main.get_clean_html()
    main_text = re.sub(r"<[^>]+>", " ", main_html).strip()

    p_all = _WebArticleExtractor(only_main=False)
    try:
        p_all.feed(raw_html)
        p_all.close()
    except Exception:
        pass
    full_html = p_all.get_clean_html()
    full_text = re.sub(r"<[^>]+>", " ", full_html).strip()

    if len(full_text) > max(len(main_text) * 1.5, 400):
        chosen = full_html
    elif len(main_text) >= 150:
        chosen = main_html
    else:
        chosen = full_html or main_html

    if chosen and not ist_html_inhalt(chosen):
        return konvertiere_text_zu_html(html.unescape(chosen))
    return chosen


def bereinige_html(raw_html: str) -> str:
    """Bereinigt kopiertes HTML (Word/Docs/Web) oder ganze HTML-Dokumente verlustfrei."""
    if re.search(r"<(html|body|main|article|head)\b", raw_html, flags=re.I):
        extracted = extrahiere_sauberes_html_aus_webseite(raw_html)
        if extracted.strip():
            return extracted

    parser = _WebArticleExtractor(only_main=False)
    try:
        parser.feed(raw_html)
        parser.close()
        res = parser.get_clean_html()
        if res:
            if not ist_html_inhalt(res):
                return f"<p>{res}</p>"
            return res
    except Exception:
        pass
    return raw_html.strip()


def konvertiere_text_zu_html(raw_text: str) -> str:
    """Wandelt Plaintext oder Markdown verlustfrei in sauberes semantisches HTML um."""
    stripped = normalisiere_unicode_whitespace(raw_text).strip()
    if not stripped:
        return ""
    if ist_html_inhalt(stripped):
        return bereinige_html(stripped)

    lines = stripped.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    html_parts: List[str] = []
    para_lines: List[str] = []
    list_type: str | None = None
    list_items: List[str] = []

    def flush_para():
        nonlocal para_lines
        if para_lines:
            joined = "<br>\n".join(_inline_format_zu_html(l) for l in para_lines)
            html_parts.append(f"<p>{joined}</p>")
            para_lines = []

    def flush_list():
        nonlocal list_type, list_items
        if list_type and list_items:
            items_html = "\n".join(f"  <li>{item}</li>" for item in list_items)
            html_parts.append(f"<{list_type}>\n{items_html}\n</{list_type}>")
        list_type = None
        list_items = []

    for line in lines:
        s = line.strip()
        if not s:
            flush_para()
            flush_list()
            continue

        h_match = re.match(r"^(#{1,6})\s+(.+)$", s)
        if h_match:
            flush_para()
            flush_list()
            level = len(h_match.group(1))
            html_parts.append(f"<h{level}>{_inline_format_zu_html(h_match.group(2).strip())}</h{level}>")
            continue

        ul_match = re.match(r"^[-*•]\s+(.+)$", s)
        if ul_match:
            flush_para()
            if list_type not in (None, "ul"):
                flush_list()
            list_type = "ul"
            list_items.append(_inline_format_zu_html(ul_match.group(1).strip()))
            continue

        ol_match = re.match(r"^\d+[.)]\s+(.+)$", s)
        if ol_match:
            flush_para()
            if list_type not in (None, "ol"):
                flush_list()
            list_type = "ol"
            list_items.append(_inline_format_zu_html(ol_match.group(1).strip()))
            continue

        flush_list()
        para_lines.append(s)

    flush_para()
    flush_list()
    return "\n\n".join(html_parts)


def html_zu_strukturiertem_text(raw_html: str) -> str:
    """Wandelt HTML in lesbares Markdown für Vorschau & Zeichenzählung um."""
    cleaned = raw_html.strip()
    if not cleaned:
        return ""

    def _strip_inline_preserve_spaces(fragment: str) -> str:
        s = re.sub(r"<br\s*/?>", "\n", fragment, flags=re.I)
        s = re.sub(r"<(strong|b)>", "**", s, flags=re.I)
        s = re.sub(r"</(strong|b)>", "**", s, flags=re.I)
        s = re.sub(r"<(em|i)>", "*", s, flags=re.I)
        s = re.sub(r"</(em|i)>", "*", s, flags=re.I)
        s = re.sub(r"<[^>]+>", "", s)
        s = html.unescape(s)
        s = re.sub(r"[ \t]+", " ", s)
        return s.strip()

    cleaned = re.sub(
        r"<h([1-6])[^>]*>(.*?)</h\1>",
        lambda m: f"\n\n{'#' * int(m.group(1))} {_strip_inline_preserve_spaces(m.group(2))}\n\n",
        cleaned,
        flags=re.S | re.I,
    )
    cleaned = re.sub(
        r"<li[^>]*>(.*?)</li>",
        lambda m: f"\n- {_strip_inline_preserve_spaces(m.group(1))}",
        cleaned,
        flags=re.S | re.I,
    )
    cleaned = re.sub(
        r"<(th|td)[^>]*>(.*?)</\1>",
        lambda m: f" {_strip_inline_preserve_spaces(m.group(2))} |",
        cleaned,
        flags=re.S | re.I,
    )
    cleaned = re.sub(r"</tr>", "\n", cleaned, flags=re.I)
    cleaned = re.sub(
        r"</(p|div|blockquote|section|pre|ul|ol|table)>",
        "\n\n",
        cleaned,
        flags=re.I,
    )
    cleaned = re.sub(r"<br\s*/?>", "\n", cleaned, flags=re.I)

    cleaned = re.sub(r"<(strong|b)>", "**", cleaned, flags=re.I)
    cleaned = re.sub(r"</(strong|b)>", "**", cleaned, flags=re.I)
    cleaned = re.sub(r"<(em|i)>", "*", cleaned, flags=re.I)
    cleaned = re.sub(r"</(em|i)>", "*", cleaned, flags=re.I)
    cleaned = re.sub(r"<[^>]+>", "", cleaned)

    text = normalisiere_unicode_whitespace(html.unescape(cleaned))
    text = re.sub(r"[ \t\r]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text


def split_html_into_chunks(
    clean_html: str, max_chars: int = CHUNK_SIZE, max_chunks: int = MAX_CHUNKS
) -> List[str]:
    """
    Teilt das bereinigte HTML ohne Lookbehind-Fehler an schließenden Block-Tags
    (</p>, </h1-6>, </ul>, </ol>, </table>, </blockquote>, </pre>).
    """
    marked = BLOCK_SPLIT_RE.sub(r"\1\n<!--CHUNK_BREAK-->\n", clean_html)
    blocks = [b.strip() for b in marked.split("<!--CHUNK_BREAK-->") if b and b.strip()]

    if not blocks:
        return [clean_html.strip()]

    chunks: List[str] = []
    current = ""

    for b in blocks:
        candidate = f"{current}\n\n{b}".strip() if current else b
        if len(candidate) <= max_chars:
            current = candidate
        else:
            if current:
                chunks.append(current)
                current = ""
            if len(b) > max_chars:
                for i in range(0, len(b), max_chars):
                    chunks.append(b[i : i + max_chars])
            else:
                current = b

    if current:
        chunks.append(current)

    if len(chunks) > max_chunks:
        merged = chunks[: max_chunks - 1]
        merged.append("\n\n".join(chunks[max_chunks - 1 :]))
        return merged

    return chunks


def on_html_textarea_change() -> None:
    current = st.session_state.get("auto_html_payload", "")
    if current and current.strip() and not ist_html_inhalt(current):
        st.session_state["auto_html_payload"] = konvertiere_text_zu_html(current)


def rich_paste_auto_html_editor(labels: dict, height: int = 190) -> str:
    """
    Verlustfreier Rich-Paste-Editor: Erhält Leerzeichen innerhalb/außerhalb von Inline-Tags
    und echte Zeilenumbrüche wie im Original.
    """
    target_aria_label = labels["paste_payload_label"]
    component_html = f"""
    <div style="font-family: system-ui, -apple-system, sans-serif;">
      <div style="display:flex; gap:6px; margin-bottom:8px; flex-wrap:wrap; align-items:center;">
        <button type="button" onclick="fmt('bold')" style="padding:4px 9px; border-radius:5px; border:1px solid #cbd5e1; background:#f8fafc; cursor:pointer;"><b>B</b></button>
        <button type="button" onclick="fmt('italic')" style="padding:4px 9px; border-radius:5px; border:1px solid #cbd5e1; background:#f8fafc; cursor:pointer;"><i>I</i></button>
        <button type="button" onclick="fmt('formatBlock','H2')" style="padding:4px 9px; border-radius:5px; border:1px solid #cbd5e1; background:#f8fafc; cursor:pointer;">H2</button>
        <button type="button" onclick="fmt('formatBlock','H3')" style="padding:4px 9px; border-radius:5px; border:1px solid #cbd5e1; background:#f8fafc; cursor:pointer;">H3</button>
        <button type="button" onclick="fmt('insertUnorderedList')" style="padding:4px 9px; border-radius:5px; border:1px solid #cbd5e1; background:#f8fafc; cursor:pointer;">• List</button>
        <button type="button" onclick="clearAll()" style="padding:4px 9px; border-radius:5px; border:1px solid #cbd5e1; background:#fff; cursor:pointer;">{html.escape(labels["clear_btn"])}</button>
        <span id="badge" style="font-size:11px; padding:2px 8px; border-radius:999px; background:#eef2ff; color:#3730a3; font-weight:600;">Auto-HTML aktiv</span>
        <span id="status" style="font-size:12px; color:#15803d; font-weight:500;"></span>
      </div>
      <div id="editor" contenteditable="true"
           data-placeholder="{html.escape(labels["editor_placeholder"])}"
           style="min-height:{height}px; max-height:240px; overflow:auto; padding:12px;
                  border:1px solid #cbd5e1; border-radius:8px; background:#ffffff; color:#111827;
                  line-height:1.55; outline:none;"></div>
    </div>
    <style>
      #editor:empty:before {{
        content: attr(data-placeholder);
        color: #9ca3af;
      }}
    </style>
    <script>
      const editor = document.getElementById('editor');
      const statusEl = document.getElementById('status');
      const badgeEl = document.getElementById('badge');
      const TARGET_LABEL = {target_aria_label!r};
      let debounceTimer = null;

      function normalizeSpaces(s) {{
        return s.replace(/\\u00a0|\\u202f|\\u2007/g, ' ').replace(/\\u200b|\\ufeff/g, '');
      }}

      function escapeHtml(s) {{
        return normalizeSpaces(s)
          .replace(/&/g, '&amp;')
          .replace(/</g, '&lt;')
          .replace(/>/g, '&gt;');
      }}

      function inlineFmt(s) {{
        let out = escapeHtml(s);
        out = out.replace(/\\*\\*(.+?)\\*\\*/g, '<strong>$1</strong>');
        out = out.replace(/__(.+?)__/g, '<strong>$1</strong>');
        out = out.replace(/`([^`]+)`/g, '<code>$1</code>');
        return out;
      }}

      function plainTextToHtml(text) {{
        const lines = normalizeSpaces(text).replace(/\\r\\n?/g, '\\n').split('\\n');
        const parts = [];
        let para = [];
        let listType = null;
        let listItems = [];

        function flushPara() {{
          if (para.length) {{
            parts.push('<p>' + para.map(inlineFmt).join('<br>\\n') + '</p>');
            para = [];
          }}
        }}
        function flushList() {{
          if (listType && listItems.length) {{
            parts.push('<' + listType + '>\\n' + listItems.map(i => '  <li>' + i + '</li>').join('\\n') + '\\n</' + listType + '>');
          }}
          listType = null;
          listItems = [];
        }}

        for (const raw of lines) {{
          const s = raw.trim();
          if (!s) {{
            flushPara();
            flushList();
            continue;
          }}
          const hm = s.match(/^(#{{1,6}})\\s+(.+)$/);
          if (hm) {{
            flushPara();
            flushList();
            const lvl = hm[1].length;
            parts.push(`<h${{lvl}}>${{inlineFmt(hm[2].trim())}}</h${{lvl}}>`);
            continue;
          }}
          const ulm = s.match(/^[-*•]\\s+(.+)$/);
          if (ulm) {{
            flushPara();
            if (listType && listType !== 'ul') flushList();
            listType = 'ul';
            listItems.push(inlineFmt(ulm[1].trim()));
            continue;
          }}
          const olm = s.match(/^\\d+[.)]\\s+(.+)$/);
          if (olm) {{
            flushPara();
            if (listType && listType !== 'ol') flushList();
            listType = 'ol';
            listItems.push(inlineFmt(olm[1].trim()));
            continue;
          }}
          flushList();
          para.push(s);
        }}
        flushPara();
        flushList();
        return parts.join('\\n\\n');
      }}

      function sanitizeDomToHtml(root) {{
        const clone = root.cloneNode(true);
        clone.querySelectorAll('script,style,noscript,svg,meta,link').forEach(el => el.remove());

        const blockTags = new Set(['H1','H2','H3','H4','H5','H6','P','UL','OL','LI','BLOCKQUOTE','PRE','TABLE','THEAD','TBODY','TR','TH','TD']);
        const inlineTags = new Set(['STRONG','EM','CODE']);

        function cleanNode(node) {{
          if (node.nodeType === Node.TEXT_NODE) {{
            return escapeHtml(node.textContent).replace(/[ \\t\\n\\r]+/g, ' ');
          }}
          if (node.nodeType !== Node.ELEMENT_NODE) return '';

          let tag = node.tagName.toUpperCase();
          if (tag === 'B') tag = 'STRONG';
          if (tag === 'I') tag = 'EM';
          if (tag === 'DIV' || tag === 'SECTION' || tag === 'ARTICLE') tag = 'P';

          if (tag === 'SPAN') {{
            const fw = (node.style && node.style.fontWeight) ? String(node.style.fontWeight) : '';
            const fs = (node.style && node.style.fontStyle) ? String(node.style.fontStyle) : '';
            let inner = Array.from(node.childNodes).map(cleanNode).join('');
            if (!inner) return '';
            const lead = inner.match(/^\\s*/)[0];
            const trail = inner.match(/\\s*$/)[0];
            const core = inner.trim();
            if (!core) return lead || ' ';
            let wrapped = core;
            if (fw === 'bold' || parseInt(fw, 10) >= 600) wrapped = `<strong>${{wrapped}}</strong>`;
            if (fs === 'italic') wrapped = `<em>${{wrapped}}</em>`;
            return `${{lead}}${{wrapped}}${{trail}}`;
          }}

          if (tag === 'BR') return '<br>\\n';

          const childrenHtml = Array.from(node.childNodes).map(cleanNode).join('');

          if (inlineTags.has(tag)) {{
            const lead = childrenHtml.match(/^\\s*/)[0];
            const trail = childrenHtml.match(/\\s*$/)[0];
            const core = childrenHtml.trim();
            if (!core) return lead || '';
            const lower = tag.toLowerCase();
            return `${{lead}}<${{lower}}>${{core}}</${{lower}}>${{trail}}`;
          }}

          if (blockTags.has(tag)) {{
            const lower = tag.toLowerCase();
            const trimmedBlock = childrenHtml.trim();
            if (['p','h1','h2','h3','h4','h5','h6','li'].includes(lower) && !trimmedBlock) {{
              return '';
            }}
            if (['ul','ol','table','thead','tbody','tr'].includes(lower)) {{
              return `<${{lower}}>\\n${{trimmedBlock}}\\n</${{lower}}>\\n\\n`;
            }}
            if (lower === 'li') {{
              return `  <li>${{trimmedBlock}}</li>\\n`;
            }}
            return `<${{lower}}>${{trimmedBlock}}</${{lower}}>\\n\\n`;
          }}

          return childrenHtml;
        }}

        let result = Array.from(clone.childNodes).map(cleanNode).join('');
        result = result.replace(/[ \\t]{{2,}}/g, ' ').replace(/ *\\n */g, '\\n').trim();
        if (result && !/<(p|h[1-6]|ul|ol|table|blockquote|pre)\\b/i.test(result)) {{
          result = `<p>${{result}}</p>`;
        }}
        return result.replace(/\\n{{3,}}/g, '\\n\\n').trim();
      }}

      function pushHtmlToStreamlit(htmlString) {{
        try {{
          const parentDoc = window.parent.document;
          let target = parentDoc.querySelector(`textarea[aria-label="${{TARGET_LABEL}}"]`);
          if (!target) {{
            const all = parentDoc.querySelectorAll('textarea');
            if (all.length > 0) target = all[0];
          }}
          if (target) {{
            const nativeSetter = Object.getOwnPropertyDescriptor(
              window.parent.HTMLTextAreaElement.prototype,
              'value'
            ).set;
            nativeSetter.call(target, htmlString);
            target.dispatchEvent(new Event('input', {{ bubbles: true }}));
            target.dispatchEvent(new Event('change', {{ bubbles: true }}));
            target.focus({{ preventScroll: true }});
            target.blur();
            editor.focus({{ preventScroll: true }});
            statusEl.textContent = '✓ Verlustfrei in HTML umgewandelt';
            return true;
          }}
        }} catch (err) {{
          console.warn('Parent DOM sync nicht möglich:', err);
        }}
        statusEl.textContent = 'Bitte HTML unten direkt ins Feld einfügen.';
        return false;
      }}

      function syncEditorToHtml() {{
        const rawText = editor.innerText.trim();
        if (!rawText) {{
          pushHtmlToStreamlit('');
          return;
        }}
        const cleanHtml = sanitizeDomToHtml(editor);
        const finalHtml = cleanHtml || plainTextToHtml(rawText);
        pushHtmlToStreamlit(finalHtml);
      }}

      function fmt(cmd, val = null) {{
        editor.focus();
        document.execCommand(cmd, false, val);
        syncEditorToHtml();
      }}

      function clearAll() {{
        editor.innerHTML = '';
        badgeEl.textContent = 'Leer';
        statusEl.textContent = '';
        pushHtmlToStreamlit('');
      }}

      editor.addEventListener('paste', (e) => {{
        e.preventDefault();
        const clipboard = e.clipboardData || window.clipboardData;
        const pastedHtml = clipboard ? clipboard.getData('text/html') : '';
        const pastedText = clipboard ? clipboard.getData('text/plain') : '';

        if (pastedHtml && pastedHtml.trim()) {{
          const tmp = document.createElement('div');
          tmp.innerHTML = pastedHtml;
          const clean = sanitizeDomToHtml(tmp);
          document.execCommand('insertHTML', false, clean);
          badgeEl.textContent = 'Rich-Text → HTML';
        }} else if (pastedText) {{
          const trimmed = pastedText.trim();
          const looksLikeHtmlSource = /^\\s*(<!doctype html|<html|<(p|h[1-6]|ul|ol|li|div|section|article|blockquote|pre|table)\\b)/i.test(trimmed);
          const converted = looksLikeHtmlSource ? sanitizeDomToHtml((() => {{ const d = document.createElement('div'); d.innerHTML = trimmed; return d; }})()) : plainTextToHtml(pastedText);
          document.execCommand('insertHTML', false, converted);
          badgeEl.textContent = looksLikeHtmlSource ? 'HTML-Code bereinigt' : 'Text → HTML';
        }}
        syncEditorToHtml();
      }});

      editor.addEventListener('input', () => {{
        clearTimeout(debounceTimer);
        debounceTimer = setTimeout(syncEditorToHtml, 300);
      }});
    </script>
    """
    components.html(component_html, height=height + 75, scrolling=False)
    return st.text_area(
        labels["paste_payload_label"],
        height=200,
        key="auto_html_payload",
        on_change=on_html_textarea_change,
        placeholder=labels["paste_payload_placeholder"],
    )


@st.cache_data(ttl=1800, show_spinner=False)
def lade_text_von_url(url: str) -> tuple[str, str]:
    """
    Lädt eine Webseite mit realistischen Browser-Headern (inkl. gzip/deflate-Support
    & Encoding-Erkennung) und extrahiert den Artikeltext sauber als HTML.
    """
    cleaned_url = url.strip()
    if cleaned_url and not cleaned_url.startswith(("http://", "https://")):
        cleaned_url = "https://" + cleaned_url

    parsed = urlparse(cleaned_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Bitte eine gültige http:// oder https:// URL eingeben.")

    req = urllib.request.Request(
        cleaned_url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,text/plain;q=0.8,*/*;q=0.7",
            "Accept-Language": "de-DE,de;q=0.9,en-US;q=0.8,en;q=0.7",
            "Accept-Encoding": "gzip, deflate",
            "Cache-Control": "no-cache",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            content_type = (resp.headers.get("Content-Type") or "").lower()
            content_encoding = (resp.headers.get("Content-Encoding") or "").lower()
            raw_bytes = resp.read()
    except urllib.error.HTTPError as exc:
        raise ValueError(f"HTTP {exc.code} ({exc.reason})") from exc
    except urllib.error.URLError as exc:
        raise ValueError(f"Netzwerkfehler: {exc.reason}") from exc

    if "gzip" in content_encoding:
        try:
            raw_bytes = gzip.decompress(raw_bytes)
        except Exception:
            pass
    elif "deflate" in content_encoding:
        try:
            raw_bytes = zlib.decompress(raw_bytes)
        except Exception:
            try:
                raw_bytes = zlib.decompress(raw_bytes, -zlib.MAX_WBITS)
            except Exception:
                pass

    charset_match = re.search(r"charset=([\w-]+)", content_type)
    encoding = charset_match.group(1) if charset_match else "utf-8"
    try:
        raw = raw_bytes.decode(encoding, errors="replace")
    except LookupError:
        raw = raw_bytes.decode("utf-8", errors="replace")

    if "html" in content_type or ist_html_inhalt(raw[:4000]):
        extracted_html = extrahiere_sauberes_html_aus_webseite(raw)
        if not extracted_html.strip():
            raise ValueError(
                "Die Seite konnte geladen werden, enthält aber keinen statisch auslesbaren Artikeltext (evtl. reines JavaScript-Rendering)."
            )
        return extracted_html[:MAX_ZEICHEN], "URL (HTML extrahiert)"
    return konvertiere_text_zu_html(raw.strip())[:MAX_ZEICHEN], "URL (Text → HTML)"


# ==============================================================================
# 3. SPRACHKONFIGURATION (DE / EN) – GEGEN FEHLALARME GEHÄRTET
# ==============================================================================
UI_TEXT = {
    "de": {
        "title": "🚀 GEO- & Semantik-Auditor",
        "caption": "Präzises Chunk-Audit über alle 7 GEO-Kriterien – mit verlustfreier Auto-HTML-Umwandlung ohne Whitespace-Fehlalarme.",
        "sidebar_header": "Einstellungen",
        "use_gh_label": "GitHub-Playbook als Datenquelle nutzen",
        "exhaustive_label": "Exhaustive Chunk-Prüfung (alle Absätze einzeln)",
        "model_label": "KI-Modell",
        "query_label": "Ziel-Suchanfrage / Keyword (optional)",
        "focus_label": "Stil & Schwerpunkt (optional)",
        "source_mode_label": "Eingabequelle wählen",
        "input_sources": ["Text / Copy & Paste (Auto-HTML)", "URL laden"],
        "editor_placeholder": "Hier Text oder formatierten Inhalt einfügen (Strg+V / Cmd+V) – Leerzeichen & Umbrüche bleiben erhalten...",
        "clear_btn": "Leeren",
        "paste_payload_label": "Automatisch erzeugtes HTML für das Audit (editierbar)",
        "paste_payload_placeholder": "Oben einfügen oder Text direkt hier hineinkopieren – wird automatisch in sauberes HTML umgewandelt...",
        "url_label": "Seiten-URL",
        "url_placeholder": "https://beispiel.de/artikel",
        "url_btn": "URL laden & Vorschau anzeigen",
        "url_auto_fetch": "Lade Seiteninhalt automatisch von URL...",
        "url_preview": "Extrahiertes HTML der URL (vor dem Audit editierbar)",
        "preview_exp": "Gerenderte Vorschau (wie der Text geprüft wird)",
        "char_count": "Prüf-Zeichen",
        "start_btn": "Vollständiges Audit starten",
        "spinner_chunk": "Prüfe Abschnitt {idx}/{total} auf inhaltliche & strukturelle GEO-Kriterien...",
        "spinner_merge": "Führe Befunde zusammen, dedupliziere & erstelle Master-Text...",
        "err_key": "Kein `GEMINI_API_KEY` gefunden. Bitte in `.streamlit/secrets.toml` oder als Umgebungsvariable `GEMINI_API_KEY` hinterlegen.",
        "err_short": "Bitte mindestens 50 Zeichen Text eingeben (aktuell: {n} Zeichen).",
        "err_long": "Text zu lang",
        "err_url": "URL konnte nicht geladen werden",
        "err_server": "Gemini-Serverfehler (5xx) nach Retries. Bitte kurz warten oder `gemini-2.5-flash-lite` wählen.",
        "err_quota": "Alle verfügbaren Free-Tier-Textmodelle haben aktuell ihr Rate-Limit (429) erreicht. Bitte ca. 60 Sekunden warten oder bei kürzeren Texten „Exhaustive Chunk-Prüfung“ in der Sidebar deaktivieren.",
        "metric_score": "GEO-Score",
        "metric_spots": "Befunde (gesamt)",
        "metric_chunks": "Geprüfte Chunks",
        "download_pdf": "📄 PDF herunterladen",
        "download_html": "🌐 HTML-Report herunterladen (PDF-Fallback)",
        "pdf_fallback_info": "WeasyPrint ist in dieser Umgebung nicht verfügbar – Export läuft als HTML.",
        "variance_disclaimer": (
            "Hinweis: Generative Modelle unterliegen einer natürlichen Varianz – "
            "für reproduzierbare Vergleiche empfiehlt sich ein zweiter Audit-Lauf als Diff-Check."
        ),
        "tabs": ["Entitäten", "Textstellen", "Bausteine", "Master-Text (HTML & Markdown)"],
        "master_label": "Optimierter Master-Text (HTML)",
        "master_md_label": "Optimierter Master-Text (Markdown)",
        "master_raw_exp": "HTML & Markdown zum Kopieren",
        "expand_master_btn": "Master-Text ausbauen (journalistischer Volltext aus Chunks)",
        "expand_master_spinner": "Baue journalistischen Volltext-Master abschnittsweise aus...",
        "pdf_super": "Generative Engine Optimization (GEO) • Voll-Audit",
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
        "default_focus": "Alle 7 GEO- & Semantik-Kriterien (substanzbasiert)",
        "chunk_sys_prompt": """
Du bist ein präziser, fairer GEO- & Semantik-Auditor. Prüfe den übergebenen HTML-Abschnitt auf diese 7 inhaltlichen und semantischen GEO-Kriterien:
1. Entitäten- & Semantik-Klarheit (nur echte benannte Entitäten, Institutionen, Fonds, Gesetze, Systeme – KEINE Pronomen wie „Du“ oder Übergänge wie „Das heißt“)
2. Direct-Answer-Snippets (Inverted Pyramid: direkte Antwort am Abschnittsanfang)
3. Fakten-, Zahlen- & Präzisionsdichte (konkrete Angaben statt vager Aussagen)
4. E-E-A-T & Quellennähe (Belege, Methodik, Nachvollziehbarkeit)
5. Chunk-Autonomie (RAG-Tauglichkeit: Abschnitt ist ohne Vorwissen verständlich)
6. Substanz statt Werbefloskeln (leere Marketing-Adjektive vermeiden)
7. Semantische HTML-Gliederung (sinnvolle H2/H3-Hierarchie, Listen/Tabellen für Aufzählungen)

STRIKTE ANTI-FEHLALARM-REGELN (ZWINGEND EINHALTEN):
- KEIN KORREKTORAT / KEINE WHITESPACE- ODER HTML-SYNTAX-KRITIK: Bemängle keine angeblich fehlenden Leerzeichen, doppelten Leerzeichen, fehlenden Zeilenumbrüche, `<br>`/`<p>`-Umbrüche oder kaputten HTML-Tags aus dem Parser.
- IGNORIERE UI-/SCRAPING-ARTEFAKTE: Isolierte Button- oder UI-Labels aus dem Scraping (z. B. „Toggle“, „Menü“, „Teilen“, „Kopieren“, „Drucken“, „Schließen“, „Mehr lesen“) sind KEIN Befund.
- KEINE BEFUNDE OHNE HANDLUNGSBEDARF: Wenn eine Entität oder Textstelle bereits klar ist und keine Änderung erforderlich ist, gib sie gar nicht erst aus (überspringe sie komplett).
- ERFINDE KEINE FEHLER: Wenn ein Satz oder Absatz bereits klar, präzise und gut strukturiert ist, gib KEINEN Befund dafür aus.
- Melde ausschließlich echte semantische, inhaltliche oder strukturelle GEO-Hebel mit spürbarem Mehrwert für KI-Antwortsysteme.
- Antworte ausschließlich auf DEUTSCH. Erfinde keine Statistiken oder Studien; nutze [Platzhalter].
""",
        "merge_sys_prompt": """
Du bist Chefredakteur für Generative Engine Optimization (GEO). Führe die aus allen Abschnitten gesammelten GEO-Befunde zu einem konsistenten Gesamtbericht zusammen.
- Verwirf triviale Schein-Befunde über Leerzeichen, Zeilenumbrüche, HTML-Tags, UI-Labels („Toggle“, „Menü“, „Teilen“) oder bloße Zeichensetzung konsequent.
- Entferne alle Entitäten und Befunde ohne Handlungsbedarf (z. B. „Klar“, „Keine Änderung erforderlich“).
- Behalte alle echten inhaltlichen, semantischen und strukturellen GEO-Befunde bei (exakte Duplikate zusammenführen).
- Erstelle einen journalistisch aufbereiteten, flüssigen `komplett_optimierter_text` in sauberem Markdown auf DEUTSCH (kein reines Bulletpoint-Gerüst).
- Nutze [Platzhalter] für fehlende Fakten/Quellen.
""",
    },
    "en": {
        "title": "🚀 GEO & Semantic Auditor",
        "caption": "Accurate chunk-by-chunk audit across all 7 GEO criteria – lossless auto-HTML conversion without whitespace false positives.",
        "sidebar_header": "Settings",
        "use_gh_label": "Use GitHub playbook as data source",
        "exhaustive_label": "Exhaustive chunk audit (every section separately)",
        "model_label": "AI Model",
        "query_label": "Target search query / keyword (optional)",
        "focus_label": "Style & focus (optional)",
        "source_mode_label": "Select input source",
        "input_sources": ["Text / Copy & Paste (Auto-HTML)", "Fetch URL"],
        "editor_placeholder": "Paste text or formatted content here (Ctrl+V / Cmd+V) – spaces & line breaks are preserved...",
        "clear_btn": "Clear",
        "paste_payload_label": "Auto-generated HTML for the audit (editable)",
        "paste_payload_placeholder": "Paste above or directly here – plain text is automatically converted to clean HTML...",
        "url_label": "Page URL",
        "url_placeholder": "https://example.com/article",
        "url_btn": "Fetch URL & preview",
        "url_auto_fetch": "Automatically fetching page content from URL...",
        "url_preview": "Extracted HTML from URL (editable before audit)",
        "preview_exp": "Rendered preview (how the text is audited)",
        "char_count": "Audit characters",
        "start_btn": "Run exhaustive audit",
        "spinner_chunk": "Auditing section {idx}/{total} for substantive GEO criteria...",
        "spinner_merge": "Merging findings, deduplicating & building master draft...",
        "err_key": "No `GEMINI_API_KEY` found. Please add it to `.streamlit/secrets.toml` or set the `GEMINI_API_KEY` environment variable.",
        "err_short": "Please enter at least 50 characters of text (currently: {n}).",
        "err_long": "Text too long",
        "err_url": "Failed to fetch URL",
        "err_server": "Gemini server error (5xx) after retries. Please wait a moment or select `gemini-2.5-flash-lite`.",
        "err_quota": "All available Free Tier text models hit a 429 rate/quota limit. Please wait ~60 seconds or uncheck 'Exhaustive chunk audit' in the sidebar for shorter texts.",
        "metric_score": "GEO Score",
        "metric_spots": "Total findings",
        "metric_chunks": "Chunks audited",
        "download_pdf": "📄 Download PDF",
        "download_html": "🌐 Download HTML report (PDF fallback)",
        "pdf_fallback_info": "WeasyPrint is unavailable in this environment – exporting HTML instead.",
        "variance_disclaimer": (
            "Note: Generative models exhibit natural variance – "
            "for reproducible checks, running a second audit pass as a diff check is recommended."
        ),
        "tabs": ["Entities", "Passages", "Blocks", "Master Text (HTML & Markdown)"],
        "master_label": "Optimized Master Text (HTML)",
        "master_md_label": "Optimized Master Text (Markdown)",
        "master_raw_exp": "Copy HTML & Markdown",
        "expand_master_btn": "Expand master text (editorial full draft from chunks)",
        "expand_master_spinner": "Expanding editorial full master draft section by section...",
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
        "default_focus": "All 7 GEO & semantic criteria (substantive)",
        "chunk_sys_prompt": """
You are an accurate, fair GEO & semantic auditor. Audit the provided HTML section across these 7 substantive GEO criteria:
1. Entity & semantic clarity (named entities, institutions, funds, laws, systems only – NO pronouns like "you" or transitions like "that means")
2. Direct-answer snippets (inverted pyramid: direct answer upfront)
3. Fact, metric & precision density (concrete specifics over vague claims)
4. E-E-A-T & source proximity (evidence, methodology, verifiability)
5. Chunk autonomy (RAG readiness: self-contained section comprehension)
6. Substance over marketing fluff (avoid empty promotional adjectives)
7. Semantic HTML hierarchy (logical H2/H3 structure, lists/tables for enumerations)

STRICT ANTI-FALSE-POSITIVE RULES (MANDATORY):
- NO WHITESPACE OR HTML-SYNTAX NITPICKING: Do not report alleged missing spaces, extra spaces, missing line breaks, `<br>`/`<p>` artifacts, or broken parser HTML tags.
- IGNORE UI/SCRAPING ARTIFACTS: Isolated button or UI labels from scraping (e.g. "Toggle", "Menu", "Share", "Copy", "Print", "Close", "Read more") are NOT findings.
- NO ACTION-NEEDED, NO OUTPUT: Omit any entity or passage that is already clear and requires no changes.
- DO NOT INVENT ERRORS: If a passage is already clear, precise, and well-structured, return NO finding for it.
- Only report genuine semantic, factual, or structural GEO improvements that meaningfully aid AI answer engines.
- Output strictly in ENGLISH. Do not fabricate statistics or studies; use [brackets].
""",
        "merge_sys_prompt": """
You are a managing editor for Generative Engine Optimization (GEO). Merge all section-level GEO findings into one consistent audit report.
- Strictly discard any trivial findings complaining about spaces, line breaks, HTML tags, UI labels ("Toggle", "Menu", "Share"), or minor punctuation.
- Drop any entities or findings with no action needed (e.g. "Clear", "No changes needed").
- Retain all genuine semantic, factual, and structural GEO findings (deduplicating exact repeats).
- Produce an editorial, flowing `komplett_optimierter_text` in clean Markdown in ENGLISH (not a bullet-only outline).
- Use [brackets] for missing facts/sources.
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


class ChunkAuditFindings(BaseModel):
    entitaeten_semantik_check: List[EntitaetenSemantikBefund] = Field(default_factory=list)
    optimierungs_stellen: List[GeoStelle] = Field(default_factory=list)
    fehlende_geo_bausteine: List[FehlenderBaustein] = Field(default_factory=list)


class GeoAuditReport(BaseModel):
    dokument_titel: str
    geo_score: int = Field(ge=0, le=100)
    executive_summary: str
    entitaeten_semantik_check: List[EntitaetenSemantikBefund] = Field(default_factory=list)
    optimierungs_stellen: List[GeoStelle] = Field(default_factory=list)
    fehlende_geo_bausteine: List[FehlenderBaustein] = Field(default_factory=list)
    komplett_optimierter_text: str


class SectionRewrite(BaseModel):
    optimierter_markdown: str


# ==============================================================================
# 5. HILFSFUNKTIONEN, FILTERUNG, QUOTA-FALLBACK & EXPORT
# ==============================================================================
FALSE_POSITIVE_PATTERNS = re.compile(
    r"\b(leerzeichen|zeilenumbruch|zeilenumbrüche|umbruch|umbrüche|missing space|missing line break|whitespace)\b",
    re.I,
)
HTML_NOISE_RE = re.compile(
    r"(syntaxfehler im html|html-tag|kaputtes tag|</\s*>|strongfehlt|unvollständiges tag)",
    re.I,
)
UI_ARTIFACT_RE = re.compile(
    r"^\s*(toggle|menu|menü|share|teilen|copy|kopieren|print|drucken|close|schließen|read more|mehr lesen)\s*$",
    re.I,
)
NO_ACTION_STATUS_RE = re.compile(
    r"^\s*(klar|ok|okay|passt|gut|valid|verified|kein handlungsbedarf|keine änderung|no action|clear)\s*$",
    re.I,
)
NO_ACTION_TEXT_RE = re.compile(
    r"\b(keine änderung erforderlich|kein handlungsbedarf|bereits klar|no changes? needed|no action required)\b",
    re.I,
)
ENTITY_STOPWORDS = {
    "du", "ihr", "wir", "ich", "sie", "er", "es", "das heißt", "das heisst", "unser bisheriges system",
}


def ist_entitaet_ohne_bedarf(item: EntitaetenSemantikBefund) -> bool:
    """Filtert Einträge heraus, bei denen semantisch alles klar ist und nichts geändert werden muss."""
    status = (item.status or "").strip()
    if NO_ACTION_STATUS_RE.match(status):
        return True
    kombi = f"{item.semantische_pruefung} {item.empfohlene_prazisierung}".strip()
    return bool(NO_ACTION_TEXT_RE.search(kombi))


def ist_fehlalarm(stelle: GeoStelle) -> bool:
    """Sicherheitsnetz: Filtert Leerzeichen-, Umbruch-, HTML-Tag- und UI-Scheinbefunde heraus."""
    if UI_ARTIFACT_RE.match((stelle.original_zitat or "").strip()):
        return True
    kombi = f"{stelle.original_zitat} {stelle.warum_problematisch} {stelle.wie_optimieren}"
    if FALSE_POSITIVE_PATTERNS.search(kombi) or HTML_NOISE_RE.search(kombi):
        return True
    return bool(NO_ACTION_TEXT_RE.search(f"{stelle.warum_problematisch} {stelle.wie_optimieren}"))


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


def norm_key(text: str) -> str:
    return re.sub(r"\W+", " ", text.lower()).strip()


def merge_chunk_findings(chunk_results: List[ChunkAuditFindings]) -> ChunkAuditFindings:
    entities_map: dict[str, EntitaetenSemantikBefund] = {}
    spots_map: dict[str, GeoStelle] = {}
    blocks_map: dict[str, FehlenderBaustein] = {}

    for res in chunk_results:
        for e in res.entitaeten_semantik_check:
            if ist_entitaet_ohne_bedarf(e):
                continue
            k = norm_key(e.entitaet_oder_begriff)
            if (
                k
                and k not in ENTITY_STOPWORDS
                and not UI_ARTIFACT_RE.match(e.entitaet_oder_begriff.strip())
                and k not in entities_map
            ):
                entities_map[k] = e
        for s in res.optimierungs_stellen:
            if ist_fehlalarm(s):
                continue
            k = f"{norm_key(s.original_zitat[:120])}|{norm_key(s.geo_kategorie)}"
            if k not in spots_map:
                spots_map[k] = s
        for b in res.fehlende_geo_bausteine:
            k = norm_key(b.baustein_titel)
            if k and k not in blocks_map:
                blocks_map[k] = b

    return ChunkAuditFindings(
        entitaeten_semantik_check=list(entities_map.values()),
        optimierungs_stellen=list(spots_map.values()),
        fehlende_geo_bausteine=list(blocks_map.values()),
    )


def _list_fallback_models(client: genai.Client, current_model: str) -> List[str]:
    """Liefert ausschließlich reine Text-Gemini-Modelle (keine Bild/Audio/Banana-Modelle)."""
    ordered = [c for c in ALLOWED_FALLBACK_MODELS if c != current_model]
    try:
        for m in client.models.list():
            name = getattr(m, "name", "")
            actions = getattr(m, "supported_actions", []) or []
            if "generateContent" in actions and name.startswith("models/gemini-"):
                kurz = name.replace("models/", "")
                kurz_lower = kurz.lower()
                if (
                    kurz != current_model
                    and kurz not in ordered
                    and ("flash" in kurz_lower)
                    and not any(bad in kurz_lower for bad in EXCLUDED_MODEL_KEYWORDS)
                ):
                    ordered.append(kurz)
    except Exception:
        pass
    return ordered


def parse_structured_response(resp, schema):
    if getattr(resp, "parsed", None) is not None:
        return resp.parsed
    raw = (getattr(resp, "text", "") or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.S).strip()
    return schema.model_validate_json(raw)


def call_gemini_structured(
    client: genai.Client,
    model_name: str,
    system_instruction: str,
    user_prompt: str,
    schema,
    max_tokens: int = 8192,
):
    clean_primary = model_name.strip()
    if not clean_primary or any(bad in clean_primary.lower() for bad in EXCLUDED_MODEL_KEYWORDS):
        clean_primary = "gemini-2.5-flash-lite"

    models_to_try = [clean_primary] + _list_fallback_models(client, clean_primary)
    last_error = None

    for active_model in models_to_try:
        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            response_mime_type="application/json",
            response_schema=schema,
            temperature=0.1,
            max_output_tokens=max_tokens,
        )
        for attempt in range(3):
            try:
                return client.models.generate_content(
                    model=active_model, contents=user_prompt, config=config
                )
            except errors.ServerError as err:
                last_error = err
                if attempt < 2:
                    time.sleep(2.0 * (2**attempt))
                    continue
            except errors.ClientError as err:
                last_error = err
                err_str = str(err).lower()
                status_code = getattr(err, "code", None)

                if status_code == 404 or any(
                    k in err_str
                    for k in ("404", "not_found", "not found", "not supported", "invalid argument")
                ):
                    break

                if status_code == 429 or "429" in err_str or "resource_exhausted" in err_str:
                    if (
                        "limit: 0" in err_str
                        or "perday" in err_str
                        or "per_day" in err_str
                        or "requests per day" in err_str
                    ):
                        break
                    if attempt == 0:
                        time.sleep(4.0)
                        continue
                    break

                raise
            except Exception as err:
                last_error = err
                err_str = str(err).lower()
                if "max_output_tokens" in err_str or "token" in err_str:
                    break
                raise

    if last_error is not None:
        raise last_error
    raise RuntimeError("Gemini-Anfrage fehlgeschlagen.")


def baue_volltext_master_aus_chunks(
    client: genai.Client,
    model_name: str,
    chunks: List[str],
    lang_choice: str,
    ziel_suchanfrage: str,
    zusatz_fokus: str,
    sys_prompt: str,
) -> str:
    """Optimiert jeden Chunk im journalistischen Magazinstil und glättet Übergänge."""
    teile: List[str] = []
    vorheriger_auszug = ""

    journal_sys_prompt = (
        f"{sys_prompt}\n\n"
        "REDAKTIONELLER STIL (MASTER-TEXT):\n"
        "- Schreibe journalistisch, flüssig und magazinartig (Lead, klare Zwischentitel, "
        "saubere Übergänge zwischen Absätzen).\n"
        "- Vermeide Listen-Wüsten: Nutze Bulletpoints oder Nummerierungen nur sparsam, "
        "wenn sie einen komplexen Sachverhalt wirklich lesbarer machen.\n"
        "- Bewahre die Substanz, Argumente und Fakten des Abschnitts ohne künstliche "
        "Verkürzung, erfinde aber keine neuen Studien, Zahlen oder Quellen."
    )

    for idx, chunk_html in enumerate(chunks, start=1):
        if idx > 1:
            time.sleep(1.2)
        anschluss_block = (
            f"\nPREVIOUS_SECTION_TAIL (nur für nahtlosen Übergang, nicht wiederholen):\n---\n{vorheriger_auszug}\n---\n"
            if vorheriger_auszug
            else ""
        )
        prompt = f"""
OUTPUT_LANGUAGE: {lang_choice}
SECTION: {idx} of {len(chunks)}
TARGET_QUERY: {ziel_suchanfrage or "Allgemeine KI-Sichtbarkeit"}
FOCUS: {zusatz_fokus or "Alle 7 GEO-Kriterien"}
{anschluss_block}
Aufgabe: Überarbeite NUR diesen Abschnitt GEO-optimiert als journalistischen Fließtext in Markdown.
- Behalte die Kernaussagen und Argumente bei, aber formuliere sie als zusammenhängenden Artikelabschnitt.
- Keine reinen Bulletpoint-Sammlungen; nutze Aufzählungen nur punktuell.
- Erfinde keine neuen Statistiken, Studien oder Quellen; nutze [Platzhalter].
- Ignoriere UI-Artefakte wie "Toggle".

HTML_SECTION:
---
{chunk_html}
---
"""
        resp = call_gemini_structured(
            client=client,
            model_name=model_name,
            system_instruction=journal_sys_prompt,
            user_prompt=prompt,
            schema=SectionRewrite,
            max_tokens=8192,
        )
        parsed = parse_structured_response(resp, SectionRewrite)
        abschnitt = parsed.optimierter_markdown.strip()
        if abschnitt:
            teile.append(abschnitt)
            vorheriger_auszug = abschnitt[-600:]

    return "\n\n".join(teile)


def erstelle_report_html(
    report: GeoAuditReport,
    lang_code: str,
    ziel_suchanfrage: str,
    zusatz_fokus: str,
    format_hinweis: str,
    source_label: str,
    chunk_count: int,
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
            .disclaimer-box {{ background: #fefce8; border-left: 3px solid #ca8a04; padding: 8px 11px; font-size: 8.5pt; color: #713f12; margin-bottom: 16px; border-radius: 4px; }}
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
                <strong>{html.escape(t["pdf_source"])}:</strong> {html.escape(source_label)} ({chunk_count} Chunks)<br>
                <strong>{html.escape(t["pdf_date"])}:</strong> {jetzt}
            </div>
        </div>
        <div class="summary-grid">
            <div class="score-cell"><div class="score-num">{score}/100</div><div>{html.escape(t["metric_score"])}</div></div>
            <div class="exec-cell"><strong>{html.escape(t["pdf_summary"])}:</strong><br>{html.escape(report.executive_summary)}</div>
        </div>
        <div class="disclaimer-box">{html.escape(t["variance_disclaimer"])}</div>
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
    exhaustive_chunks = st.checkbox(t["exhaustive_label"], value=True)
    modell_name = (
        st.text_input(t["model_label"], value="gemini-2.5-flash-lite")
        .replace("models/", "")
        .strip()
    )
    ziel_frage = st.text_input(t["query_label"])
    zusatz_fokus = st.text_input(t["focus_label"])

st.title(t["title"])
st.caption(t["caption"])

input_source = st.radio(
    t["source_mode_label"],
    options=t["input_sources"],
    horizontal=True,
    label_visibility="collapsed",
)

rohtext = ""
html_payload = ""
format_hinweis = "Auto-HTML"
source_url = ""
url_input = ""

if input_source == t["input_sources"][0]:
    raw_input = rich_paste_auto_html_editor(t)
    if raw_input and raw_input.strip():
        html_payload = konvertiere_text_zu_html(raw_input)
        rohtext = html_zu_strukturiertem_text(html_payload)
        format_hinweis = "Copy & Paste (Auto-HTML)"

else:
    url_input = st.text_input(t["url_label"], placeholder=t["url_placeholder"]).strip()

    if st.button(t["url_btn"]):
        if not url_input:
            st.warning("Bitte zuerst eine URL eingeben.")
        else:
            try:
                with st.spinner(t["url_auto_fetch"]):
                    fetched_html, fetched_fmt = lade_text_von_url(url_input)
                st.session_state["url_html"] = fetched_html
                st.session_state["url_preview_area"] = fetched_html
                st.session_state["url_format"] = fetched_fmt
                st.session_state["url_source"] = url_input
            except Exception as exc:
                st.error(f"{t['err_url']}: {exc}")

    loaded_url = st.session_state.get("url_source", "")
    if st.session_state.get("url_html") and (not url_input or url_input == loaded_url):
        source_url = loaded_url
        format_hinweis = st.session_state.get("url_format", "URL (Auto-HTML)")
        st.caption(f"✓ Geladen: {source_url}")
        edited_url_html = st.text_area(
            t["url_preview"],
            height=220,
            key="url_preview_area",
        )
        html_payload = konvertiere_text_zu_html(edited_url_html)
        st.session_state["url_html"] = html_payload
        rohtext = html_zu_strukturiertem_text(html_payload)

if rohtext.strip():
    with st.expander(t["preview_exp"], expanded=False):
        st.markdown(rohtext)

col_btn, col_count = st.columns([2, 1])
with col_count:
    st.caption(f"{t['char_count']}: {len(rohtext):,} / {MAX_ZEICHEN:,}")
start_clicked = col_btn.button(t["start_btn"], type="primary", use_container_width=True)

if start_clicked:
    if input_source == t["input_sources"][1] and url_input and (
        not html_payload.strip() or url_input != st.session_state.get("url_source", "")
    ):
        try:
            with st.spinner(t["url_auto_fetch"]):
                fetched_html, fetched_fmt = lade_text_von_url(url_input)
            st.session_state["url_html"] = fetched_html
            st.session_state["url_preview_area"] = fetched_html
            st.session_state["url_format"] = fetched_fmt
            st.session_state["url_source"] = url_input
            source_url = url_input
            format_hinweis = fetched_fmt
            html_payload = fetched_html
            rohtext = html_zu_strukturiertem_text(html_payload)
        except Exception as exc:
            st.error(f"{t['err_url']}: {exc}")
            st.stop()

    api_key = get_gemini_api_key()
    if not api_key:
        st.error(t["err_key"])
        st.stop()
    if len(rohtext.strip()) < 50:
        st.error(t["err_short"].format(n=len(rohtext.strip())))
        if input_source == t["input_sources"][1] and html_payload.strip():
            with st.expander("Extrahiertes HTML (Diagnose)", expanded=True):
                st.code(html_payload, language="html")
        st.stop()
    if len(rohtext) > MAX_ZEICHEN:
        st.error(f"{t['err_long']} ({len(rohtext):,} / {MAX_ZEICHEN:,}).")
        st.stop()

    playbook_text, source_label = ("", "Standard-Prompt")
    if use_gh_playbook:
        playbook_text, source_label = load_github_playbook(lang_code, get_github_token())

    chunk_sys_prompt = t["chunk_sys_prompt"]
    if playbook_text:
        chunk_sys_prompt = (
            f"{chunk_sys_prompt}\n\n"
            f"REFERENCE PLAYBOOK ({source_label}):\n{playbook_text}"
        )

    html_chunks = (
        split_html_into_chunks(html_payload, CHUNK_SIZE, MAX_CHUNKS)
        if exhaustive_chunks
        else [html_payload]
    )

    client = genai.Client(api_key=api_key)
    chunk_results: List[ChunkAuditFindings] = []
    progress = st.progress(0.0, text="Starte GEO-Prüfung...")

    try:
        for idx, chunk_html in enumerate(html_chunks, start=1):
            progress.progress(
                (idx - 1) / (len(html_chunks) + 1),
                text=t["spinner_chunk"].format(idx=idx, total=len(html_chunks)),
            )
            if idx > 1:
                time.sleep(1.5)

            chunk_prompt = f"""
SECTION: {idx} of {len(html_chunks)}
OUTPUT_LANGUAGE: {lang_choice}
INPUT_FORMAT: {format_hinweis}
SOURCE_URL: {source_url or "n/a"}
TARGET_QUERY: {ziel_frage or t["default_query"]}
FOCUS: {zusatz_fokus or t["default_focus"]}

HTML_SECTION_TO_AUDIT:
---
{chunk_html}
---
"""
            resp = call_gemini_structured(
                client=client,
                model_name=modell_name,
                system_instruction=chunk_sys_prompt,
                user_prompt=chunk_prompt,
                schema=ChunkAuditFindings,
                max_tokens=8192,
            )
            parsed = parse_structured_response(resp, ChunkAuditFindings)
            chunk_results.append(parsed)

        progress.progress(len(html_chunks) / (len(html_chunks) + 1), text=t["spinner_merge"])
        merged = merge_chunk_findings(chunk_results)

        merge_prompt = f"""
OUTPUT_LANGUAGE: {lang_choice}
TARGET_QUERY: {ziel_frage or t["default_query"]}
FOCUS: {zusatz_fokus or t["default_focus"]}
CHUNKS_AUDITED: {len(html_chunks)}

MERGED_FINDINGS_JSON:
{merged.model_dump_json()}

ORIGINAL_HTML_EXCERPT:
---
{html_payload[:8000]}
---
"""
        merge_resp = call_gemini_structured(
            client=client,
            model_name=modell_name,
            system_instruction=t["merge_sys_prompt"],
            user_prompt=merge_prompt,
            schema=GeoAuditReport,
            max_tokens=8192,
        )
        report = parse_structured_response(merge_resp, GeoAuditReport)
    except errors.ServerError:
        progress.empty()
        st.error(t["err_server"])
        st.stop()
    except errors.ClientError as exc:
        progress.empty()
        if getattr(exc, "code", None) == 429 or "429" in str(exc) or "RESOURCE_EXHAUSTED" in str(exc):
            st.error(t["err_quota"])
        else:
            st.error(f"API-Fehler während der Prüfung: {exc}")
        st.stop()
    except Exception as exc:
        progress.empty()
        st.error(f"Fehler während der Prüfung: {exc}")
        st.stop()

    merged_final = merge_chunk_findings([
        ChunkAuditFindings(
            entitaeten_semantik_check=report.entitaeten_semantik_check,
            optimierungs_stellen=report.optimierungs_stellen,
            fehlende_geo_bausteine=report.fehlende_geo_bausteine,
        ),
        merged,
    ])
    report.entitaeten_semantik_check = [
        e for e in merged_final.entitaeten_semantik_check if not ist_entitaet_ohne_bedarf(e)
    ]
    report.optimierungs_stellen = [
        s for s in merged_final.optimierungs_stellen if not ist_fehlalarm(s)
    ]
    report.fehlende_geo_bausteine = merged_final.fehlende_geo_bausteine

    report_html = erstelle_report_html(
        report, lang_code, ziel_frage, zusatz_fokus, format_hinweis, source_label, len(html_chunks)
    )
    pdf_bytes = erstelle_geo_pdf_bytes(report_html)

    zeitstempel = datetime.now().strftime("%Y%m%d_%H%M")
    basis_name = f"GEO_Audit_{lang_code.upper()}_{bereinige_dateinamen(report.dokument_titel)}_{zeitstempel}"

    st.session_state["geo_report"] = report
    st.session_state["geo_report_html"] = report_html
    st.session_state["geo_pdf_bytes"] = pdf_bytes
    st.session_state["geo_export_base"] = basis_name
    st.session_state["geo_lang"] = lang_code
    st.session_state["geo_chunk_count"] = len(html_chunks)
    st.session_state["geo_html_chunks"] = html_chunks
    st.session_state["geo_model_name"] = modell_name
    st.session_state["geo_query"] = ziel_frage
    st.session_state["geo_focus"] = zusatz_fokus
    st.session_state["geo_format_hinweis"] = format_hinweis
    st.session_state["geo_source_label"] = source_label
    progress.empty()

if "geo_report" in st.session_state:
    report: GeoAuditReport = st.session_state["geo_report"]
    ui = UI_TEXT[st.session_state.get("geo_lang", lang_code)]
    base_name = st.session_state.get("geo_export_base", "GEO_Audit")
    pdf_bytes = st.session_state.get("geo_pdf_bytes")
    report_html = st.session_state.get("geo_report_html", "")
    chunk_count = st.session_state.get("geo_chunk_count", 1)

    st.divider()
    m1, m2, m3, m4 = st.columns([1, 1, 1, 2])
    m1.metric(ui["metric_score"], f"{report.geo_score}/100")
    m2.metric(ui["metric_spots"], len(report.optimierungs_stellen))
    m3.metric(ui["metric_chunks"], chunk_count)

    if pdf_bytes:
        m4.download_button(
            label=ui["download_pdf"],
            data=pdf_bytes,
            file_name=f"{base_name}.pdf",
            mime="application/pdf",
            use_container_width=True,
        )
    else:
        st.caption(ui["pdf_fallback_info"])
        m4.download_button(
            label=ui["download_html"],
            data=report_html.encode("utf-8"),
            file_name=f"{base_name}.html",
            mime="text/html",
            use_container_width=True,
        )

    st.write(report.executive_summary)
    st.info(ui["variance_disclaimer"])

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
                st.caption("Vorschlag (KI-Entwurf – bitte vor Übernahme prüfen):")
                st.success(s.was_schreiben_vorschlag)
    with tab3:
        st.caption(
            "Hinweis: Dies sind KI-generierte Entwurfs-Vorschläge – Quellen, Zahlen und "
            "Einordnungen vor der Veröffentlichung prüfen und ggf. doppelte Bausteine zusammenführen."
        )
        for b in report.fehlende_geo_bausteine:
            with st.expander(f"Vorschlag: {b.baustein_titel}"):
                st.write(b.warum_wichtig)
                st.code(b.fertige_vorlage, language=None)
    with tab4:
        st.info(
            "Master-Text (KI-Entwurf): Zusammengeführte, GEO-optimierte Neufassung auf Basis "
            "der Audit-Befunde und Bausteine – kein Originaltext. Fakten, Zahlen, Quellen und "
            "Zeitangaben vor der Veröffentlichung redaktionell prüfen."
        )
        chunks_fuer_ausbau = st.session_state.get("geo_html_chunks", [])
        if chunks_fuer_ausbau and st.button(ui["expand_master_btn"]):
            api_key = get_gemini_api_key()
            if not api_key:
                st.error(ui["err_key"])
            else:
                client = genai.Client(api_key=api_key)
                active_lang = st.session_state.get("geo_lang", lang_code)
                lang_ausgabe = "Deutsch" if active_lang == "de" else "English"
                try:
                    with st.spinner(ui["expand_master_spinner"]):
                        volltext = baue_volltext_master_aus_chunks(
                            client=client,
                            model_name=st.session_state.get("geo_model_name", modell_name),
                            chunks=chunks_fuer_ausbau,
                            lang_choice=lang_ausgabe,
                            ziel_suchanfrage=st.session_state.get("geo_query", ""),
                            zusatz_fokus=st.session_state.get("geo_focus", ""),
                            sys_prompt=ui["merge_sys_prompt"],
                        )
                    if volltext:
                        report.komplett_optimierter_text = volltext
                        updated_html = erstelle_report_html(
                            report,
                            active_lang,
                            st.session_state.get("geo_query", ""),
                            st.session_state.get("geo_focus", ""),
                            st.session_state.get("geo_format_hinweis", "Auto-HTML"),
                            st.session_state.get("geo_source_label", "Standard-Prompt"),
                            len(chunks_fuer_ausbau),
                        )
                        st.session_state["geo_report"] = report
                        st.session_state["geo_report_html"] = updated_html
                        st.session_state["geo_pdf_bytes"] = erstelle_geo_pdf_bytes(updated_html)
                        st.rerun()
                except Exception as exc:
                    st.error(f"Fehler beim Ausbauen des Master-Texts: {exc}")

        optimiertes_html = konvertiere_text_zu_html(report.komplett_optimierter_text)
        st.markdown(report.komplett_optimierter_text)
        with st.expander(ui["master_raw_exp"], expanded=True):
            st.text_area(
                ui["master_label"],
                value=optimiertes_html,
                height=260,
            )
            st.text_area(
                ui["master_md_label"],
                value=report.komplett_optimierter_text,
                height=220,
            )port urlparse

import streamlit as st
import streamlit.components.v1 as components
from google import genai
from google.genai import errors, types
from pydantic import BaseModel, Field
from streamlit.errors import StreamlitSecretNotFoundError

try:
    from weasyprint import HTML as WeasyHTML

    WEASYPRINT_AVAILABLE = True
except Exception:
    WeasyHTML = None
    WEASYPRINT_AVAILABLE = False

MAX_ZEICHEN = 30000
CHUNK_SIZE = 3200
MAX_CHUNKS = 12

GITHUB_GUIDES = {
    "de": "https://raw.githubusercontent.com/<OWNER>/<REPO>/<BRANCH>/knowledge/geo_writing_guide_de.md",
    "en": "https://raw.githubusercontent.com/<OWNER>/<REPO>/<BRANCH>/knowledge/geo_writing_guide_en.md",
}
LOCAL_GUIDES = {
    "de": Path(__file__).parent / "knowledge" / "geo_writing_guide_de.md",
    "en": Path(__file__).parent / "knowledge" / "geo_writing_guide_en.md",
}

HTML_TAG_RE = re.compile(
    r"<\s*/?\s*(p|h[1-6]|ul|ol|li|div|span|strong|em|b|i|br|blockquote|pre|code|table|tr|td|th|section|article)\b",
    re.I,
)

BLOCK_SPLIT_RE = re.compile(
    r"(</(?:p|h[1-6]|ul|ol|table|blockquote|pre)>)\s*",
    flags=re.I,
)

ALLOWED_FALLBACK_MODELS = [
    "gemini-2.5-flash-lite",
    "gemini-2.5-flash",
    "gemini-3-flash-preview",
    "gemini-3.1-flash-lite-preview",
    "gemini-2.0-flash",
    "gemini-2.0-flash-lite",
]

EXCLUDED_MODEL_KEYWORDS = (
    "banana",
    "tts",
    "image",
    "imagen",
    "veo",
    "lyria",
    "audio",
    "native-audio",
    "live",
    "embedding",
    "robotics",
    "computer-use",
    "aqa",
    "gemma",
    "learnlm",
    "thinking",
)

st.set_page_config(
    page_title="GEO- & Semantik-Auditor",
    page_icon="🚀",
    layout="wide",
)


# ==============================================================================
# 1. API-KEY-LOADER & GITHUB-PLAYBOOK
# ==============================================================================
def get_gemini_api_key() -> str:
    try:
        secret_key = st.secrets.get("GEMINI_API_KEY", "")
        if secret_key and str(secret_key).strip():
            return str(secret_key).strip()
    except (StreamlitSecretNotFoundError, Exception):
        pass
    return os.getenv("GEMINI_API_KEY", "").strip()


def get_github_token() -> str:
    try:
        token = st.secrets.get("GITHUB_TOKEN", "")
        if token and str(token).strip():
            return str(token).strip()
    except (StreamlitSecretNotFoundError, Exception):
        pass
    return os.getenv("GITHUB_TOKEN", "").strip()


@st.cache_data(ttl=3600, show_spinner=False)
def load_github_playbook(lang_code: str, token: str = "") -> tuple[str, str]:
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
# 2. ROBUSTE HTML-/WEBSEITEN-EXTRAKTION & AUTO-HTML KONVERTIERUNG
# ==============================================================================
def ist_html_inhalt(payload: str) -> bool:
    stripped = payload.strip()
    if not stripped:
        return False
    if stripped.lower().startswith(("<!doctype html", "<html")):
        return True
    return bool(HTML_TAG_RE.search(stripped))


def normalisiere_unicode_whitespace(text: str) -> str:
    """Ersetzt unsichtbare Sonder-Leerzeichen (&nbsp;, Zero-Width) durch echte Leerzeichen."""
    text = text.replace("\u00a0", " ").replace("\u202f", " ").replace("\u2007", " ")
    text = text.replace("\u200b", "").replace("\ufeff", "")
    return text


def _inline_format_zu_html(text: str) -> str:
    esc = html.escape(normalisiere_unicode_whitespace(text))
    esc = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", esc)
    esc = re.sub(r"__(.+?)__", r"<strong>\1</strong>", esc)
    esc = re.sub(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)", r"<em>\1</em>", esc)
    esc = re.sub(r"`([^`]+)`", r"<code>\1</code>", esc)
    return esc


class _WebArticleExtractor(HTMLParser):
    """
    DOM-Tiefen-basierter HTML-Extraktor für echte Webseiten (WordPress, Magazine, CMS).
    Vermeidet zu aggressive Klassen-Filter, die Artikel-Wrapper oder TOCs verschlucken.
    """

    SKIP_TAGS = {
        "script", "style", "noscript", "svg", "nav", "footer", "aside",
        "form", "button", "iframe", "canvas", "select", "option", "head",
    }
    NOISE_CLASS_KEYWORDS = (
        "cookie-banner", "cookie-consent", "gdpr", "cmplz", "borlabs",
        "popup", "modal", "newsletter-signup", "sidebar",
        "comment-respond", "comments-area", "share-buttons", "social-share",
        "breadcrumb", "pagination", "site-footer", "site-header",
        "toc", "table-of-contents", "accordion", "collapse", "toggle",
    )
    BLOCK_TAGS = {
        "h1", "h2", "h3", "h4", "h5", "h6",
        "p", "ul", "ol", "li", "blockquote", "pre",
        "table", "thead", "tbody", "tr", "th", "td",
    }
    INLINE_TAGS = {"strong", "em", "code"}
    VOID_TAGS = {
        "area", "base", "br", "col", "embed", "hr", "img", "input",
        "link", "meta", "param", "source", "track", "wbr",
    }

    def __init__(self, only_main: bool = False):
        super().__init__(convert_charrefs=True)
        self.only_main = only_main
        self.skip_depth = 0
        self.main_depth = 0
        self.out: List[str] = []

    def _is_noise_attrs(self, tag: str, attrs: list[tuple[str, str | None]]) -> bool:
        if tag in {"html", "body", "main", "article", "section", "div"}:
            return False
        attr_map = {k.lower(): (v or "").lower() for k, v in attrs}
        role = attr_map.get("role", "")
        if role in {"navigation", "banner", "contentinfo", "complementary", "dialog"}:
            return True
        ident = f"{attr_map.get('id', '')} {attr_map.get('class', '')}"
        if tag == "header" and any(k in ident for k in ("site-header", "masthead", "top-bar")):
            return True
        return any(kw in ident for kw in self.NOISE_CLASS_KEYWORDS)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in self.VOID_TAGS:
            if t == "br" and self.skip_depth == 0 and (not self.only_main or self.main_depth > 0):
                self.out.append("<br>\n")
            return

        if self.skip_depth > 0:
            self.skip_depth += 1
            return

        if t in self.SKIP_TAGS or self._is_noise_attrs(t, attrs):
            self.skip_depth = 1
            return

        if t in {"main", "article"}:
            self.main_depth += 1

        if self.only_main and self.main_depth == 0:
            return

        mapped = "strong" if t == "b" else ("em" if t == "i" else t)
        if mapped in self.BLOCK_TAGS:
            self.out.append(f"\n<{mapped}>")
        elif mapped in self.INLINE_TAGS:
            self.out.append(f"<{mapped}>")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in self.VOID_TAGS:
            return

        if self.skip_depth > 0:
            self.skip_depth -= 1
            return

        was_in_main = self.main_depth > 0
        if t in {"main", "article"} and self.main_depth > 0:
            self.main_depth -= 1

        if self.only_main and not was_in_main:
            return

        mapped = "strong" if t == "b" else ("em" if t == "i" else t)
        if mapped in self.BLOCK_TAGS:
            self.out.append(f"</{mapped}>\n")
        elif mapped in self.INLINE_TAGS:
            self.out.append(f"</{mapped}>")
        elif t in {"div", "section"}:
            self.out.append("\n")

    def handle_data(self, data: str) -> None:
        if self.skip_depth > 0:
            return
        if self.only_main and self.main_depth == 0:
            return
        cleaned = normalisiere_unicode_whitespace(data)
        cleaned = re.sub(r"[ \t\r\n]+", " ", cleaned)
        if cleaned and cleaned.strip():
            self.out.append(html.escape(cleaned))
        elif cleaned == " ":
            self.out.append(" ")

    def get_clean_html(self) -> str:
        raw = "".join(self.out)
        raw = re.sub(r"<(strong|em|code)>([ \t]+)", r"\2<\1>", raw)
        raw = re.sub(r"([ \t]+)</(strong|em|code)>", r"</\1>\2", raw)
        raw = re.sub(r"</?\s*/?\s*(?:strong|em|code|p|h[1-6])\s*>", "", raw)
        raw = re.sub(r"<(p|h[1-6]|li|strong|em|code|blockquote)>\s*</\1>", "", raw)
        raw = re.sub(r"<(ul|ol|table|thead|tbody|tr)>\s*</\1>", "", raw)
        raw = re.sub(r"[ \t]{2,}", " ", raw)
        raw = re.sub(r" *\n *", "\n", raw)
        raw = re.sub(r"\n{3,}", "\n\n", raw).strip()
        return raw


def extrahiere_sauberes_html_aus_webseite(raw_html: str) -> str:
    """
    Extrahiert den Hauptartikel als sauberes HTML. Falls <main>/<article> zu kurz
    oder nur ein Inhaltsverzeichnis ist, fällt sie automatisch auf den gesamten Body zurück.
    """
    p_main = _WebArticleExtractor(only_main=True)
    try:
        p_main.feed(raw_html)
        p_main.close()
    except Exception:
        pass
    main_html = p_main.get_clean_html()
    main_text = re.sub(r"<[^>]+>", " ", main_html).strip()

    p_all = _WebArticleExtractor(only_main=False)
    try:
        p_all.feed(raw_html)
        p_all.close()
    except Exception:
        pass
    full_html = p_all.get_clean_html()
    full_text = re.sub(r"<[^>]+>", " ", full_html).strip()

    if len(full_text) > max(len(main_text) * 1.5, 400):
        chosen = full_html
    elif len(main_text) >= 150:
        chosen = main_html
    else:
        chosen = full_html or main_html

    if chosen and not ist_html_inhalt(chosen):
        return konvertiere_text_zu_html(html.unescape(chosen))
    return chosen


def bereinige_html(raw_html: str) -> str:
    """Bereinigt kopiertes HTML (Word/Docs/Web) oder ganze HTML-Dokumente verlustfrei."""
    if re.search(r"<(html|body|main|article|head)\b", raw_html, flags=re.I):
        extracted = extrahiere_sauberes_html_aus_webseite(raw_html)
        if extracted.strip():
            return extracted

    parser = _WebArticleExtractor(only_main=False)
    try:
        parser.feed(raw_html)
        parser.close()
        res = parser.get_clean_html()
        if res:
            if not ist_html_inhalt(res):
                return f"<p>{res}</p>"
            return res
    except Exception:
        pass
    return raw_html.strip()


def konvertiere_text_zu_html(raw_text: str) -> str:
    """Wandelt Plaintext oder Markdown verlustfrei in sauberes semantisches HTML um."""
    stripped = normalisiere_unicode_whitespace(raw_text).strip()
    if not stripped:
        return ""
    if ist_html_inhalt(stripped):
        return bereinige_html(stripped)

    lines = stripped.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    html_parts: List[str] = []
    para_lines: List[str] = []
    list_type: str | None = None
    list_items: List[str] = []

    def flush_para():
        nonlocal para_lines
        if para_lines:
            joined = "<br>\n".join(_inline_format_zu_html(l) for l in para_lines)
            html_parts.append(f"<p>{joined}</p>")
            para_lines = []

    def flush_list():
        nonlocal list_type, list_items
        if list_type and list_items:
            items_html = "\n".join(f"  <li>{item}</li>" for item in list_items)
            html_parts.append(f"<{list_type}>\n{items_html}\n</{list_type}>")
        list_type = None
        list_items = []

    for line in lines:
        s = line.strip()
        if not s:
            flush_para()
            flush_list()
            continue

        h_match = re.match(r"^(#{1,6})\s+(.+)$", s)
        if h_match:
            flush_para()
            flush_list()
            level = len(h_match.group(1))
            html_parts.append(f"<h{level}>{_inline_format_zu_html(h_match.group(2).strip())}</h{level}>")
            continue

        ul_match = re.match(r"^[-*•]\s+(.+)$", s)
        if ul_match:
            flush_para()
            if list_type not in (None, "ul"):
                flush_list()
            list_type = "ul"
            list_items.append(_inline_format_zu_html(ul_match.group(1).strip()))
            continue

        ol_match = re.match(r"^\d+[.)]\s+(.+)$", s)
        if ol_match:
            flush_para()
            if list_type not in (None, "ol"):
                flush_list()
            list_type = "ol"
            list_items.append(_inline_format_zu_html(ol_match.group(1).strip()))
            continue

        flush_list()
        para_lines.append(s)

    flush_para()
    flush_list()
    return "\n\n".join(html_parts)


def html_zu_strukturiertem_text(raw_html: str) -> str:
    """Wandelt HTML in lesbares Markdown für Vorschau & Zeichenzählung um."""
    cleaned = raw_html.strip()
    if not cleaned:
        return ""

    def _strip_inline_preserve_spaces(fragment: str) -> str:
        s = re.sub(r"<br\s*/?>", "\n", fragment, flags=re.I)
        s = re.sub(r"<(strong|b)>", "**", s, flags=re.I)
        s = re.sub(r"</(strong|b)>", "**", s, flags=re.I)
        s = re.sub(r"<(em|i)>", "*", s, flags=re.I)
        s = re.sub(r"</(em|i)>", "*", s, flags=re.I)
        s = re.sub(r"<[^>]+>", "", s)
        s = html.unescape(s)
        s = re.sub(r"[ \t]+", " ", s)
        return s.strip()

    cleaned = re.sub(
        r"<h([1-6])[^>]*>(.*?)</h\1>",
        lambda m: f"\n\n{'#' * int(m.group(1))} {_strip_inline_preserve_spaces(m.group(2))}\n\n",
        cleaned,
        flags=re.S | re.I,
    )
    cleaned = re.sub(
        r"<li[^>]*>(.*?)</li>",
        lambda m: f"\n- {_strip_inline_preserve_spaces(m.group(1))}",
        cleaned,
        flags=re.S | re.I,
    )
    cleaned = re.sub(
        r"<(th|td)[^>]*>(.*?)</\1>",
        lambda m: f" {_strip_inline_preserve_spaces(m.group(2))} |",
        cleaned,
        flags=re.S | re.I,
    )
    cleaned = re.sub(r"</tr>", "\n", cleaned, flags=re.I)
    cleaned = re.sub(
        r"</(p|div|blockquote|section|pre|ul|ol|table)>",
        "\n\n",
        cleaned,
        flags=re.I,
    )
    cleaned = re.sub(r"<br\s*/?>", "\n", cleaned, flags=re.I)

    cleaned = re.sub(r"<(strong|b)>", "**", cleaned, flags=re.I)
    cleaned = re.sub(r"</(strong|b)>", "**", cleaned, flags=re.I)
    cleaned = re.sub(r"<(em|i)>", "*", cleaned, flags=re.I)
    cleaned = re.sub(r"</(em|i)>", "*", cleaned, flags=re.I)
    cleaned = re.sub(r"<[^>]+>", "", cleaned)

    text = normalisiere_unicode_whitespace(html.unescape(cleaned))
    text = re.sub(r"[ \t\r]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text


def split_html_into_chunks(
    clean_html: str, max_chars: int = CHUNK_SIZE, max_chunks: int = MAX_CHUNKS
) -> List[str]:
    """
    Teilt das bereinigte HTML ohne Lookbehind-Fehler an schließenden Block-Tags
    (</p>, </h1-6>, </ul>, </ol>, </table>, </blockquote>, </pre>).
    """
    marked = BLOCK_SPLIT_RE.sub(r"\1\n<!--CHUNK_BREAK-->\n", clean_html)
    blocks = [b.strip() for b in marked.split("<!--CHUNK_BREAK-->") if b and b.strip()]

    if not blocks:
        return [clean_html.strip()]

    chunks: List[str] = []
    current = ""

    for b in blocks:
        candidate = f"{current}\n\n{b}".strip() if current else b
        if len(candidate) <= max_chars:
            current = candidate
        else:
            if current:
                chunks.append(current)
                current = ""
            if len(b) > max_chars:
                for i in range(0, len(b), max_chars):
                    chunks.append(b[i : i + max_chars])
            else:
                current = b

    if current:
        chunks.append(current)

    if len(chunks) > max_chunks:
        merged = chunks[: max_chunks - 1]
        merged.append("\n\n".join(chunks[max_chunks - 1 :]))
        return merged

    return chunks


def on_html_textarea_change() -> None:
    current = st.session_state.get("auto_html_payload", "")
    if current and current.strip() and not ist_html_inhalt(current):
        st.session_state["auto_html_payload"] = konvertiere_text_zu_html(current)


def rich_paste_auto_html_editor(labels: dict, height: int = 190) -> str:
    """
    Verlustfreier Rich-Paste-Editor: Erhält Leerzeichen innerhalb/außerhalb von Inline-Tags
    und echte Zeilenumbrüche wie im Original.
    """
    target_aria_label = labels["paste_payload_label"]
    component_html = f"""
    <div style="font-family: system-ui, -apple-system, sans-serif;">
      <div style="display:flex; gap:6px; margin-bottom:8px; flex-wrap:wrap; align-items:center;">
        <button type="button" onclick="fmt('bold')" style="padding:4px 9px; border-radius:5px; border:1px solid #cbd5e1; background:#f8fafc; cursor:pointer;"><b>B</b></button>
        <button type="button" onclick="fmt('italic')" style="padding:4px 9px; border-radius:5px; border:1px solid #cbd5e1; background:#f8fafc; cursor:pointer;"><i>I</i></button>
        <button type="button" onclick="fmt('formatBlock','H2')" style="padding:4px 9px; border-radius:5px; border:1px solid #cbd5e1; background:#f8fafc; cursor:pointer;">H2</button>
        <button type="button" onclick="fmt('formatBlock','H3')" style="padding:4px 9px; border-radius:5px; border:1px solid #cbd5e1; background:#f8fafc; cursor:pointer;">H3</button>
        <button type="button" onclick="fmt('insertUnorderedList')" style="padding:4px 9px; border-radius:5px; border:1px solid #cbd5e1; background:#f8fafc; cursor:pointer;">• List</button>
        <button type="button" onclick="clearAll()" style="padding:4px 9px; border-radius:5px; border:1px solid #cbd5e1; background:#fff; cursor:pointer;">{html.escape(labels["clear_btn"])}</button>
        <span id="badge" style="font-size:11px; padding:2px 8px; border-radius:999px; background:#eef2ff; color:#3730a3; font-weight:600;">Auto-HTML aktiv</span>
        <span id="status" style="font-size:12px; color:#15803d; font-weight:500;"></span>
      </div>
      <div id="editor" contenteditable="true"
           data-placeholder="{html.escape(labels["editor_placeholder"])}"
           style="min-height:{height}px; max-height:240px; overflow:auto; padding:12px;
                  border:1px solid #cbd5e1; border-radius:8px; background:#ffffff; color:#111827;
                  line-height:1.55; outline:none;"></div>
    </div>
    <style>
      #editor:empty:before {{
        content: attr(data-placeholder);
        color: #9ca3af;
      }}
    </style>
    <script>
      const editor = document.getElementById('editor');
      const statusEl = document.getElementById('status');
      const badgeEl = document.getElementById('badge');
      const TARGET_LABEL = {target_aria_label!r};
      let debounceTimer = null;

      function normalizeSpaces(s) {{
        return s.replace(/\\u00a0|\\u202f|\\u2007/g, ' ').replace(/\\u200b|\\ufeff/g, '');
      }}

      function escapeHtml(s) {{
        return normalizeSpaces(s)
          .replace(/&/g, '&amp;')
          .replace(/</g, '&lt;')
          .replace(/>/g, '&gt;');
      }}

      function inlineFmt(s) {{
        let out = escapeHtml(s);
        out = out.replace(/\\*\\*(.+?)\\*\\*/g, '<strong>$1</strong>');
        out = out.replace(/__(.+?)__/g, '<strong>$1</strong>');
        out = out.replace(/`([^`]+)`/g, '<code>$1</code>');
        return out;
      }}

      function plainTextToHtml(text) {{
        const lines = normalizeSpaces(text).replace(/\\r\\n?/g, '\\n').split('\\n');
        const parts = [];
        let para = [];
        let listType = null;
        let listItems = [];

        function flushPara() {{
          if (para.length) {{
            parts.push('<p>' + para.map(inlineFmt).join('<br>\\n') + '</p>');
            para = [];
          }}
        }}
        function flushList() {{
          if (listType && listItems.length) {{
            parts.push('<' + listType + '>\\n' + listItems.map(i => '  <li>' + i + '</li>').join('\\n') + '\\n</' + listType + '>');
          }}
          listType = null;
          listItems = [];
        }}

        for (const raw of lines) {{
          const s = raw.trim();
          if (!s) {{
            flushPara();
            flushList();
            continue;
          }}
          const hm = s.match(/^(#{{1,6}})\\s+(.+)$/);
          if (hm) {{
            flushPara();
            flushList();
            const lvl = hm[1].length;
            parts.push(`<h${{lvl}}>${{inlineFmt(hm[2].trim())}}</h${{lvl}}>`);
            continue;
          }}
          const ulm = s.match(/^[-*•]\\s+(.+)$/);
          if (ulm) {{
            flushPara();
            if (listType && listType !== 'ul') flushList();
            listType = 'ul';
            listItems.push(inlineFmt(ulm[1].trim()));
            continue;
          }}
          const olm = s.match(/^\\d+[.)]\\s+(.+)$/);
          if (olm) {{
            flushPara();
            if (listType && listType !== 'ol') flushList();
            listType = 'ol';
            listItems.push(inlineFmt(olm[1].trim()));
            continue;
          }}
          flushList();
          para.push(s);
        }}
        flushPara();
        flushList();
        return parts.join('\\n\\n');
      }}

      function sanitizeDomToHtml(root) {{
        const clone = root.cloneNode(true);
        clone.querySelectorAll('script,style,noscript,svg,meta,link').forEach(el => el.remove());

        const blockTags = new Set(['H1','H2','H3','H4','H5','H6','P','UL','OL','LI','BLOCKQUOTE','PRE','TABLE','THEAD','TBODY','TR','TH','TD']);
        const inlineTags = new Set(['STRONG','EM','CODE']);

        function cleanNode(node) {{
          if (node.nodeType === Node.TEXT_NODE) {{
            return escapeHtml(node.textContent).replace(/[ \\t\\n\\r]+/g, ' ');
          }}
          if (node.nodeType !== Node.ELEMENT_NODE) return '';

          let tag = node.tagName.toUpperCase();
          if (tag === 'B') tag = 'STRONG';
          if (tag === 'I') tag = 'EM';
          if (tag === 'DIV' || tag === 'SECTION' || tag === 'ARTICLE') tag = 'P';

          if (tag === 'SPAN') {{
            const fw = (node.style && node.style.fontWeight) ? String(node.style.fontWeight) : '';
            const fs = (node.style && node.style.fontStyle) ? String(node.style.fontStyle) : '';
            let inner = Array.from(node.childNodes).map(cleanNode).join('');
            if (!inner) return '';
            const lead = inner.match(/^\\s*/)[0];
            const trail = inner.match(/\\s*$/)[0];
            const core = inner.trim();
            if (!core) return lead || ' ';
            let wrapped = core;
            if (fw === 'bold' || parseInt(fw, 10) >= 600) wrapped = `<strong>${{wrapped}}</strong>`;
            if (fs === 'italic') wrapped = `<em>${{wrapped}}</em>`;
            return `${{lead}}${{wrapped}}${{trail}}`;
          }}

          if (tag === 'BR') return '<br>\\n';

          const childrenHtml = Array.from(node.childNodes).map(cleanNode).join('');

          if (inlineTags.has(tag)) {{
            const lead = childrenHtml.match(/^\\s*/)[0];
            const trail = childrenHtml.match(/\\s*$/)[0];
            const core = childrenHtml.trim();
            if (!core) return lead || '';
            const lower = tag.toLowerCase();
            return `${{lead}}<${{lower}}>${{core}}</${{lower}}>${{trail}}`;
          }}

          if (blockTags.has(tag)) {{
            const lower = tag.toLowerCase();
            const trimmedBlock = childrenHtml.trim();
            if (['p','h1','h2','h3','h4','h5','h6','li'].includes(lower) && !trimmedBlock) {{
              return '';
            }}
            if (['ul','ol','table','thead','tbody','tr'].includes(lower)) {{
              return `<${{lower}}>\\n${{trimmedBlock}}\\n</${{lower}}>\\n\\n`;
            }}
            if (lower === 'li') {{
              return `  <li>${{trimmedBlock}}</li>\\n`;
            }}
            return `<${{lower}}>${{trimmedBlock}}</${{lower}}>\\n\\n`;
          }}

          return childrenHtml;
        }}

        let result = Array.from(clone.childNodes).map(cleanNode).join('');
        result = result.replace(/[ \\t]{{2,}}/g, ' ').replace(/ *\\n */g, '\\n').trim();
        if (result && !/<(p|h[1-6]|ul|ol|table|blockquote|pre)\\b/i.test(result)) {{
          result = `<p>${{result}}</p>`;
        }}
        return result.replace(/\\n{{3,}}/g, '\\n\\n').trim();
      }}

      function pushHtmlToStreamlit(htmlString) {{
        try {{
          const parentDoc = window.parent.document;
          let target = parentDoc.querySelector(`textarea[aria-label="${{TARGET_LABEL}}"]`);
          if (!target) {{
            const all = parentDoc.querySelectorAll('textarea');
            if (all.length > 0) target = all[0];
          }}
          if (target) {{
            const nativeSetter = Object.getOwnPropertyDescriptor(
              window.parent.HTMLTextAreaElement.prototype,
              'value'
            ).set;
            nativeSetter.call(target, htmlString);
            target.dispatchEvent(new Event('input', {{ bubbles: true }}));
            target.dispatchEvent(new Event('change', {{ bubbles: true }}));
            target.focus({{ preventScroll: true }});
            target.blur();
            editor.focus({{ preventScroll: true }});
            statusEl.textContent = '✓ Verlustfrei in HTML umgewandelt';
            return true;
          }}
        }} catch (err) {{
          console.warn('Parent DOM sync nicht möglich:', err);
        }}
        statusEl.textContent = 'Bitte HTML unten direkt ins Feld einfügen.';
        return false;
      }}

      function syncEditorToHtml() {{
        const rawText = editor.innerText.trim();
        if (!rawText) {{
          pushHtmlToStreamlit('');
          return;
        }}
        const cleanHtml = sanitizeDomToHtml(editor);
        const finalHtml = cleanHtml || plainTextToHtml(rawText);
        pushHtmlToStreamlit(finalHtml);
      }}

      function fmt(cmd, val = null) {{
        editor.focus();
        document.execCommand(cmd, false, val);
        syncEditorToHtml();
      }}

      function clearAll() {{
        editor.innerHTML = '';
        badgeEl.textContent = 'Leer';
        statusEl.textContent = '';
        pushHtmlToStreamlit('');
      }}

      editor.addEventListener('paste', (e) => {{
        e.preventDefault();
        const clipboard = e.clipboardData || window.clipboardData;
        const pastedHtml = clipboard ? clipboard.getData('text/html') : '';
        const pastedText = clipboard ? clipboard.getData('text/plain') : '';

        if (pastedHtml && pastedHtml.trim()) {{
          const tmp = document.createElement('div');
          tmp.innerHTML = pastedHtml;
          const clean = sanitizeDomToHtml(tmp);
          document.execCommand('insertHTML', false, clean);
          badgeEl.textContent = 'Rich-Text → HTML';
        }} else if (pastedText) {{
          const trimmed = pastedText.trim();
          const looksLikeHtmlSource = /^\\s*(<!doctype html|<html|<(p|h[1-6]|ul|ol|li|div|section|article|blockquote|pre|table)\\b)/i.test(trimmed);
          const converted = looksLikeHtmlSource ? sanitizeDomToHtml((() => {{ const d = document.createElement('div'); d.innerHTML = trimmed; return d; }})()) : plainTextToHtml(pastedText);
          document.execCommand('insertHTML', false, converted);
          badgeEl.textContent = looksLikeHtmlSource ? 'HTML-Code bereinigt' : 'Text → HTML';
        }}
        syncEditorToHtml();
      }});

      editor.addEventListener('input', () => {{
        clearTimeout(debounceTimer);
        debounceTimer = setTimeout(syncEditorToHtml, 300);
      }});
    </script>
    """
    components.html(component_html, height=height + 75, scrolling=False)
    return st.text_area(
        labels["paste_payload_label"],
        height=200,
        key="auto_html_payload",
        on_change=on_html_textarea_change,
        placeholder=labels["paste_payload_placeholder"],
    )


@st.cache_data(ttl=1800, show_spinner=False)
def lade_text_von_url(url: str) -> tuple[str, str]:
    """
    Lädt eine Webseite mit realistischen Browser-Headern (inkl. gzip/deflate-Support
    & Encoding-Erkennung) und extrahiert den Artikeltext sauber als HTML.
    """
    cleaned_url = url.strip()
    if cleaned_url and not cleaned_url.startswith(("http://", "https://")):
        cleaned_url = "https://" + cleaned_url

    parsed = urlparse(cleaned_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Bitte eine gültige http:// oder https:// URL eingeben.")

    req = urllib.request.Request(
        cleaned_url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,text/plain;q=0.8,*/*;q=0.7",
            "Accept-Language": "de-DE,de;q=0.9,en-US;q=0.8,en;q=0.7",
            "Accept-Encoding": "gzip, deflate",
            "Cache-Control": "no-cache",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            content_type = (resp.headers.get("Content-Type") or "").lower()
            content_encoding = (resp.headers.get("Content-Encoding") or "").lower()
            raw_bytes = resp.read()
    except urllib.error.HTTPError as exc:
        raise ValueError(f"HTTP {exc.code} ({exc.reason})") from exc
    except urllib.error.URLError as exc:
        raise ValueError(f"Netzwerkfehler: {exc.reason}") from exc

    if "gzip" in content_encoding:
        try:
            raw_bytes = gzip.decompress(raw_bytes)
        except Exception:
            pass
    elif "deflate" in content_encoding:
        try:
            raw_bytes = zlib.decompress(raw_bytes)
        except Exception:
            try:
                raw_bytes = zlib.decompress(raw_bytes, -zlib.MAX_WBITS)
            except Exception:
                pass

    charset_match = re.search(r"charset=([\w-]+)", content_type)
    encoding = charset_match.group(1) if charset_match else "utf-8"
    try:
        raw = raw_bytes.decode(encoding, errors="replace")
    except LookupError:
        raw = raw_bytes.decode("utf-8", errors="replace")

    if "html" in content_type or ist_html_inhalt(raw[:4000]):
        extracted_html = extrahiere_sauberes_html_aus_webseite(raw)
        if not extracted_html.strip():
            raise ValueError(
                "Die Seite konnte geladen werden, enthält aber keinen statisch auslesbaren Artikeltext (evtl. reines JavaScript-Rendering)."
            )
        return extracted_html[:MAX_ZEICHEN], "URL (HTML extrahiert)"
    return konvertiere_text_zu_html(raw.strip())[:MAX_ZEICHEN], "URL (Text → HTML)"


# ==============================================================================
# 3. SPRACHKONFIGURATION (DE / EN) – GEGEN FEHLALARME GEHÄRTET
# ==============================================================================
UI_TEXT = {
    "de": {
        "title": "🚀 GEO- & Semantik-Auditor",
        "caption": "Präzises Chunk-Audit über alle 7 GEO-Kriterien – mit verlustfreier Auto-HTML-Umwandlung ohne Whitespace-Fehlalarme.",
        "sidebar_header": "Einstellungen",
        "use_gh_label": "GitHub-Playbook als Datenquelle nutzen",
        "exhaustive_label": "Exhaustive Chunk-Prüfung (alle Absätze einzeln)",
        "model_label": "KI-Modell",
        "query_label": "Ziel-Suchanfrage / Keyword (optional)",
        "focus_label": "Stil & Schwerpunkt (optional)",
        "source_mode_label": "Eingabequelle wählen",
        "input_sources": ["Text / Copy & Paste (Auto-HTML)", "URL laden"],
        "editor_placeholder": "Hier Text oder formatierten Inhalt einfügen (Strg+V / Cmd+V) – Leerzeichen & Umbrüche bleiben erhalten...",
        "clear_btn": "Leeren",
        "paste_payload_label": "Automatisch erzeugtes HTML für das Audit (editierbar)",
        "paste_payload_placeholder": "Oben einfügen oder Text direkt hier hineinkopieren – wird automatisch in sauberes HTML umgewandelt...",
        "url_label": "Seiten-URL",
        "url_placeholder": "https://beispiel.de/artikel",
        "url_btn": "URL laden & Vorschau anzeigen",
        "url_auto_fetch": "Lade Seiteninhalt automatisch von URL...",
        "url_preview": "Extrahiertes HTML der URL (vor dem Audit editierbar)",
        "preview_exp": "Gerenderte Vorschau (wie der Text geprüft wird)",
        "char_count": "Prüf-Zeichen",
        "start_btn": "Vollständiges Audit starten",
        "spinner_chunk": "Prüfe Abschnitt {idx}/{total} auf inhaltliche & strukturelle GEO-Kriterien...",
        "spinner_merge": "Führe Befunde zusammen, dedupliziere & erstelle Master-Text...",
        "err_key": "Kein `GEMINI_API_KEY` gefunden. Bitte in `.streamlit/secrets.toml` oder als Umgebungsvariable `GEMINI_API_KEY` hinterlegen.",
        "err_short": "Bitte mindestens 50 Zeichen Text eingeben (aktuell: {n} Zeichen).",
        "err_long": "Text zu lang",
        "err_url": "URL konnte nicht geladen werden",
        "err_server": "Gemini-Serverfehler (5xx) nach Retries. Bitte kurz warten oder `gemini-2.5-flash-lite` wählen.",
        "err_quota": "Alle verfügbaren Free-Tier-Textmodelle haben aktuell ihr Rate-Limit (429) erreicht. Bitte ca. 60 Sekunden warten oder bei kürzeren Texten „Exhaustive Chunk-Prüfung“ in der Sidebar deaktivieren.",
        "metric_score": "GEO-Score",
        "metric_spots": "Befunde (gesamt)",
        "metric_chunks": "Geprüfte Chunks",
        "download_pdf": "📄 PDF herunterladen",
        "download_html": "🌐 HTML-Report herunterladen (PDF-Fallback)",
        "pdf_fallback_info": "WeasyPrint ist in dieser Umgebung nicht verfügbar – Export läuft als HTML.",
        "variance_disclaimer": (
            "Hinweis: Generative Modelle unterliegen einer natürlichen Varianz – "
            "für reproduzierbare Vergleiche empfiehlt sich ein zweiter Audit-Lauf als Diff-Check."
        ),
        "tabs": ["Entitäten", "Textstellen", "Bausteine", "Master-Text (HTML & Markdown)"],
        "master_label": "Optimierter Master-Text (HTML)",
        "master_md_label": "Optimierter Master-Text (Markdown)",
        "master_raw_exp": "HTML & Markdown zum Kopieren",
        "expand_master_btn": "Master-Text ausbauen (Volltext aus Chunks)",
        "expand_master_spinner": "Baue Volltext-Master abschnittsweise aus...",
        "pdf_super": "Generative Engine Optimization (GEO) • Voll-Audit",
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
        "default_focus": "Alle 7 GEO- & Semantik-Kriterien (substanzbasiert)",
        "chunk_sys_prompt": """
Du bist ein präziser, fairer GEO- & Semantik-Auditor. Prüfe den übergebenen HTML-Abschnitt auf diese 7 inhaltlichen und semantischen GEO-Kriterien:
1. Entitäten- & Semantik-Klarheit (nur echte benannte Entitäten, Institutionen, Fonds, Gesetze, Systeme – KEINE Pronomen wie „Du“ oder Übergänge wie „Das heißt“)
2. Direct-Answer-Snippets (Inverted Pyramid: direkte Antwort am Abschnittsanfang)
3. Fakten-, Zahlen- & Präzisionsdichte (konkrete Angaben statt vager Aussagen)
4. E-E-A-T & Quellennähe (Belege, Methodik, Nachvollziehbarkeit)
5. Chunk-Autonomie (RAG-Tauglichkeit: Abschnitt ist ohne Vorwissen verständlich)
6. Substanz statt Werbefloskeln (leere Marketing-Adjektive vermeiden)
7. Semantische HTML-Gliederung (sinnvolle H2/H3-Hierarchie, Listen/Tabellen für Aufzählungen)

STRIKTE ANTI-FEHLALARM-REGELN (ZWINGEND EINHALTEN):
- KEIN KORREKTORAT / KEINE WHITESPACE- ODER HTML-SYNTAX-KRITIK: Bemängle keine angeblich fehlenden Leerzeichen, doppelten Leerzeichen, fehlenden Zeilenumbrüche, `<br>`/`<p>`-Umbrüche oder kaputten HTML-Tags aus dem Parser.
- IGNORIERE UI-/SCRAPING-ARTEFAKTE: Isolierte Button- oder UI-Labels aus dem Scraping (z. B. „Toggle“, „Menü“, „Teilen“, „Kopieren“, „Drucken“, „Schließen“, „Mehr lesen“) sind KEIN Befund.
- KEINE BEFUNDE OHNE HANDLUNGSBEDARF: Wenn eine Entität oder Textstelle bereits klar ist und keine Änderung erforderlich ist, gib sie gar nicht erst aus (überspringe sie komplett).
- ERFINDE KEINE FEHLER: Wenn ein Satz oder Absatz bereits klar, präzise und gut strukturiert ist, gib KEINEN Befund dafür aus.
- Melde ausschließlich echte semantische, inhaltliche oder strukturelle GEO-Hebel mit spürbarem Mehrwert für KI-Antwortsysteme.
- Antworte ausschließlich auf DEUTSCH. Erfinde keine Statistiken oder Studien; nutze [Platzhalter].
""",
        "merge_sys_prompt": """
Du bist Chefredakteur für Generative Engine Optimization (GEO). Führe die aus allen Abschnitten gesammelten GEO-Befunde zu einem konsistenten Gesamtbericht zusammen.
- Verwirf triviale Schein-Befunde über Leerzeichen, Zeilenumbrüche, HTML-Tags, UI-Labels („Toggle“, „Menü“, „Teilen“) oder bloße Zeichensetzung konsequent.
- Entferne alle Entitäten und Befunde ohne Handlungsbedarf (z. B. „Klar“, „Keine Änderung erforderlich“).
- Behalte alle echten inhaltlichen, semantischen und strukturellen GEO-Befunde bei (exakte Duplikate zusammenführen).
- Erstelle einen flüssigen, GEO-optimierten `komplett_optimierter_text` in sauberem Markdown auf DEUTSCH.
- Nutze [Platzhalter] für fehlende Fakten/Quellen.
""",
    },
    "en": {
        "title": "🚀 GEO & Semantic Auditor",
        "caption": "Accurate chunk-by-chunk audit across all 7 GEO criteria – lossless auto-HTML conversion without whitespace false positives.",
        "sidebar_header": "Settings",
        "use_gh_label": "Use GitHub playbook as data source",
        "exhaustive_label": "Exhaustive chunk audit (every section separately)",
        "model_label": "AI Model",
        "query_label": "Target search query / keyword (optional)",
        "focus_label": "Style & focus (optional)",
        "source_mode_label": "Select input source",
        "input_sources": ["Text / Copy & Paste (Auto-HTML)", "Fetch URL"],
        "editor_placeholder": "Paste text or formatted content here (Ctrl+V / Cmd+V) – spaces & line breaks are preserved...",
        "clear_btn": "Clear",
        "paste_payload_label": "Auto-generated HTML for the audit (editable)",
        "paste_payload_placeholder": "Paste above or directly here – plain text is automatically converted to clean HTML...",
        "url_label": "Page URL",
        "url_placeholder": "https://example.com/article",
        "url_btn": "Fetch URL & preview",
        "url_auto_fetch": "Automatically fetching page content from URL...",
        "url_preview": "Extracted HTML from URL (editable before audit)",
        "preview_exp": "Rendered preview (how the text is audited)",
        "char_count": "Audit characters",
        "start_btn": "Run exhaustive audit",
        "spinner_chunk": "Auditing section {idx}/{total} for substantive GEO criteria...",
        "spinner_merge": "Merging findings, deduplicating & building master draft...",
        "err_key": "No `GEMINI_API_KEY` found. Please add it to `.streamlit/secrets.toml` or set the `GEMINI_API_KEY` environment variable.",
        "err_short": "Please enter at least 50 characters of text (currently: {n}).",
        "err_long": "Text too long",
        "err_url": "Failed to fetch URL",
        "err_server": "Gemini server error (5xx) after retries. Please wait a moment or select `gemini-2.5-flash-lite`.",
        "err_quota": "All available Free Tier text models hit a 429 rate/quota limit. Please wait ~60 seconds or uncheck 'Exhaustive chunk audit' in the sidebar for shorter texts.",
        "metric_score": "GEO Score",
        "metric_spots": "Total findings",
        "metric_chunks": "Chunks audited",
        "download_pdf": "📄 Download PDF",
        "download_html": "🌐 Download HTML report (PDF fallback)",
        "pdf_fallback_info": "WeasyPrint is unavailable in this environment – exporting HTML instead.",
        "variance_disclaimer": (
            "Note: Generative models exhibit natural variance – "
            "for reproducible checks, running a second audit pass as a diff check is recommended."
        ),
        "tabs": ["Entities", "Passages", "Blocks", "Master Text (HTML & Markdown)"],
        "master_label": "Optimized Master Text (HTML)",
        "master_md_label": "Optimized Master Text (Markdown)",
        "master_raw_exp": "Copy HTML & Markdown",
        "expand_master_btn": "Expand master text (full draft from chunks)",
        "expand_master_spinner": "Expanding full master draft section by section...",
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
        "default_focus": "All 7 GEO & semantic criteria (substantive)",
        "chunk_sys_prompt": """
You are an accurate, fair GEO & semantic auditor. Audit the provided HTML section across these 7 substantive GEO criteria:
1. Entity & semantic clarity (named entities, institutions, funds, laws, systems only – NO pronouns like "you" or transitions like "that means")
2. Direct-answer snippets (inverted pyramid: direct answer upfront)
3. Fact, metric & precision density (concrete specifics over vague claims)
4. E-E-A-T & source proximity (evidence, methodology, verifiability)
5. Chunk autonomy (RAG readiness: self-contained section comprehension)
6. Substance over marketing fluff (avoid empty promotional adjectives)
7. Semantic HTML hierarchy (logical H2/H3 structure, lists/tables for enumerations)

STRICT ANTI-FALSE-POSITIVE RULES (MANDATORY):
- NO WHITESPACE OR HTML-SYNTAX NITPICKING: Do not report alleged missing spaces, extra spaces, missing line breaks, `<br>`/`<p>` artifacts, or broken parser HTML tags.
- IGNORE UI/SCRAPING ARTIFACTS: Isolated button or UI labels from scraping (e.g. "Toggle", "Menu", "Share", "Copy", "Print", "Close", "Read more") are NOT findings.
- NO ACTION-NEEDED, NO OUTPUT: Omit any entity or passage that is already clear and requires no changes.
- DO NOT INVENT ERRORS: If a passage is already clear, precise, and well-structured, return NO finding for it.
- Only report genuine semantic, factual, or structural GEO improvements that meaningfully aid AI answer engines.
- Output strictly in ENGLISH. Do not fabricate statistics or studies; use [brackets].
""",
        "merge_sys_prompt": """
You are a managing editor for Generative Engine Optimization (GEO). Merge all section-level GEO findings into one consistent audit report.
- Strictly discard any trivial findings complaining about spaces, line breaks, HTML tags, UI labels ("Toggle", "Menu", "Share"), or minor punctuation.
- Drop any entities or findings with no action needed (e.g. "Clear", "No changes needed").
- Retain all genuine semantic, factual, and structural GEO findings (deduplicating exact repeats).
- Produce a fluent, GEO-optimized `komplett_optimierter_text` in clean Markdown in ENGLISH.
- Use [brackets] for missing facts/sources.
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


class ChunkAuditFindings(BaseModel):
    entitaeten_semantik_check: List[EntitaetenSemantikBefund] = Field(default_factory=list)
    optimierungs_stellen: List[GeoStelle] = Field(default_factory=list)
    fehlende_geo_bausteine: List[FehlenderBaustein] = Field(default_factory=list)


class GeoAuditReport(BaseModel):
    dokument_titel: str
    geo_score: int = Field(ge=0, le=100)
    executive_summary: str
    entitaeten_semantik_check: List[EntitaetenSemantikBefund] = Field(default_factory=list)
    optimierungs_stellen: List[GeoStelle] = Field(default_factory=list)
    fehlende_geo_bausteine: List[FehlenderBaustein] = Field(default_factory=list)
    komplett_optimierter_text: str


class SectionRewrite(BaseModel):
    optimierter_markdown: str


# ==============================================================================
# 5. HILFSFUNKTIONEN, FILTERUNG, QUOTA-FALLBACK & EXPORT
# ==============================================================================
FALSE_POSITIVE_PATTERNS = re.compile(
    r"\b(leerzeichen|zeilenumbruch|zeilenumbrüche|umbruch|umbrüche|missing space|missing line break|whitespace)\b",
    re.I,
)
HTML_NOISE_RE = re.compile(
    r"(syntaxfehler im html|html-tag|kaputtes tag|</\s*>|strongfehlt|unvollständiges tag)",
    re.I,
)
UI_ARTIFACT_RE = re.compile(
    r"^\s*(toggle|menu|menü|share|teilen|copy|kopieren|print|drucken|close|schließen|read more|mehr lesen)\s*$",
    re.I,
)
NO_ACTION_STATUS_RE = re.compile(
    r"^\s*(klar|ok|okay|passt|gut|valid|verified|kein handlungsbedarf|keine änderung|no action|clear)\s*$",
    re.I,
)
NO_ACTION_TEXT_RE = re.compile(
    r"\b(keine änderung erforderlich|kein handlungsbedarf|bereits klar|no changes? needed|no action required)\b",
    re.I,
)
ENTITY_STOPWORDS = {
    "du", "ihr", "wir", "ich", "sie", "er", "es", "das heißt", "das heisst", "unser bisheriges system",
}


def ist_entitaet_ohne_bedarf(item: EntitaetenSemantikBefund) -> bool:
    """Filtert Einträge heraus, bei denen semantisch alles klar ist und nichts geändert werden muss."""
    status = (item.status or "").strip()
    if NO_ACTION_STATUS_RE.match(status):
        return True
    kombi = f"{item.semantische_pruefung} {item.empfohlene_prazisierung}".strip()
    return bool(NO_ACTION_TEXT_RE.search(kombi))


def ist_fehlalarm(stelle: GeoStelle) -> bool:
    """Sicherheitsnetz: Filtert Leerzeichen-, Umbruch-, HTML-Tag- und UI-Scheinbefunde heraus."""
    if UI_ARTIFACT_RE.match((stelle.original_zitat or "").strip()):
        return True
    kombi = f"{stelle.original_zitat} {stelle.warum_problematisch} {stelle.wie_optimieren}"
    if FALSE_POSITIVE_PATTERNS.search(kombi) or HTML_NOISE_RE.search(kombi):
        return True
    return bool(NO_ACTION_TEXT_RE.search(f"{stelle.warum_problematisch} {stelle.wie_optimieren}"))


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


def norm_key(text: str) -> str:
    return re.sub(r"\W+", " ", text.lower()).strip()


def merge_chunk_findings(chunk_results: List[ChunkAuditFindings]) -> ChunkAuditFindings:
    entities_map: dict[str, EntitaetenSemantikBefund] = {}
    spots_map: dict[str, GeoStelle] = {}
    blocks_map: dict[str, FehlenderBaustein] = {}

    for res in chunk_results:
        for e in res.entitaeten_semantik_check:
            if ist_entitaet_ohne_bedarf(e):
                continue
            k = norm_key(e.entitaet_oder_begriff)
            if (
                k
                and k not in ENTITY_STOPWORDS
                and not UI_ARTIFACT_RE.match(e.entitaet_oder_begriff.strip())
                and k not in entities_map
            ):
                entities_map[k] = e
        for s in res.optimierungs_stellen:
            if ist_fehlalarm(s):
                continue
            k = f"{norm_key(s.original_zitat[:120])}|{norm_key(s.geo_kategorie)}"
            if k not in spots_map:
                spots_map[k] = s
        for b in res.fehlende_geo_bausteine:
            k = norm_key(b.baustein_titel)
            if k and k not in blocks_map:
                blocks_map[k] = b

    return ChunkAuditFindings(
        entitaeten_semantik_check=list(entities_map.values()),
        optimierungs_stellen=list(spots_map.values()),
        fehlende_geo_bausteine=list(blocks_map.values()),
    )


def _list_fallback_models(client: genai.Client, current_model: str) -> List[str]:
    """Liefert ausschließlich reine Text-Gemini-Modelle (keine Bild/Audio/Banana-Modelle)."""
    ordered = [c for c in ALLOWED_FALLBACK_MODELS if c != current_model]
    try:
        for m in client.models.list():
            name = getattr(m, "name", "")
            actions = getattr(m, "supported_actions", []) or []
            if "generateContent" in actions and name.startswith("models/gemini-"):
                kurz = name.replace("models/", "")
                kurz_lower = kurz.lower()
                if (
                    kurz != current_model
                    and kurz not in ordered
                    and ("flash" in kurz_lower)
                    and not any(bad in kurz_lower for bad in EXCLUDED_MODEL_KEYWORDS)
                ):
                    ordered.append(kurz)
    except Exception:
        pass
    return ordered


def parse_structured_response(resp, schema):
    if getattr(resp, "parsed", None) is not None:
        return resp.parsed
    raw = (getattr(resp, "text", "") or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.S).strip()
    return schema.model_validate_json(raw)


def call_gemini_structured(
    client: genai.Client,
    model_name: str,
    system_instruction: str,
    user_prompt: str,
    schema,
    max_tokens: int = 8192,
):
    clean_primary = model_name.strip()
    if not clean_primary or any(bad in clean_primary.lower() for bad in EXCLUDED_MODEL_KEYWORDS):
        clean_primary = "gemini-2.5-flash-lite"

    models_to_try = [clean_primary] + _list_fallback_models(client, clean_primary)
    last_error = None

    for active_model in models_to_try:
        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            response_mime_type="application/json",
            response_schema=schema,
            temperature=0.1,
            max_output_tokens=max_tokens,
        )
        for attempt in range(3):
            try:
                return client.models.generate_content(
                    model=active_model, contents=user_prompt, config=config
                )
            except errors.ServerError as err:
                last_error = err
                if attempt < 2:
                    time.sleep(2.0 * (2**attempt))
                    continue
            except errors.ClientError as err:
                last_error = err
                err_str = str(err).lower()
                status_code = getattr(err, "code", None)

                if status_code == 404 or any(
                    k in err_str
                    for k in ("404", "not_found", "not found", "not supported", "invalid argument")
                ):
                    break

                if status_code == 429 or "429" in err_str or "resource_exhausted" in err_str:
                    if (
                        "limit: 0" in err_str
                        or "perday" in err_str
                        or "per_day" in err_str
                        or "requests per day" in err_str
                    ):
                        break
                    if attempt == 0:
                        time.sleep(4.0)
                        continue
                    break

                raise
            except Exception as err:
                last_error = err
                err_str = str(err).lower()
                if "max_output_tokens" in err_str or "token" in err_str:
                    break
                raise

    if last_error is not None:
        raise last_error
    raise RuntimeError("Gemini-Anfrage fehlgeschlagen.")


def baue_volltext_master_aus_chunks(
    client: genai.Client,
    model_name: str,
    chunks: List[str],
    lang_choice: str,
    ziel_suchanfrage: str,
    zusatz_fokus: str,
    sys_prompt: str,
) -> str:
    """Optimiert jeden Chunk einzeln und setzt den Master-Text ohne Verdichtung zusammen."""
    teile: List[str] = []
    for idx, chunk_html in enumerate(chunks, start=1):
        if idx > 1:
            time.sleep(1.2)
        prompt = f"""
OUTPUT_LANGUAGE: {lang_choice}
SECTION: {idx} of {len(chunks)}
TARGET_QUERY: {ziel_suchanfrage or "Allgemeine KI-Sichtbarkeit"}
FOCUS: {zusatz_fokus or "Alle 7 GEO-Kriterien"}

Aufgabe: Überarbeite NUR diesen Abschnitt GEO-optimiert in sauberem Markdown.
- Behalte alle Fakten, Argumente, Aufzählungen und Unterpunkte dieses Abschnitts bei (keine Kurzfassung).
- Erfinde keine neuen Statistiken, Studien oder Quellen; nutze [Platzhalter].
- Ignoriere UI-Artefakte wie "Toggle".

HTML_SECTION:
---
{chunk_html}
---
"""
        resp = call_gemini_structured(
            client=client,
            model_name=model_name,
            system_instruction=sys_prompt,
            user_prompt=prompt,
            schema=SectionRewrite,
            max_tokens=8192,
        )
        parsed = parse_structured_response(resp, SectionRewrite)
        if parsed.optimierter_markdown.strip():
            teile.append(parsed.optimierter_markdown.strip())
    return "\n\n".join(teile)


def erstelle_report_html(
    report: GeoAuditReport,
    lang_code: str,
    ziel_suchanfrage: str,
    zusatz_fokus: str,
    format_hinweis: str,
    source_label: str,
    chunk_count: int,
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
            .disclaimer-box {{ background: #fefce8; border-left: 3px solid #ca8a04; padding: 8px 11px; font-size: 8.5pt; color: #713f12; margin-bottom: 16px; border-radius: 4px; }}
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
                <strong>{html.escape(t["pdf_source"])}:</strong> {html.escape(source_label)} ({chunk_count} Chunks)<br>
                <strong>{html.escape(t["pdf_date"])}:</strong> {jetzt}
            </div>
        </div>
        <div class="summary-grid">
            <div class="score-cell"><div class="score-num">{score}/100</div><div>{html.escape(t["metric_score"])}</div></div>
            <div class="exec-cell"><strong>{html.escape(t["pdf_summary"])}:</strong><br>{html.escape(report.executive_summary)}</div>
        </div>
        <div class="disclaimer-box">{html.escape(t["variance_disclaimer"])}</div>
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
    exhaustive_chunks = st.checkbox(t["exhaustive_label"], value=True)
    modell_name = (
        st.text_input(t["model_label"], value="gemini-2.5-flash-lite")
        .replace("models/", "")
        .strip()
    )
    ziel_frage = st.text_input(t["query_label"])
    zusatz_fokus = st.text_input(t["focus_label"])

st.title(t["title"])
st.caption(t["caption"])

input_source = st.radio(
    t["source_mode_label"],
    options=t["input_sources"],
    horizontal=True,
    label_visibility="collapsed",
)

rohtext = ""
html_payload = ""
format_hinweis = "Auto-HTML"
source_url = ""
url_input = ""

if input_source == t["input_sources"][0]:
    raw_input = rich_paste_auto_html_editor(t)
    if raw_input and raw_input.strip():
        html_payload = konvertiere_text_zu_html(raw_input)
        rohtext = html_zu_strukturiertem_text(html_payload)
        format_hinweis = "Copy & Paste (Auto-HTML)"

else:
    url_input = st.text_input(t["url_label"], placeholder=t["url_placeholder"]).strip()

    if st.button(t["url_btn"]):
        if not url_input:
            st.warning("Bitte zuerst eine URL eingeben.")
        else:
            try:
                with st.spinner(t["url_auto_fetch"]):
                    fetched_html, fetched_fmt = lade_text_von_url(url_input)
                st.session_state["url_html"] = fetched_html
                st.session_state["url_preview_area"] = fetched_html
                st.session_state["url_format"] = fetched_fmt
                st.session_state["url_source"] = url_input
            except Exception as exc:
                st.error(f"{t['err_url']}: {exc}")

    loaded_url = st.session_state.get("url_source", "")
    if st.session_state.get("url_html") and (not url_input or url_input == loaded_url):
        source_url = loaded_url
        format_hinweis = st.session_state.get("url_format", "URL (Auto-HTML)")
        st.caption(f"✓ Geladen: {source_url}")
        edited_url_html = st.text_area(
            t["url_preview"],
            height=220,
            key="url_preview_area",
        )
        html_payload = konvertiere_text_zu_html(edited_url_html)
        st.session_state["url_html"] = html_payload
        rohtext = html_zu_strukturiertem_text(html_payload)

if rohtext.strip():
    with st.expander(t["preview_exp"], expanded=False):
        st.markdown(rohtext)

col_btn, col_count = st.columns([2, 1])
with col_count:
    st.caption(f"{t['char_count']}: {len(rohtext):,} / {MAX_ZEICHEN:,}")
start_clicked = col_btn.button(t["start_btn"], type="primary", use_container_width=True)

if start_clicked:
    if input_source == t["input_sources"][1] and url_input and (
        not html_payload.strip() or url_input != st.session_state.get("url_source", "")
    ):
        try:
            with st.spinner(t["url_auto_fetch"]):
                fetched_html, fetched_fmt = lade_text_von_url(url_input)
            st.session_state["url_html"] = fetched_html
            st.session_state["url_preview_area"] = fetched_html
            st.session_state["url_format"] = fetched_fmt
            st.session_state["url_source"] = url_input
            source_url = url_input
            format_hinweis = fetched_fmt
            html_payload = fetched_html
            rohtext = html_zu_strukturiertem_text(html_payload)
        except Exception as exc:
            st.error(f"{t['err_url']}: {exc}")
            st.stop()

    api_key = get_gemini_api_key()
    if not api_key:
        st.error(t["err_key"])
        st.stop()
    if len(rohtext.strip()) < 50:
        st.error(t["err_short"].format(n=len(rohtext.strip())))
        if input_source == t["input_sources"][1] and html_payload.strip():
            with st.expander("Extrahiertes HTML (Diagnose)", expanded=True):
                st.code(html_payload, language="html")
        st.stop()
    if len(rohtext) > MAX_ZEICHEN:
        st.error(f"{t['err_long']} ({len(rohtext):,} / {MAX_ZEICHEN:,}).")
        st.stop()

    playbook_text, source_label = ("", "Standard-Prompt")
    if use_gh_playbook:
        playbook_text, source_label = load_github_playbook(lang_code, get_github_token())

    chunk_sys_prompt = t["chunk_sys_prompt"]
    if playbook_text:
        chunk_sys_prompt = (
            f"{chunk_sys_prompt}\n\n"
            f"REFERENCE PLAYBOOK ({source_label}):\n{playbook_text}"
        )

    html_chunks = (
        split_html_into_chunks(html_payload, CHUNK_SIZE, MAX_CHUNKS)
        if exhaustive_chunks
        else [html_payload]
    )

    client = genai.Client(api_key=api_key)
    chunk_results: List[ChunkAuditFindings] = []
    progress = st.progress(0.0, text="Starte GEO-Prüfung...")

    try:
        for idx, chunk_html in enumerate(html_chunks, start=1):
            progress.progress(
                (idx - 1) / (len(html_chunks) + 1),
                text=t["spinner_chunk"].format(idx=idx, total=len(html_chunks)),
            )
            if idx > 1:
                time.sleep(1.5)

            chunk_prompt = f"""
SECTION: {idx} of {len(html_chunks)}
OUTPUT_LANGUAGE: {lang_choice}
INPUT_FORMAT: {format_hinweis}
SOURCE_URL: {source_url or "n/a"}
TARGET_QUERY: {ziel_frage or t["default_query"]}
FOCUS: {zusatz_fokus or t["default_focus"]}

HTML_SECTION_TO_AUDIT:
---
{chunk_html}
---
"""
            resp = call_gemini_structured(
                client=client,
                model_name=modell_name,
                system_instruction=chunk_sys_prompt,
                user_prompt=chunk_prompt,
                schema=ChunkAuditFindings,
                max_tokens=8192,
            )
            parsed = parse_structured_response(resp, ChunkAuditFindings)
            chunk_results.append(parsed)

        progress.progress(len(html_chunks) / (len(html_chunks) + 1), text=t["spinner_merge"])
        merged = merge_chunk_findings(chunk_results)

        merge_prompt = f"""
OUTPUT_LANGUAGE: {lang_choice}
TARGET_QUERY: {ziel_frage or t["default_query"]}
FOCUS: {zusatz_fokus or t["default_focus"]}
CHUNKS_AUDITED: {len(html_chunks)}

MERGED_FINDINGS_JSON:
{merged.model_dump_json()}

ORIGINAL_HTML_EXCERPT:
---
{html_payload[:8000]}
---
"""
        merge_resp = call_gemini_structured(
            client=client,
            model_name=modell_name,
            system_instruction=t["merge_sys_prompt"],
            user_prompt=merge_prompt,
            schema=GeoAuditReport,
            max_tokens=8192,
        )
        report = parse_structured_response(merge_resp, GeoAuditReport)
    except errors.ServerError:
        progress.empty()
        st.error(t["err_server"])
        st.stop()
    except errors.ClientError as exc:
        progress.empty()
        if getattr(exc, "code", None) == 429 or "429" in str(exc) or "RESOURCE_EXHAUSTED" in str(exc):
            st.error(t["err_quota"])
        else:
            st.error(f"API-Fehler während der Prüfung: {exc}")
        st.stop()
    except Exception as exc:
        progress.empty()
        st.error(f"Fehler während der Prüfung: {exc}")
        st.stop()

    merged_final = merge_chunk_findings([
        ChunkAuditFindings(
            entitaeten_semantik_check=report.entitaeten_semantik_check,
            optimierungs_stellen=report.optimierungs_stellen,
            fehlende_geo_bausteine=report.fehlende_geo_bausteine,
        ),
        merged,
    ])
    report.entitaeten_semantik_check = [
        e for e in merged_final.entitaeten_semantik_check if not ist_entitaet_ohne_bedarf(e)
    ]
    report.optimierungs_stellen = [
        s for s in merged_final.optimierungs_stellen if not ist_fehlalarm(s)
    ]
    report.fehlende_geo_bausteine = merged_final.fehlende_geo_bausteine

    report_html = erstelle_report_html(
        report, lang_code, ziel_frage, zusatz_fokus, format_hinweis, source_label, len(html_chunks)
    )
    pdf_bytes = erstelle_geo_pdf_bytes(report_html)

    zeitstempel = datetime.now().strftime("%Y%m%d_%H%M")
    basis_name = f"GEO_Audit_{lang_code.upper()}_{bereinige_dateinamen(report.dokument_titel)}_{zeitstempel}"

    st.session_state["geo_report"] = report
    st.session_state["geo_report_html"] = report_html
    st.session_state["geo_pdf_bytes"] = pdf_bytes
    st.session_state["geo_export_base"] = basis_name
    st.session_state["geo_lang"] = lang_code
    st.session_state["geo_chunk_count"] = len(html_chunks)
    st.session_state["geo_html_chunks"] = html_chunks
    st.session_state["geo_model_name"] = modell_name
    st.session_state["geo_query"] = ziel_frage
    st.session_state["geo_focus"] = zusatz_fokus
    st.session_state["geo_format_hinweis"] = format_hinweis
    st.session_state["geo_source_label"] = source_label
    progress.empty()

if "geo_report" in st.session_state:
    report: GeoAuditReport = st.session_state["geo_report"]
    ui = UI_TEXT[st.session_state.get("geo_lang", lang_code)]
    base_name = st.session_state.get("geo_export_base", "GEO_Audit")
    pdf_bytes = st.session_state.get("geo_pdf_bytes")
    report_html = st.session_state.get("geo_report_html", "")
    chunk_count = st.session_state.get("geo_chunk_count", 1)

    st.divider()
    m1, m2, m3, m4 = st.columns([1, 1, 1, 2])
    m1.metric(ui["metric_score"], f"{report.geo_score}/100")
    m2.metric(ui["metric_spots"], len(report.optimierungs_stellen))
    m3.metric(ui["metric_chunks"], chunk_count)

    if pdf_bytes:
        m4.download_button(
            label=ui["download_pdf"],
            data=pdf_bytes,
            file_name=f"{base_name}.pdf",
            mime="application/pdf",
            use_container_width=True,
        )
    else:
        st.caption(ui["pdf_fallback_info"])
        m4.download_button(
            label=ui["download_html"],
            data=report_html.encode("utf-8"),
            file_name=f"{base_name}.html",
            mime="text/html",
            use_container_width=True,
        )

    st.write(report.executive_summary)
    st.info(ui["variance_disclaimer"])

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
                st.caption("Vorschlag (KI-Entwurf – bitte vor Übernahme prüfen):")
                st.success(s.was_schreiben_vorschlag)
    with tab3:
        st.caption(
            "Hinweis: Dies sind KI-generierte Entwurfs-Vorschläge – Quellen, Zahlen und "
            "Einordnungen vor der Veröffentlichung prüfen und ggf. doppelte Bausteine zusammenführen."
        )
        for b in report.fehlende_geo_bausteine:
            with st.expander(f"Vorschlag: {b.baustein_titel}"):
                st.write(b.warum_wichtig)
                st.code(b.fertige_vorlage, language=None)
    with tab4:
        st.info(
            "Master-Text (KI-Entwurf): Zusammengeführte, GEO-optimierte Neufassung auf Basis "
            "der Audit-Befunde und Bausteine – kein Originaltext. Fakten, Zahlen, Quellen und "
            "Zeitangaben vor der Veröffentlichung redaktionell prüfen."
        )
        chunks_fuer_ausbau = st.session_state.get("geo_html_chunks", [])
        if chunks_fuer_ausbau and st.button(ui["expand_master_btn"]):
            api_key = get_gemini_api_key()
            if not api_key:
                st.error(ui["err_key"])
            else:
                client = genai.Client(api_key=api_key)
                active_lang = st.session_state.get("geo_lang", lang_code)
                lang_ausgabe = "Deutsch" if active_lang == "de" else "English"
                try:
                    with st.spinner(ui["expand_master_spinner"]):
                        volltext = baue_volltext_master_aus_chunks(
                            client=client,
                            model_name=st.session_state.get("geo_model_name", modell_name),
                            chunks=chunks_fuer_ausbau,
                            lang_choice=lang_ausgabe,
                            ziel_suchanfrage=st.session_state.get("geo_query", ""),
                            zusatz_fokus=st.session_state.get("geo_focus", ""),
                            sys_prompt=ui["merge_sys_prompt"],
                        )
                    if volltext:
                        report.komplett_optimierter_text = volltext
                        updated_html = erstelle_report_html(
                            report,
                            active_lang,
                            st.session_state.get("geo_query", ""),
                            st.session_state.get("geo_focus", ""),
                            st.session_state.get("geo_format_hinweis", "Auto-HTML"),
                            st.session_state.get("geo_source_label", "Standard-Prompt"),
                            len(chunks_fuer_ausbau),
                        )
                        st.session_state["geo_report"] = report
                        st.session_state["geo_report_html"] = updated_html
                        st.session_state["geo_pdf_bytes"] = erstelle_geo_pdf_bytes(updated_html)
                        st.rerun()
                except Exception as exc:
                    st.error(f"Fehler beim Ausbauen des Master-Texts: {exc}")

        optimiertes_html = konvertiere_text_zu_html(report.komplett_optimierter_text)
        st.markdown(report.komplett_optimierter_text)
        with st.expander(ui["master_raw_exp"], expanded=True):
            st.text_area(
                ui["master_label"],
                value=optimiertes_html,
                height=260,
            )
            st.text_area(
                ui["master_md_label"],
                value=report.komplett_optimierter_text,
                height=220,
            )
