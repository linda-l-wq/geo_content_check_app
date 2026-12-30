# Leitfaden: GEO-Texte schreiben (Generative Engine Optimization)

Dieser Leitfaden fasst alle Prinzipien, Strukturen, technischen Bausteine und Qualitätssicherungen zusammen, die nötig sind, um Texte so zu schreiben, dass KI-Suchsysteme und Antwortmaschinen (**Google AI Overviews / AI Mode, ChatGPT Search, Perplexity, Claude, Copilot**) sie verstehen, als Quelle auswählen, sauber chunken und zitieren – **ohne** den menschlichen Lesefluss zu zerstören.

---

## 1. Was GEO ist – und worin der Unterschied zu klassischem SEO liegt

* **Klassisches SEO** optimiert primär auf Rankings in Linklisten (CTR, Keywords, Backlinks).
* **GEO (Generative Engine Optimization)** optimiert auf **Extrahierbarkeit, Entitäten-Klarheit, Zitierfähigkeit und Konsens** in generativen Antworten und RAG-Pipelines (Retrieval-Augmented Generation).
* **Zielbild:** Ein Text ist gleichzeitig:
  1. **Menschlich stark:** klar, lebendig, glaubwürdig, ohne Füllwörter.
  2. **Maschinell anschlussfähig:** eindeutig benannte Entitäten, beantwortbare Teilfragen, zitierbare Fakten, saubere HTML-/Schema-Struktur.

---

## 2. Die 7 Kernprinzipien für GEO-Texte

1. **Entitäten- & Semantik-Klarheit**
   * Benenne Dinge, Konzepte, Methoden, Orte, Normen, Personen und Marken beim Namen.
   * Vermeide vage Sammelbegriffe und Pronomen-Ketten (*„das Tool“*, *„das Verfahren“*, *„diese Lösung“*, *„es“*, *„man“*), wenn der Bezug im Absatz nicht sofort eindeutig ist.
2. **Direct-Answer-Snippets (Inverted Pyramid)**
   * Beantworte die Kernfrage direkt im ersten Absatz (oder direkt unter einer W-Frage als H2/H3) in 2–4 prägnanten Sätzen.
   * Danach folgen Nuancen, Ausnahmen, Beispiele und Gegenargumente.
3. **Fakten-, Zahlen- & Präzisionsdichte**
   * Ersetze vage Adjektive (*„sehr schnell“*, *„viele Kunden“*, *„effizient“*) durch konkrete Einheiten, Zeiträume, Spannen, Bedingungen oder Messgrößen.
   * Wo keine belastbaren Daten vorliegen: **keine Zahlen erfinden**, sondern sauber einordnen oder mit `[Platzhalter / Quelle prüfen]` markieren.
4. **E-E-A-T & Quellennähe**
   * Verweise auf Primärquellen, Studien, Normen, offizielle Dokumentationen, Methoden oder eigene Praxisergebnisse.
   * Mache Autorenschaft, Aktualität (`Stand: ...`), Methodik und Grenzen der Aussage transparent.
5. **Chunk-Autonomie (RAG-Tauglichkeit)**
   * Jeder Abschnitt (ca. 80–180 Wörter) sollte für sich genommen verständlich bleiben, falls ein Retriever ihn isoliert aus dem Dokument zieht.
   * Wiederhole bei Bedarf die Ziel-Entität im ersten Satz des Abschnitts statt nur *„Dies“* oder *„Hier“* zu schreiben.
6. **Substanz statt Werbefloskeln**
   * Streiche unbelegte Superlative (*„einzigartig“*, *„revolutionär“*, *„marktführend“*).
   * Ein warmer, pointierter oder journalistischer Stil ist ausdrücklich erlaubt – solange die Aussage prüfbar bleibt.
7. **Maschinenlesbare Struktur**
   * Klare Heading-Hierarchie (`H1` → `H2` → `H3`), Tabellen für Vergleiche, nummerierte Listen für Abläufe, Bulletpoints für Merkmale, FAQ-Blöcke für Long-Tail-Fragen.

---

## 3. Schritt-für-Schritt-Workflow zum Schreiben

### Schritt 1: Search- & Prompt-Intent klären
* Welche Frage stellt der Nutzer in ChatGPT/Perplexity/AI Mode?
* Welcher **Follow-up-Intent** folgt typischerweise (Kosten, Risiken, Alternativen, Voraussetzungen, Schritte)?
* Welches Format erwartet die Antwort (Definition, Vergleich, Anleitung, Entscheidungshilfe)?

### Schritt 2: Entitäten- & Fakten-Briefing anlegen
* **Hauptentität:** Was ist der Gegenstand?
* **Angrenzende Entitäten:** Welche Alternativen, Normen, Tools, Zielgruppen oder Regionen gehören dazu?
* **Eigenanteil (Information Gain):** Eigene Tests, Tabellen, Grenzfälle, Checklisten, Preisspannen, Fehlerbilder.
* **Quellenliste:** Nur verifizierte Links/Studien/Dokumente einplanen.

