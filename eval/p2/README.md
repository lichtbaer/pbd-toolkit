# P2 – Last, OCR und lokale Modelle

Alle Eingaben sind synthetisch. Jedes Profil hat einen eigenen Eingabeordner und eine gleichnamige JSON-Datei mit den Sollwerten. Nur den gewünschten Ordner scannen. Das übergeordnete Verzeichnis enthält auch die Lösungen und die Prüfsummen.

## ZIP verwenden

Im entpackten Verzeichnis mit installiertem Scanner ausführen. Die Befehle verwenden ausschließlich die Regex-Engine. Für den PDF-Vergleich ohne OCR eine Installation ohne das Extra `ocr` verwenden.

```bash
sha256sum -c SHA256SUMS
pbd-toolkit scan load --regex --format json --output-dir ../reports/load
pbd-toolkit scan controls --regex --jobs 1 --format json --output-dir ../reports/controls
pbd-toolkit scan pdf --regex --format json --output-dir ../reports/pdf
```

| Ordner | Erwartung |
| --- | --- |
| `load/` | 1.000 oder 10.000 Dateien, alle vollständig gelesen, je eine Adresse in 20 % der Dateien |
| `controls/` | DOC, 7Z und TAR.GZ ohne Unterstützung, zwei Lesefehler, ein lesbarer Text mit `next@example.test` |
| `pdf/` | Ohne OCR fünfmal kein Text und einmal nur die Textseite von `mixed.pdf` mit `office@example.test` |
| `images/` | Ohne Bildmodell 32 nicht unterstützte Dateien. Mit Modell je 16 ausgefüllte und leere Beispiele |

Die drei kleinen Kontrollvorlagen sind unter `eval/p2` versioniert. LibreOffice Writer hat `legacy@example.test` als Word 97 exportiert. py7zr 1.1.5 hat `note.txt` mit `archive@example.test` verpackt. Ghostscript 10.05.1 hat das Test-PDF mit `locked@example.test` und dem öffentlichen Testpasswort `synthetic` erzeugt. Zum Test der Fehlerbehandlung bleiben die Dateien ungeöffnet im Scanordner. Der Generator ergänzt ein TAR.GZ, ein absichtlich abgeschnittenes DOCX und eine lesbare TXT-Datei.

## Aus dem Repository erzeugen und prüfen

Die folgenden Befehle laufen ab dem Projektverzeichnis mit Python 3.11 oder 3.12. Die Versionen aus `uv.lock` verwenden, insbesondere Pillow 13 für den eingebauten skalierbaren Font und die Bildformate. Für jedes Paket einen leeren Ordner und einen neuen ZIP-Namen wählen.

```bash
uv sync --frozen --extra dev --extra llm --extra api --extra magic
uv run --no-sync python -m scripts.generate_p2 --archive dist/pbd-p2-v1.zip
uv run --no-sync python -m scripts.generate_p2 --count 10000 --output dist/p2-large --archive dist/pbd-p2-large-v1.zip
uv run --no-sync python -m pytest -q tests/test_p2.py
```

Das Offline-Paket benötigt keinen Modellzugriff. Die Tests erzwingen den Pfad ohne OCR, prüfen die Auswahl der Bildseiten mit einem simulierten OCR-Aufruf und kontrollieren die Bildübertragung mit simulierten HTTP-Antworten. Die kurze Cache-Prüfung verwendet 50 Dateien. Die größeren Messungen und die tatsächlichen Modellaufrufe laufen separat.

## Laufzeit messen

`--seed` steuert die Zuordnung zu Dateinamen (Vorgabe 202606). TXT, HTML, CSV, JSON und XML sind gleich häufig. Je die Hälfte hat vier oder 128 Wiederholungen eines neutralen Satzes. `--duplicates` steuert den Anteil bytegleicher Kopien von 0 bis 50 in Fünferschritten (Vorgabe 10). Die Kopien zählen zur Gesamtmenge. In `load.json` stehen die Verteilung sowie pro Datei Größe in Bytes, SHA-256, E-Mail-Sollwert oder Leerstring und gegebenenfalls das Original.

```bash
uv run --no-sync python -m scripts.p2_load --hardware rechner-a --output dist/basis.json
uv run --no-sync python -m scripts.p2_load --hardware rechner-a --baseline dist/basis.json --output dist/vergleich.json
uv run --no-sync python -m scripts.p2_load --hardware rechner-a --count 10000 --output dist/gross.json
```

Der Runner erzeugt die Daten temporär und misst mindestens drei Runden mit je drei separaten CLI-Prozessen, einem Worker und einem frischen Scan-Cache je Runde. Der Lastvergleich und die P2-Tests ignorieren die persönliche Scankonfiguration aus `PBD_TOOLKIT_CONFIG`, damit keine zusätzlichen Engines, Webhooks oder Analysedatenbanken aktiviert werden. Die Zeiten umfassen Prozessstart, Scan und JSON-Ausgabe. Dateierzeugung und anschließende Validierung liegen außerhalb der Messung. Der Betriebssystem-Cache bleibt aktiv.

