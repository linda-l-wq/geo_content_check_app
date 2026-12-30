# GEO- & Semantik-Auditor

Eine Streamlit-App, mit der du Texte, kopierte Inhalte oder Webseiten-URLs automatisch gegen **7 GEO- und Semantik-Kriterien** prüfen lassen kannst – inklusive Entitäten-Check, konkreten Textvorschlägen, fehlenden Bausteinen, PDF-/HTML-Export und einem ausbaubaren Master-Text.

## So ist das Projekt entstanden

Der Aufbau lief in mehreren praktischen Schritten, immer getrieben von echten Testläufen und Fehlern aus dem Alltag:

1. **Grundgerüst mit Streamlit & Gemini:** Zuerst entstand die Oberfläche mit Sidebar-Einstellungen (Sprache Deutsch/Englisch, Modellwahl, Ziel-Keyword, Schwerpunkt), API-Key-Laden über Secrets/Umgebungsvariable und strukturierten Ausgaben über Pydantic-Schemas.
2. **Saubere Eingabe statt Copy-&-Paste-Chaos:** Texte und Webseiten werden in bereinigtes HTML überführt (`_WebArticleExtractor` und ein Rich-Paste-Editor), damit Formatierungen erhalten bleiben, ohne dass HTML-Tags im Editor doppelt escaped werden.
3. **Chunk-Audit statt Alles-auf-einmal:** Längere Inhalte (bis 30.000 Zeichen) werden in Abschnitte zerlegt (`CHUNK_SIZE`, `MAX_CHUNKS`) und nacheinander geprüft. Die Checkbox **„Exhaustive Chunk-Prüfung“** steuert, ob jeder Abschnitt einzeln analysiert wird (gründlicher, aber mehr API-Calls) oder alles gebündelt läuft (schneller).
4. **Fehlalarme & Rauschen ausmerzen:** Nach den ersten Audits flogen typische Störfaktoren raus:
   - Whitespace- und Zeilenumbruch-Kritik
   - kaputte Parser-Tags (z. B. `</ >strong`)
   - UI- und Scraping-Reste wie `Toggle`, `Menü` oder `Teilen`
   - Pronomen/Füllwörter in der Entitäten-Liste sowie Einträge mit „Keine Änderung erforderlich“
5. **Besserer Master-Text im 4. Tab:** Statt den kompletten Artikel im Merge-Schritt zu einer Kurzfassung oder einer reinen Bullet-Liste zu verdichten, kam ein Ausbau-Schritt hinzu, der Abschnitte gebündelt im journalistischen Stil mit Übergängen zusammensetzt und HTML-/PDF-Export aktualisiert.
6. **Stabilität & Fehlersuche:** Syntax- und Einrückungsfehler im `try`/`except`-Block, Tippfehler bei Imports, Rate-Limit-Fallbacks und längere Wartezeiten beim Master-Ausbau wurden nach und nach entschärft.

## Was die App heute kann

- **Eingabequellen:** Text/Copy & Paste (mit Auto-HTML) oder URL laden mit editierbarer HTML-Vorschau.
- **7 GEO-Kriterien:** Entitäten- & Semantik-Klarheit, Direct-Answer-Snippets, Fakten-/Zahlendichte, E-E-A-T, Chunk-Autonomie, Substanz statt Werbefloskeln und semantische HTML-Gliederung.
- **4 Ergebnis-Tabs:** Entitäten, Textstellen, Bausteine und Master-Text (HTML & Markdown) inkl. Ausbau-Button.
- **Export:** PDF-Download (wenn WeasyPrint verfügbar ist) oder HTML-Report als Fallback.

## Kurzstart

1. `GEMINI_API_KEY` in `.streamlit/secrets.toml` oder als Umgebungsvariable setzen.
2. Abhängigkeiten installieren (`streamlit`, `google-genai`, `pydantic`, optional `weasyprint`).
3. App starten:

```bash
streamlit run app.py
