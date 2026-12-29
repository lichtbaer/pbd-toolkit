# P3 – synthetische Dokumentbilder mit ImageGen

Das Paket enthält **48 Bilder**. Jedes der zwölf Motive liegt ausgefüllt und als neutrale Gegenprobe vor. Jede Fassung gibt es als PNG in Originalgröße und als kleineres, leicht unscharfes JPEG. Die Bildpaare haben denselben Hintergrund. So lässt sich prüfen, ob der Scanner den eingetragenen Wert oder nur die Feldbezeichnung erkennt.

## Bilder testen

Nach dem Entpacken nur `original/` oder `compact/` als Scanordner wählen. Die Sollwerte liegen außerhalb. Im Paketverzeichnis lassen sich die Prüfsummen und die Erkennung auf dem fehlerfreien Referenztext getrennt prüfen.

```bash
sha256sum -c SHA256SUMS
pbd-toolkit evaluate regex.json --engines regex --fail-under 1.0
```

Der Texttest erwartet 18 Treffer in 24 Referenztexten. Ein gewöhnlicher Bildscan mit `--regex` allein meldet die Bilddateien als nicht unterstützt. Für einen Bildtest die folgenden Profile aus dem Repository verwenden. Sie erzeugen dieselben synthetischen Eingaben in einem eigenen temporären Verzeichnis.

| Szenen | Eingetragene Werte |
| --- | --- |
| Geschäftsbrief, Visitenkarte, E-Mail | E-Mail, Name, Telefonnummer, IP-Adresse |
| Rechnung, Kontoauszug, Kassenbon | IBAN, BIC, Name, Testkartennummer |
| Arztbrief, Praxissoftware | Name, Diagnose, Medikament, Patientenkennung, E-Mail |
| Haftnotiz, Whiteboard, Notizbuch | Name, Telefonnummer, E-Mail, Anschrift |
| Versandetikett | Name, Anschrift, E-Mail |

Die Kontaktdaten verwenden erfundene Namen und Anschriften, reservierte Domains, das Dokumentationsnetz 192.0.2.0/24 und Berliner Medienrufnummern. Zahlungsdaten sind Testbeispiele aus dem Projekt. Keine echten Patientenakten, Konten oder Transaktionen verwenden. Alle 12 neutralen Fassungen enthalten keine eingetragenen personenbezogenen Werte. Die Überschriften „Rechnung“ und „ÜBERWEISUNG“ zählen in beiden Rechnungsfassungen als `SIGNAL_WORD`.

## Paket aus dem Quellprojekt bauen

Im Projektverzeichnis mit Python 3.11 oder 3.12 ausführen. Nach Installation der Abhängigkeiten läuft der Generator offline. Ein leeres Zielverzeichnis und einen freien Archivnamen wählen.

```bash
uv sync --frozen --extra dev --extra llm --extra api --extra magic
uv run --no-sync python -m scripts.generate_p3 --output dist/p3 --archive dist/pbd-p3-v1.zip
uv run --no-sync python -m pytest -q tests/test_p3.py
```

Der Generator liest `eval/p3/scenes.yaml`. Jede Zeile enthält die linke obere Position in Pixeln, die Schriftgröße und den Text. Markierte Zeilen enthalten genau einen Wert in der P1-Schreibweise `{TYP|Wert}` und eine neutrale Alternative. Signalwörter bleiben in beiden Fassungen stehen. Winkel gelten für die gesamte Schriftfläche. Für die verkleinerte Variante halbiert der Generator beide Abmessungen mit Lanczos, wendet einen Gaußfilter mit Radius 0,75 an und speichert mit JPEG-Qualität 55. Die Varianten kombinieren drei Veränderungen. Daraus lässt sich keine Wirkung eines einzelnen Filters ableiten.

| Datei | Inhalt |
| --- | --- |
| `original/`, `compact/` | Je 24 Bilder mit 768 × 512 bzw. 384 × 256 Pixeln |
| `reference.json` | 24 eindeutige Texte mit 29 Annotationen aus 12 kanonischen Typen. Zeichenpositionen beginnen bei null und schließen das Ende aus. |
| `regex.json` | Dieselben Texte mit den 18 für die Regex-Engine erwarteten Annotationen aus acht Typen |
| `manifest.json` | Pro Bild relativer Pfad, ID des Referenztexts, Variante, Sollwerte und umschließende Rechtecke `[links, oben, rechts, unten]` in Pixeln. Ursprung oben links, rechte und untere Kante exklusiv. JPEG-Rechtecke sind die nach außen gerundeten, skalierten Schriftgrenzen vor Unschärfe und Kompression. |
| `SHA256SUMS` | Prüfsummen aller übrigen Paketdateien |

