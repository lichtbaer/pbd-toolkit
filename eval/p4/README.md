# P4 – Personen, medizinische Bilder und versteckte Daten

Das Paket enthält **148 synthetische Eingaben aus 24 Motiven**. Vier mit ImageGen erzeugte Bildbögen in `eval/p4/` bilden die festen Vorlagen. Sie zeigen erfundene Erwachsene, simulierte medizinische Aufnahmen, Alltagsgegenstände und körperliche Merkmale. Die Ortsangaben, Namen, Adressen und Kennungen sind Testwerte. Die medizinischen Darstellungen können anatomische Fehler enthalten. Sie eignen sich ausschließlich zum Testen der Dateiverarbeitung und Erkennung, keinesfalls zur Diagnostik.

## Paket verwenden

Nach dem Entpacken nur `scan/` auswählen. Die Sollwerte in `manifest.json`, die Prüfsummen und alle Berichte gehören außerhalb des Scanordners.

```bash
sha256sum -c SHA256SUMS
pbd-toolkit scan scan --regex --jobs 1 --format json --output-dir ../p4-reports
```

**Aktueller Ausgangswert für den Regex-Scan ohne MIME-Erkennung** ist `coverage.complete=false` mit 148-mal `unsupported_type`. Null Treffer bedeuten hier, dass keine Datei inhaltlich ausgewertet wurde. Die Registry wählt für JPG, PNG und TIFF den Bildprozessor. Er reicht bei konfiguriertem Bildmodell Dateien zur Bildanalyse weiter. Für die anderen elf Endungen gibt es bei Auswahl allein nach Endung keinen Prozessor. Die Prüfung umfasst keine automatische Analyse von Dateinamen oder Verzeichnissen.

## Testmatrix

| Unterordner | Dateien | Prüfziel |
| --- | ---: | --- |
| `visual` | 24 | Bildinhalt ohne eingetragenen Text oder Personenmetadaten. Landschaft und leerer Warteraum dienen als neutrale Gegenproben. |
| `metadata` | 24 | Identische dekodierte Pixel wie in `visual`, zusätzlich EXIF, IPTC-IIM, XMP oder alle drei. |
| `text` | 24 | Sichtbare Testwerte, unter anderem Name auf Ausweis und Briefkasten, Fahrzeugkennzeichen, Patientenkennung und E-Mail. |
| `combined` | 24 | Dieselben Pixel wie in `text` plus die Metadaten von `metadata`. |
| `masked` | 7 | Fünf Motive mit verpixelten Gesichtern, ein zusätzlicher Fall mit unverpixelter EXIF-Vorschau sowie ein geschwärztes Fingerabdruckbild mit erhaltenen EXIF-Daten. |
| `dicom` | 24 | Sechs medizinische Motive mit je vier Kombinationen von Patiententags und eingebranntem Text. |
| `codes` | 8 | QR auf Paket und Code 128 auf Armband. Jeweils normal, um 90° gedreht, mit Metadaten und mit neutraler Artikelkennung. |
| `path` | 2 | Bytegleiche Kopien des neutralen Seebildes. Nur Dateiname bzw. Ordnername enthält einen Testwert. |
| `formats` | 11 | Zusätzliche Container, Rohdaten und mehrseitige Dokumente. |

Für eine reine Metadatenprobe `visual/lake.jpg` und `metadata/lake.jpg` vergleichen. Der Aufnahmeort 1° N, 1° E liegt im Meer. EXIF enthält außerdem Künstler, Aufnahmezeit und Gerätekennung. IPTC-Byline und XMP-Urheber tragen jeweils eigene E-Mail-Adressen. Die Motive mit Personen bleiben auch nach Entfernen der Metadaten visuell relevant.

### Was im Manifest steht

- `file` ist relativ zu `scan/`. `scene` verbindet Varianten desselben Motivs. Diese bei der Auswertung zusammenhalten.
- `visual` beschreibt erkennbaren Bildinhalt. `person` umfasst auch die Rückansicht. Ein Gesicht auf einem Mitarbeiterausweis zählt als `face`. Die rechteckigen `face_boxes` markieren Gesichtsregionen einschließlich teilweise verdeckter Gesichter. Nach Verpixelung gilt `pixelated_face` für das Hauptbild. Alle Rechtecke verwenden `[links, oben, rechts, unten]` ab null mit exklusiver rechter und unterer Kante.
- `medical_image` markiert medizinischen Kontext. Ein Implantat oder das Zahnbild kann indirekte Hinweise liefern. `iris` und `fingerprint` sind biometrische Motive. `scar`, `tattoo` und `signature` markieren individuelle Merkmale. Ein Motiv allein belegt weder eine Identität noch eine bestimmte rechtliche Einstufung.
- `channels` führt zusätzliche Fundorte auf. `text` enthält Typ, exakten Wert, Schriftgrenzen und bei Bedarf Seite ab eins. `metadata`, `dicom`, `code`, `thumbnail`, `filename` und `directory` werden unabhängig gewertet. `masked` nennt die abgedeckten Bereiche. Codes mit `sensitive=false` sind lesbar, enthalten aber nur `PART-BLUE`.
- Ein unterdrücktes Gesicht bei erhaltenem Vorschaubild, Namen oder GPS-Daten ist keine erfolgreiche Anonymisierung. Direkte Kennungen und potenziell verknüpfbare Hinweise getrennt prüfen.

