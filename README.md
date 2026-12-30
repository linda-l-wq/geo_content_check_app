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
## Features im Überblick

- **Mehrsprachigkeit (DE / EN):** Über die Sidebar lässt sich die gesamte Oberfläche, Prompt-Steuerung und Report-Ausgabe zwischen Deutsch und Englisch umschalten.
- **Eingabequellen & Auto-HTML:**
  - **Text / Copy & Paste:** Ein Rich-Paste-Editor wandelt eingefügte Texte und Formatierungen verlustfrei in sauberes HTML um (inkl. Toolbar für Fett, Kursiv, H2/H3, Listen und Leeren) und bietet ein editierbares HTML-Feld.
  - **URL laden:** Lädt Webseiten inkl. Encoding- und Kompressionsbehandlung (`gzip`/`deflate`), extrahiert den Hauptartikel über `_WebArticleExtractor` und erlaubt Nachbearbeiten vor dem Audit.
- **Chunk-basierte Prüfung & Exhaustive-Modus:** Längere Inhalte (bis 30.000 Zeichen) werden an Block-Tags in Chunks zerlegt. Mit **„Exhaustive Chunk-Prüfung“** prüft die App jeden Abschnitt einzeln (gründlicher, mehr API-Calls); deaktiviert läuft der Inhalt gebündelt (schneller, spart Quota).
- **7 GEO- & Semantik-Kriterien:** Bewertet werden Entitäten- und Semantik-Klarheit, Direct-Answer-Snippets, Fakten-/Zahlendichte, E-E-A-T & Quellennähe, Chunk-Autonomie, Substanz statt Werbefloskeln sowie semantische HTML-Gliederung.
- **Stil & Schwerpunkt sowie Ziel-Suchanfrage:** Optionale Steuerfelder in der Sidebar, die Tonalität, Fokus und Keyword an Chunk-Audit, Merge und Master-Ausbau übergeben.
- **GitHub-Playbook / Lokale Guides:** Kann redaktionelle Schreib-Playbooks aus GitHub oder lokal (`knowledge/`) als Referenz in die Prüfung einbinden.
- **Anti-Fehlalarm- & No-Action-Filter:** Filtert Whitespace-/HTML-Parser-Kritik, UI-Artefakte (wie `Toggle`, `Menü`, `Teilen`), Stoppwörter sowie Einträge ohne Handlungsbedarf (z. B. „Klar“, „Keine Änderung erforderlich“) heraus und dedupliziert Befunde.
- **Strukturierte Auswertung (4 Tabs):**
  - **Entitäten:** Zeigt semantische Prüfungen und Präzisierungen für relevante Entitäten.
  - **Textstellen:** Listet konkrete Stellen mit Priorität, Kategorie, Zitat, Begründung und Formulierungsvorschlag.
  - **Bausteine:** Schlägt fehlende GEO-Elemente inklusive fertiger Vorlagen vor.
  - **Master-Text (HTML & Markdown):** Zeigt den optimierten Entwurf als Vorschau sowie als kopierbares HTML und Markdown.
- **Master-Text ausbauen (Batch-Volltext):** Baut den Master-Text im 4. Tab gebündelt aus den gespeicherten Chunks im journalistischen Stil mit Übergängen aus – statt bei einer Kurzfassung zu bleiben – und aktualisiert den Report im `session_state`.
- **Modell-Fallback & Retry-Logik:** Fängt temporäre Serverfehler und Rate-Limits ab und weicht bei Bedarf auf hinterlegte Flash-Textmodelle aus.
- **PDF- & HTML-Export:** Erzeugt einen formatierten Report mit GEO-Score und exportiert als PDF (sofern WeasyPrint verfügbar ist) oder sonst als HTML-Fallback.

### Sidebar-Einstellungen im Detail

- **Exhaustive Chunk-Prüfung (alle Absätze einzeln):** Zerlegt lange Inhalte in einzelne Abschnitte (Chunks) und prüft sie gründlich nacheinander[cite: 3]. Deaktiviert läuft der Text gebündelt schneller und schont API-Limits[cite: 3].
- **KI-Modell:** Legt fest, welches Gemini-Modell für Audit, Merge und Master-Ausbau genutzt wird (Standard: `gemini-2.5-flash-lite`)[cite: 3]. Bei Rate-Limits oder Fehlern greift der Fallback-Mechanismus.
- **Ziel-Suchanfrage / Keyword (optional):** Gibt dem Audit das Keyword oder die Frage mit, für die der Text optimiert werden soll[cite: 3].
- **Stil & Schwerpunkt (optional):** Steuert Tonalität, Zielgruppe und inhaltlichen Fokus (z. B. journalistischer Fließtext, Zahlenbelege oder RAG-Tauglichkeit) für Prüfung und Master-Text[cite: 3].