| Phase | Dateien aus dem Cache bei 1.000 / 10.000 | Erwartete Treffer |
| --- | --- | --- |
| `cold` | 0 / 0 | 200 / 2.000 |
| `warm` | 800 / 8.000 | 200 / 2.000 |
| `changed` | 799 / 7.999 | 201 / 2.001 |

Die letzte Phase ergänzt genau eine vorher unauffällige TXT-Datei um `updated@example.test`. Dateien mit Treffern scannt das Toolkit immer erneut. Jede Abweichung bei Dateistatus, Dateiname, Typ, Wert oder Trefferzahl bricht die Messung ab. Während eines Laufs Quellcode, installierte Pakete und OCR-Einstellungen unverändert lassen, da sie in den Cache-Schlüssel eingehen.

Für `--hardware` dieselbe Kennung nur bei gleicher Maschine und gleichen Ressourcen verwenden. Der Vergleich prüft zusätzlich Plattform, Python-Version, Parameter und Manifest-Hash. Steigt der Median einer Phase um **mehr als 30 %**, endet der Vergleich mit Fehler. Für PRs misst der CI-Job `p2-performance` den Basisstand und den Änderungsvorschlag auf demselben Runner mit 1.000 Dateien und speichert beide Berichte. Absolute Zeiten von anderen Maschinen eignen sich nur zur Orientierung.

## OCR separat ausführen

Poppler (`pdfinfo`, `pdftoppm`), Tesseract und die verwendeten Sprachpakete müssen lokal verfügbar sein. Das Profil prüft die Sprachpakete und protokolliert Versionen, DPI, extrahierten Text, Treffer und übersprungene Inhalte.

```bash
uv sync --frozen --extra ocr
PBD_OCR_LANG=eng PBD_OCR_DPI=300 uv run --no-sync python -m scripts.p2_profiles ocr > ocr.json
```

Bei der Referenzmessung mit Tesseract 5.5.0, Poppler 26.05.0, pdf2image 1.17.1 und pytesseract 0.3.13 (`eng`, 300 dpi) stimmten die E-Mail-Treffer bei Bildscan, gemischtem PDF und leerem Formular. Die drei Diagnosefälle verfehlten den Sollwert. Bei 90° Drehung und 144 × 50 Pixeln ging die Adresse verloren. Aus `O0O0@example.test` wurde `OOOO0@example.test`. Solche Abweichungen bleiben im Bericht sichtbar. Fehler der OCR-Infrastruktur oder falsche Ergebnisse der drei Standardfälle lassen den Lauf scheitern. Für den Scannerstandard `deu+eng` beide Sprachpakete installieren und die Sprachvariable weglassen.

## Lokale Modelle

Alle Profile erzeugen ihre Eingaben frisch in einem temporären Verzeichnis. Sie laden selbst keine Modelle herunter. Für spaCy das deutsche Modell separat installieren. Der zweite Befehl lädt das Modell einmalig von der offiziellen Release-Seite.

```bash
uv sync --frozen --extra spacy
uv pip install --no-deps https://github.com/explosion/spacy-models/releases/download/de_core_news_sm-3.8.0/de_core_news_sm-3.8.0-py3-none-any.whl
uv run --no-sync python -m scripts.p2_profiles spacy --model de_core_news_sm > ner.json
```

Der Lauf mit spaCy 3.8.21 und `de_core_news_sm` 3.8.0 wertete die 16 deutschen P1-Kontexttexte aus `context_de.json` mit den Überlappungsregeln des Projekts aus. Von 70 Annotationen gehören 27 zu den drei gemessenen Typen. Davon stimmten 23 überein, vier fehlten und 17 zusätzliche Vorhersagen waren Fehlalarme. Das ergibt einen Mikro-F1 von 0,6866. F1 je Typ betrug 0,7647 für PERSON, 0,6667 für LOCATION und 0,3333 für ORGANIZATION. Für Organisationen gibt es nur ein positives Beispiel. Diese Stichprobe dient der Diagnose.

Das Bildprofil benötigt einen ausdrücklich gestarteten lokalen, OpenAI-kompatiblen Bildserver mit `/v1/chat/completions`, der den Platzhalterschlüssel `synthetic` akzeptiert. Nur bei vorhandenem Server ausführen und die tatsächlich bereitgestellte Modellkennung inklusive Version angeben.

```bash
uv sync --frozen --extra llm
uv run --no-sync python -m scripts.p2_profiles images --port 8081 --model 'lokaler-modellname:version' > bilder.json
```

Die Zieladresse ist `127.0.0.1`. Das Profil vergleicht pro Bild die erkannten E-Mail-Werte exakt und erfasst Modellfehler separat. Serverfehler führen zu einem Fehlerstatus. JPG, JPEG, PNG, GIF, BMP, TIF, TIFF und WEBP enthalten jeweils ein Formular und einen nachgebildeten Bildschirm, beide mit und ohne Adresse. Die Varianten prüfen den Transport verschiedener Formate mit demselben Kontaktwert. Für ein reales Bildmodell liegt noch keine Qualitätsmessung vor.
