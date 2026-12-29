# P1 – Formate, Scanstatus und Berichte

Dieses Paket ergänzt die zweisprachigen Testdaten aus [PR #195](https://github.com/lichtbaer/pbd-toolkit/pull/195). Es kann separat mit dem zugehörigen Quellstand getestet werden. Sämtliche Eingaben sind synthetisch. Die Testnummern ausschließlich offline verwenden.

## Erzeugung aus dem Repository

```bash
uv sync --frozen --extra dev --extra magic
uv run --frozen python -m scripts.generate_p1_coverage --archive dist/pbd-p1-coverage-v1.zip
uv run --frozen python -m pytest -q tests/test_p1_coverage.py
```

Der Generator schreibt nach `dist/p1-coverage`. Mit `--output` lässt sich ein eigenes leeres Zielverzeichnis angeben. Bereits vorhandene gleichnamige Testdateien werden ersetzt, fremde Dateien bleiben bestehen. Die optionale ZIP-Datei wird aus einem frischen temporären Verzeichnis erzeugt und enthält ausschließlich generierte Testdaten, Sollwerte, diese Anleitung und Prüfsummen. Das Paket benötigt keine Downloads von Modellen und kein Outlook.

## Testläufe

Die folgenden Befehle gelten im entpackten ZIP oder im generierten Verzeichnis mit installiertem Scanner. Die vier Unterverzeichnisse getrennt scannen, damit Sollwerte und Berichte keine zusätzlichen Treffer verursachen. Die Prüfsummen gelten für das ZIP nach dem Entpacken.

```bash
sha256sum -c SHA256SUMS
pbd-toolkit eval-extraction manifest.json --fail-under 1.0
pbd-toolkit scan formats --regex --format json --output-dir out/formats
pbd-toolkit scan coverage --regex --exclude '*.bak' --format json --output-dir out/coverage
pbd-toolkit scan routing --regex --format json --output-dir out/normal
pbd-toolkit scan routing --regex --use-magic-detection --format json --output-dir out/magic
pbd-toolkit scan reports-input --regex --format json --redact --pseudonymize --output-dir out/copies
```

### 38 lesbare Dateien in `formats/`

Das Extraktionsmanifest enthält 123 erwartete Textstellen und prüft zusätzlich verbotene Inhalte. Die Pfade gelten relativ zu `manifest.json`. Alle 38 Dateien sollen vollständig gelesen werden. Der Integrationstest prüft die Adressen auch über die CLI mit 65.536 Zeichen pro Textabschnitt und 128 Zeichen Überlappung.

| Dateiformate | Prüfpunkte |
| --- | --- |
| TXT, MD, MARKDOWN, MDOWN, MKD | Lange Zeile, Adresse an der Abschnittsgrenze, LF und CRLF, Namen und Umlaute |
| CSV, XLS, XLSX, ODS | Komma, Tab, Semikolon, zitierte Trennzeichen, UTF-8-BOM und Windows-1252, zweites Blatt, führende Nullen, leere Zelle, IBAN und Steuer-ID. In XLSX steht ein gespeichertes Formelergebnis |
| PDF, DOCX, ODT, RTF, PPT | Zweite Seite, Textläufe, Tabellen, Kopf- und Fußzeilen, Sonderzeichen, Text aus Folie und Notizen |
| EML, MBOX, MSG | Absender und Empfänger, Klartext, HTML, DOCX-Anhang, zweite Nachricht, eingebettete MSG-Datei |
| ZIP | PDF, CSV, EML mit Anhang und inneres ZIP mit eigener Adresse |
| HTM, HTML, XML, JSON, YAML, YML | Sichtbarer Text, ignorierte Kommentare und Skripte, Attribute und Elemente, verschachtelte Listen |
| INI, CFG, CONF, PROPERTIES, ENV | Kontakt, Dokumentations-IP und funktionsloser Passwortwert, ignorierter Kommentar |
| VCF, ICS, ICAL, IFB | Gefaltete Zeilen, Kalenderparameter, Teilnehmer, Organisator, Ortsangabe und Frei-/Gebucht-Meldung |
| DB, SQLITE, SQLITE3 | Zwei Tabellen, Text im UTF-8-BLOB, NULL und eine rein numerische Spalte, die nicht als PLZ erscheinen soll |

**Herkunft der Binärformate.** Die Datei `antwort.msg` wird mit dem gemeinsamen OLE2-Generator in `scripts/msg_fixture.py` aus MAPI-Eigenschaften, Empfänger- und Anhangsdaten erzeugt. `scripts/p1_documents.py` baut die innere Nachricht direkt im Speicher und fügt sie als MSG-Datei neben dem DOCX-Anhang ein. Das PPT ist ein minimales OLE2-Beispiel mit einem PowerPoint-Datenstrom für den Extraktor. Eine visuelle Darstellung in Office wird nicht geprüft. PDF und DOCX nutzen die vorhandenen P0-Helfer. Die XLS-Erzeugung benötigt das Dev-Paket xlwt.

### 11 Statusfälle in `coverage/`

Mit der Option `--exclude '*.bak'` und ohne PDF-OCR gelten die Einzelwerte in `coverage.json`. Die Tests deaktivieren OCR gezielt. Mit `--fail-on-incomplete` muss der Lauf mit Code 6 enden.

| Status | Anzahl | Erwartung |
| --- | ---: | --- |
| `scanned_completely` | 3 | Leere TXT-Datei, neutrale Datei und eine mit Adresse |
| `partly_scanned` | 3 | EML, MSG und ZIP mit je einem defekten PDF. Der Bericht muss die Ursache und die Funde aus den lesbaren Teilen enthalten |
| `failed` | 2 | Beschädigte DOCX- und ZIP-Dateien |
| `unsupported_type` | 1 | Unbekannte Dateiendung |
| `no_text_found` | 1 | PDF mit reiner Bildseite |
| `excluded` | 1 | Ausgeschlossene BAK-Datei |

Insgesamt sind sechs E-Mail-Treffer zu erwarten. Die Tests prüfen außerdem die Anhangsgrenzen von 50 Dateien und 50 MiB anhand der Größen- und Zählerprüfung sowie drei und vier Verschachtelungsebenen mit echten EML-Dateien. Der inkrementelle Test verwendet eine separate Kopie. Nur unveränderte Dateien ohne Fund werden übersprungen. Eine nachträglich ergänzte Adresse muss beim folgenden Lauf erscheinen.

### 6 Fälle in `routing/`

Ohne Magic liefert nur `log.txt` eine Adresse. Bei Erkennung von `text/plain` und `application/pdf` kommen `test.log`, `README`, `.env` und ein PDF mit unbekannter Endung hinzu. Das Ergebnis der MIME-Erkennung kann je nach installiertem Backend abweichen. Für reproduzierbare Integrationstests werden die MIME-Werte vorgegeben. `sample.tif` wird einem Bildprozessor zugeordnet und im reinen Regex-Lauf als nicht unterstützt gezählt.

### 2 Dateien in `reports-input/`

`reports.json` enthält Typ, Wert und Schweregrad jedes erwarteten Fundes. Für die folgenden Varianten jeweils einen eigenen Ausgabeordner verwenden.

| Zusätzliche Optionen | Erwartete Funde |
| --- | ---: |
| Keine | 7 |
| `--deduplicate` | 6, gleiche Werte in anderen Dateien bleiben erhalten |
| `--whitelist whitelist.txt` | 5 |
| `--whitelist whitelist.txt --deduplicate` | 4 |
| `--min-severity HIGH` | 2, IBAN und Testkarte |
| `--fail-on-severity CRITICAL` | 7, Exitcode 5 |

Die API-Prüfung vergleicht Datei, kanonischen Typ, Schweregrad und Häufigkeit nach Deduplizierung. Maskierte und pseudonymisierte Kopien werden getrennt von den regulären Berichten überprüft. Die Kopien sollen die Struktur der Testtexte erhalten und alle erkannten Testwerte ersetzen. Die regulären Berichte enthalten weiterhin die Fundwerte. Eine Whitelist nimmt Werte von der Erkennung aus und wird für die Prüfung der Kopien nicht verwendet.

### Mehrdeutige Texte

`pbd-toolkit evaluate DATEI.json --engines regex --format json` liefert neben F1 je Typ das Feld `false_positives_per_100_documents`. Es zählt zusätzliche Funde je 100 Texte. Für einen leeren Datensatz bleibt der Wert `null`. Der separate Diagnosesatz aus PR #195 enthält elf bewusst schwierige Texte. In der Ausgangsmessung ergeben vier zusätzliche Funde 36,36 Fehlalarme je 100 Texte. Die kleine Auswahl erlaubt keine Schätzung für Produktivdaten.