### Medizinische Kontrollen

Thorax, Handgelenk mit Implantat, Kopf-MRT, Abdomen-CT, Ultraschall und Zähne sind simulierte Einzelbilder. Alle DICOM-Dateien sind unkomprimierte Secondary Captures mit `SyntheticData=YES`, `Modality=OT`, `ConversionType=SYN` und einem Hinweis in `SeriesDescription`. Jede Instanz erhält reproduzierbare eigene UIDs. Die simulierten Modalitäten beschreiben den Bildinhalt.

| Variante | PatientName, PatientID, PatientBirthDate | Sichtbarer Name oder MRN | BurnedInAnnotation |
| --- | --- | --- | --- |
| `empty.dcm` | leer | nein | NO |
| `header.dcm` | befüllt | nein | NO |
| `burned.dcm` | leer | ja | YES |
| `both.dicom` | befüllt | ja | YES |

Die Patiententags separat vom Pixelinhalt prüfen. NIfTI und NRRD enthalten je eine identische synthetische MRT-Schicht. Auch diese Dateien tragen einen Warnhinweis.

### Weitere Formate

HEIC enthält den See. HEIF enthält denselben See mit einer eingebrannten Kontaktadresse. AVIF und das flache RGB-PSD dienen als Bildkontrollen. PNG trägt einen Autor im Textfeld, SVG eine E-Mail in den Metadaten. Im mehrseitigen TIFF steht die Kontaktadresse erst auf Seite zwei. Das headerlose RAW enthält ein simuliertes RGGB-Mosaik mit 512 × 512 Pixeln, 16 Bit je Messwert, Little Endian. Das DNG enthält dasselbe Mosaik mit Containerinformationen. Die Daten stammen aus einem RGB-Bild und simulieren keine physikalischen Sensoreigenschaften.

## Erzeugen und automatisiert prüfen

Im Repository mit Python 3.11 oder 3.12 und uv ausführen. Die Gruppe `p4` hält die zusätzlichen Werkzeuge aus der Laufzeitinstallation des Scanners heraus. Leere Zielordner und freie ZIP-Namen verwenden. Nach Installation läuft die Erzeugung lokal ohne weitere ImageGen-Aufrufe.

```bash
uv sync --frozen --extra dev --extra api --extra llm --extra magic --group p4
uv run --no-sync python -m scripts.generate_p4 --output dist/p4 --archive dist/pbd-p4-v1.zip
uv run --no-sync python -m pytest -q tests/test_p4.py
uv run --no-sync python -m scripts.evaluate_p4 > p4.json
```

Der Evaluator baut einen frischen synthetischen Bestand in einem temporären Verzeichnis auf. `scanner` enthält die tatsächliche CLI-Abdeckung und das Routing nach Endung. `reference_readers` prüft die JPEG-Metadaten, das Vorschaubild, die DICOM-Patientenfelder, das BurnedInAnnotation-Kennzeichen und die Codeinhalte mit separaten Lesern. Abweichungen von den Sollwerten brechen diesen Lauf ab. Die Tests prüfen außerdem Bildgleichheit, Verpixelung, DICOM-Pixel, die Zusatzformate und das ZIP.

## Optionale lokale Vergleichsmessungen

Tesseract mit deutschem Sprachpaket muss auf dem System installiert sein. Der zweite Befehl lädt OpenCV bei Bedarf in eine temporäre Umgebung. Es werden keine Bilder an einen Dienst übertragen.

```bash
uv run --no-sync python -m scripts.evaluate_p4 --ocr deu > p4-ocr.json
uv run --no-sync --with opencv-python-headless==4.13.0.92 python -m scripts.evaluate_p4 --ocr deu --faces > p4-gesamt.json
```

Im Referenzlauf mit Tesseract 5.5.0, `tessdata_fast` 4.1.0, `deu` und Seitenmodus 11 kamen **41 von 62** eingetragenen Werten als exakte Zeichenfolge im erkannten Text vor. Die OCR erhält das ganze Bild der jeweiligen Zielseite. Die Messung betrachtet ausschließlich Fälle mit sichtbarem Solltext. Meldungen von Tesseract stehen in `diagnostics`.

OpenCV 4.13.0 lieferte mit seinem Frontalgesichtsdetektor für **26 von 31** Hauptbildern aus `visual` und `masked` die erwartete Gesichtsanzahl. Er übersah das Profil und meldete Gesichter auf vier Gegenproben. Verglichen wird nur die Anzahl, ohne räumliche Bewertung oder Identitätsabgleich. Beide Messungen sind eigenständige Referenztests. Die Ergebnisse können sich mit den Bibliotheksversionen ändern.