### Schritt 3: Gerüst (Outline) bauen
* `H1`: Eindeutiges Thema (kein Clickbait ohne Substanz).
* **Answer-First-Lead** (direkt unter H1).
* `H2`-Blöcke als klare Themen- oder Frage-Chunks.
* **Vergleichstabelle** (falls mehrere Optionen existieren).
* **Praxis-/Fehler-/Grenzfall-Abschnitt** (erhöht Vertrauen und Zitierwert).
* **FAQ** (kurze, direkte Antworten auf echte Nutzerfragen).

### Schritt 4: Entwurf schreiben (Chunk für Chunk)
* Schreibe erst den Kern-Chunk (Antwort + Bedingung), dann Begründung/Beispiel.
* Halte Sätze aktiv und präzise; vermeide verschachtelte Schachtelsätze.
* Nutze Zwischenüberschriften, die das Thema des Abschnitts exakt vorwegnehmen.

### Schritt 5: GEO- & Semantik-Refinement
* Pronomen-Check: Zeigt jedes *„er/sie/es/dieser“* unmissverständlich auf genau eine Entität?
* Zahlen- & Claim-Check: Ist jede Behauptung belegt oder als Einschätzung/Hypothese gekennzeichnet?
* Snippet-Check: Lässt sich aus dem Text ein 40–60-Wörter-Auszug kopieren, der ohne Kontext Sinn ergibt?

### Schritt 6: OnPage-, Schema- & Pflege-Finish
* Sichtbares Datum (`Aktualisiert am` / `Stand`) setzen.
* Interne Verlinkung mit beschreibenden Ankertexten zu Themen-Hubs und Vertiefungen.
* Passendes JSON-LD (z. B. `Article`, `FAQPage`, `HowTo`, `Organization`, `Person` mit `sameAs`).

---

## 4. Bewährte Textbausteine & Muster

### Muster A: Direct-Answer-Lead
> **[Entität] ist [Kategorie/Definition] und dient dazu, [Hauptnutzen].** In der Praxis lohnt sich der Einsatz vor allem dann, wenn [Bedingung 1] und [Bedingung 2]; weniger geeignet ist [Entität], wenn [Ausschlusskriterium]. Typische Kosten liegen – je nach Umfang – bei [Spanne/Einheit].

### Muster B: Chunk-sicherer Vergleichs-Absatz
> **Im Vergleich zu [Alternative]** punktet **[Entität]** bei [Stärke], während [Alternative] bei [Stärke] vorn liegt. Entscheidend ist im Alltag [Kriterium], weil [Ursache-Wirkungs-Zusammenhang].

### Muster C: Bedingte Empfehlung (statt Absolutheit)
> Für [Zielgruppe A] empfiehlt sich [Option A] wegen [Faktor]. Für [Zielgruppe B] ist [Option B] meist die bessere Wahl, sofern [Voraussetzung].

---

## 5. Technische & strukturelle Signale (über den reinen Text hinaus)

* **HTML-Semantik:** Echte `<table>`-Elemente für Matrizen, `<ol>` für Reihenfolgen, `<ul>` für Aufzählungen, saubere `id`-Anker für Deep-Links.
* **Zugänglichkeit für Crawler:** Keine kritischen Fakten ausschließlich in Bildern, Canvas, Accordions per JS-Zwang oder PDFs verstecken.
* **Konsistenz über das Web:** Marken-, Personen-, Preis- und Leistungsdaten müssen auf Website, Impressum, Profiles (`sameAs`), Verzeichnissen und PR-Quellen übereinstimmen.
* **Frische & Pruning:** Veraltete Jahreszahlen, tote Links und doppelte Kannibalisierungs-Seiten bereinigen.

---

## 6. Typische Anti-Patterns (unbedingt vermeiden)

* **„In diesem Artikel erfährst du…“-Intro** ohne sofortige Antwort.
* **Wall-of-Text** ohne Zwischenüberschriften oder Strukturmarker.
* **Keyword-Stuffing & Synonym-Karussell**, das Entitäten verwässert.
* **Halluzinierte Statistiken oder Fake-Studien** (zerstört Vertrauen und Zitierfähigkeit).
* **Reines KI-Glattspülen** ohne eigene Position, Beispiele oder Grenzen.
* **Ungeprüfte „Best-of“-Listen** ohne Kriterien, Testbasis oder Aktualität.

---

## 7. Prompt-Vorlage für GEO-Texte & -Audits

```text
Rolle: Du bist Redakteur und Auditor für Generative Engine Optimization (GEO).
Aufgabe: [Schreibe / Überarbeite] einen Text zum Thema [Entität / Thema] für die Zielgruppe [Zielgruppe] und den Such-Intent [Intent].

Vorgaben:
1. Starte mit einer direkten, präzisen Antwort (Direct-Answer-Lead), danach Kontext und Bedingungen.
2. Benenne Entitäten explizit; vermeide unklare Pronomen-Bezüge in neuen Absätzen.
3. Nutze klare H2/H3-Strukturen, kompakte Chunks und – wo sinnvoll – eine Vergleichstabelle sowie FAQ.
4. Keine erfundenen Zahlen, Studien oder Zitate. Markiere fehlende Fakten mit [Quelle/Wert prüfen].
5. Formuliere natürlich, fachlich präzise und frei von leeren Werbefloskeln.
6. Füge am Ende einen kurzen Quellen-/Prüfhinweis (Stand, Annahmen, offene Punkte) an.