## Deutsche OCR und Regex

Lokal Tesseract mit deutschem Sprachpaket installieren, unter Debian beispielsweise `tesseract-ocr` und `tesseract-ocr-deu`. Der Test verwendet Tesseract im Blockmodus `--psm 6`. Der erkannte Text läuft anschließend durch die Regex-Engine des Projekts mit Strukturprüfung.

```bash
tesseract --list-langs
uv run --no-sync python -m scripts.evaluate_p3 ocr --language deu > p3-ocr.json
```

Der Bericht vergleicht zwei Stufen. `transcribed` zählt alle erwarteten Werte, die als exakte Zeichenfolge im OCR-Text vorkommen. Für die Regex-Messung müssen Typ und Wert übereinstimmen. Eine falsch gelesene Ziffer kann dadurch sowohl einen fehlenden als auch einen zusätzlichen Treffer verursachen. Die Zählung erfolgt je Datei einschließlich Wiederholungen. `neutral_fp` erfasst zusätzliche Funde auf den Gegenproben.

| Referenzlauf | Gelesene Werte | Korrekte Regex-Treffer | Zusätzliche Treffer | Davon auf Gegenproben | Mikro-F1 |
| --- | ---: | ---: | ---: | ---: | ---: |
| PNG | 23/29 | 15/18 | 1 | 0 | 0,8824 |
| JPEG | 22/29 | 12/18 | 3 | 0 | 0,7273 |

Gemessen mit Python 3.12.14, Pillow 13.0.0, FreeType 2.14.3, Tesseract 5.5.0 und `deu` aus `tessdata_fast` 4.1.0. Schwierigkeiten bereiteten unter anderem die Telefonnummer auf der Haftnotiz und das schräge Versandetikett. Die Werte hängen von den Bibliotheken und dem Sprachmodell ab. Die beiden Varianten stammen aus denselben zwölf Szenen und bilden keine unabhängigen Stichproben.

## Lokales Bildmodell

Nur mit einem bereits laufenden OpenAI-kompatiblen Bildserver ausführen. Port und Modellkennung mit Version an die lokale Installation anpassen. Das Skript verwendet `127.0.0.1`, den Pfad `/v1/chat/completions` und den festen Platzhalterschlüssel `synthetic`. Es sendet ausschließlich frisch erzeugte Testbilder. Den lokalen Server so konfigurieren, dass er die Bilder lokal verarbeitet.

```bash
uv run --no-sync python -m scripts.evaluate_p3 images --port 8082 --model 'lokaler-modellname:version' > p3-bilder.json
```

Für das Bildmodell zählen alle 29 Annotationen je Variante. Es erhält die gemeinsame Typenliste sowie die Bilddaten. Ergebnisse werden pro Datei mit den Sollwerten verglichen. Modell- oder OCR-Aufruffehler stehen separat im Bericht, zählen nicht als erfolgreiche Gegenproben und führen zu einem Fehlerstatus. Qualitätsabweichungen dienen der Diagnose. Die Offline-Tests prüfen die Bildübertragung mit simulierten Antworten. Es liegt keine Qualitätsmessung eines realen Bildmodells vor.

## Herkunft und Reproduzierbarkeit

Die drei PNG-Vorlagen in `eval/p3/` wurden mit ImageGen als textfreie Bögen mit je vier Motiven erstellt und visuell geprüft. `office.png` zeigt Geschäftspapiere und ein Mailfenster, `notes.png` einen Praxisbogen und Schreibflächen, `records.png` Kontoauszug, Fachanwendung, Kassenbon und Etikett. Die Kacheln sind zeilenweise ab null nummeriert. Die fest gespeicherten Vorlagen machen einen erneuten ImageGen-Aufruf überflüssig. Die Sollwerte stammen aus der Szenendatei und sind unabhängig von der Erkennung.

Die mitgelieferten Schriften [Caveat](https://github.com/google/fonts/tree/main/ofl/caveat) und [Lato](https://github.com/google/fonts/tree/main/ofl/lato) stehen unter der SIL Open Font License 1.1. Die Lizenztexte liegen neben den Schriften als `Caveat-OFL.txt` und `Lato-OFL.txt`. Caveat simuliert Handschrift. Echte individuelle Handschriften können deutlich stärker variieren.
