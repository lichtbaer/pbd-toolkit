# P1 – synthetische Testdaten für den pbD-Scanner

Dieser erste Teil von P1 erweitert die Tests um zweisprachige Fachtexte, Gegenproben und zehn Formatpaare. Er lässt sich unabhängig von P0 ausführen. Die Beispiele enthalten erfundene Personen, reservierte Maildomains, Dokumentationsnetze, Beispielnummern und funktionslose Zugangsdaten. Die Nummern dienen ausschließlich lokalen Formattests. Eine plausible Schreibweise belegt weder eine tatsächliche Vergabe noch fachliche Gültigkeit.

## Aus dem Quellprojekt erzeugen

Im Projektverzeichnis mit Python 3.11 oder 3.12 und uv ausführen.

```bash
uv sync --frozen --extra dev
uv run --frozen python -m scripts.generate_p1 --archive dist/pbd-testdaten-p1.zip
uv run --frozen python -m pytest -q tests/test_p1.py
```

Der Generator schreibt die Daten standardmäßig nach `dist/p1`. Für einen anderen Zielordner `--output` setzen. Vorhandene gleichnamige Dateien werden ersetzt. Einen eigenen leeren Ordner verwenden, da fremde Dateien bestehen bleiben und einen Verzeichnisscan beeinflussen können. Mit `--archive` wird zusätzlich ein ZIP aus einem frischen temporären Verzeichnis erzeugt. Die Generierung benötigt keine Modelle oder externen Dienste.

## Mit installiertem Scanner prüfen

Ins entpackte ZIP oder nach `dist/p1` wechseln. Die folgenden Befehle setzen den Scanner aus diesem Branch voraus. Ältere Versionen können Markdown-Codeblöcke auslassen und PowerPoint-Notizen doppelt zählen.

```bash
pbd-toolkit eval-extraction manifest.json --fail-under 1.0
pbd-toolkit scan scan --regex --format json --output-dir reports
pbd-toolkit evaluate regex_de.json --engines regex --fail-under 1.0
pbd-toolkit evaluate regex_en.json --engines regex --fail-under 1.0
pbd-toolkit evaluate diagnostics.json --engines regex
```

Für den regulären Scan nur den Unterordner `scan/` auswählen. Die Sollwerte liegen in `manifest.json` außerhalb des Eingabeverzeichnisses. Die Dateipfade gelten relativ zum Manifest. Nach dem Entpacken lässt sich das Paket mit `sha256sum -c SHA256SUMS` prüfen.

| Daten | Umfang | Prüfkriterium |
| --- | ---: | --- |
| `regex_de.json` | 50 Texte, 100 Annotationen | 10 Typen mit je 10 Beispielen |
| `regex_en.json` | 50 Texte, 100 Annotationen | 8 Typen mit je mindestens 10 Beispielen |
| `negatives.json` | 20 Texte | Null Fehlalarme bei ungültigen Prüfziffern, fehlendem Kontext und ähnlichen Zeichenfolgen |
| Formatpaare in `scan/` | 20 Dateien | Je eine Adresse im Positivfall und kein Treffer im Gegenfall |
| `context_de.json`, `context_en.json` | je 16 Texte, 70 Annotationen | Für Modelle separat auswerten, ohne Regex-Mindestwert |
| `diagnostics.json` | 11 Texte, 12 Annotationen | Bekannte Verwechslungen und seltene Formate separat messen |

**Erwartetes Ergebnis im Ordner `scan/`** sind 140 vollständig gelesene Dateien und 210 Treffer in 110 Dateien. 30 Dateien bleiben ohne Fund. Die Extraktionsprüfung erwartet 166 Textstellen und keinen verbotenen Text. Die Tests vergleichen für JSON und CSV die Dateinamen, kanonischen Typen, Werte und Häufigkeiten mit dem Manifest. Beim API-Scan-Dienst prüfen sie die Dateinamen, Typen und Häufigkeiten, da die Analysedatenbank keine Originalwerte enthält.

Die Formate prüfen den letzten Absatz im ODT-Brief, die Sprechernotizen der zweiten PPTX-Folie, einen Base64-Anhang der zweiten MBOX-Nachricht, eine VCF-Arbeitsadresse, einen ICS-Teilnehmer, einen INI-Wert neben einer auskommentierten Adresse, verschachteltes YAML, einen Markdown-Codeblock, RTF sowie eine Windows-1252-CSV mit Semikolon im zitierten Feld.

## Aussagekraft und offene Fälle

Insgesamt liegen je Sprache 170 Annotationen aus Regex- und Kontexttexten vor. Über alle Gruppen einschließlich der Diagnosefälle gibt es Beispiele für alle 34 kanonischen Typen. Die Modelltexte in `context/` umfassen unter anderem fiktive Gesundheits- und Personalakten und explizite Selbstauskünfte. Sie verwenden ausschließlich die im Text genannten Eigenschaften. Ein mögliches separates Experiment bei bereits installiertem Modell ist `pbd-toolkit evaluate context_de.json --engines gliner`. Für PERSON, LOCATION und ORGANIZATION im deutschen Teil dokumentiert [P2](../p2/README.md) die spaCy-Ergebnisse.

Die Tests fordern F1 von 1,0 pro Typ nur für die kuratierten Regex-Gruppen. Das ist ein Regressionstest. Für eine unabhängige Bewertung sollten zusätzliche, bisher ungesehene Texte und andere Werte verwendet werden. Einige Zahlungsbeispiele kommen in beiden Sprachen in unterschiedlicher Schreibweise vor.

Die schwierigeren Texte stehen unverändert in `diagnostics/`. Die Ausgangsmessung ergibt acht richtige, vier fehlende und vier zusätzliche Treffer. Automatische Tests begrenzen die Fehlerzahlen und erlauben Verbesserungen.

- Drei Passnummern im Satzkontext werden übersehen. Eine davon wird zusammen mit „abgeschlossen“ als IBAN gemeldet.
- In „Patient ID“ gewinnt das Signalwort vor der Patientenkennung.
- Eine Artikelnummer erscheint als Postleitzahl und eine Versionsnummer als IPv4-Adresse.
- Steuer-ID, Rentenversicherungsnummer, Ausweis, AHV-Format und der reine PGP-Anfangsmarker ergänzen die Typabdeckung.

Weitere P1-Arbeit umfasst zusätzliche Formate wie MSG, teilweise lesbare und beschädigte Container, Maskierung, Whitelists und Deduplizierung.

## Fälle pflegen

Die Dateien unter `eval/p1/` im Quellprojekt enthalten pro Zeile eine stabile Kennung, ein Leerzeichen und den Text. Ein Beispiel zeigt das Format.

```text
support Antwort an {EMAIL|service@example.test} erbeten.
```

Der Generator entfernt die Markierungen und berechnet die Positionen im resultierenden Unicode-Text mit exklusivem Ende. Die Sollwerte stammen aus den Markierungen. Die Ausgabe des Scanners fließt nicht in ihre Erzeugung ein.
