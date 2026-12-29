# Synthetische Testdaten für das pbD Toolkit

Ziel ist ein Verzeichnis, das sich nach dem Auschecken direkt scannen lässt. Für jede Datei soll vorab feststehen, welche Inhalte lesbar sind, welche Funde ein bestimmtes Scanprofil liefern soll und ob der Scan vollständig war. So lässt sich bei einem fehlenden Treffer unterscheiden, ob die Dateiauswahl, die Textextraktion oder die Erkennung versagt hat.

Die [P0-Anleitung](p0.md) beschreibt den Offline-Scan, die Neuerzeugung und das ZIP-Paket. P1 verteilt sich auf die [zweisprachigen Fachtexte](p1/README.md) und die [Format- und Berichtsprüfungen](p1-coverage.md). [P2](p2/README.md) ergänzt Lasttests, OCR, Bild- und Sprachmodelle sowie Fehlerfälle. Die Ziele für den Ausbau der Annotationen und den Performancevergleich stammen aus [Phase 5 des Qualitätsplans](../docs/about/quality-plan.md#phase-5-detection-quality-and-performance-l-ongoing).

## Ausgangslage

Geprüft mit Version 0.9.0, Commit `a9e95ea`, Python 3.12. Die folgenden Werte beziehen sich auf die mitgelieferten Evaluierungsdaten, nicht auf alle in pytest dynamisch erzeugten Dateien.

| Prüfung | Umfang | Gemessen | Aktuelle CI-Grenze |
| --- | --- | --- | --- |
| [Deutsch](datasets/synthetic_de.json), Regex | 30 Texte, 38 Annotationen, davon 11 verschiedene Typen, 4 Texte ohne Annotation | 26 Treffer, 0 Fehlalarme, 12 übersehen, Micro-F1 0,812 | ≥ 0,80 |
| [Englisch](datasets/synthetic_en.json), Regex | 8 Texte, 8 Annotationen, 5 Typen, 1 Text ohne Annotation | 8 Treffer, 0 Fehlalarme, Micro-F1 1,000 | ≥ 0,95 |
| [Extraktion](datasets/extraction/manifest.json) | CSV, Markdown, EML mit Anhang, XLS und PPT | 15 von 15 Textstellen gelesen | Recall 1,0 und keine verbotenen Textstellen |

Die zwölf deutschen Auslassungen entfallen auf sechs Personen, fünf Orte und einen Gesundheitsbegriff. BIC, Steuer-ID und Gesundheit sind jeweils nur einmal vertreten. Das englische Ergebnis sagt wenig über seltene Schreibweisen aus. Alle fünf Extraktionsfälle haben leere `forbidden`-Listen.

Die [Registry](../pbd_toolkit/file_processors/__init__.py) registriert 25 Prozessoren. Die [Taxonomie](../pbd_toolkit/core/entity_types.py) kennt 34 Typen, von denen bisher elf in den beiden Textdatensätzen vorkommen. [Tests für Scanstatus](../tests/test_scan_coverage.py), [Mailanhänge](../tests/test_mail_attachments.py) und [Archive](../tests/test_zip_documents.py) liefern bereits Vorlagen. Der im Ausgangsstand fehlende Ordner `Testdaten/synthetic_data_collection/` enthält jetzt das P0-Paket für die [Performance-Szenarien](../tests/perf/scenarios.json).

## P0 – ein sofort prüfbares Paket

Zehn Paare aus je einer positiven und einer in Aufbau und Länge ähnlichen unauffälligen Datei ergeben 20 Dateien. In jedem Positivfall steht eine eindeutige Adresse wie `fall-docx@example.test` nur an der angegebenen Stelle. Der Gegenfall enthält dort einen neutralen Text. Alle übrigen Felder, einschließlich Mailkopf, Dateiname und Metadaten, bleiben frei von weiteren Treffern. Bei EML dafür beispielsweise nur Betreff und MIME-Felder als Kopf verwenden.

| Datei | Einziger Fundort der Adresse | Was ein Fehlschlag aufdeckt |
| --- | --- | --- |
| TXT | Letzte Zeile ohne abschließenden Zeilenumbruch | Textende abgeschnitten |
| CSV | Letzte Zeile unter der Spalte E-Mail | Spaltenbezug verloren |
| JSON | Wert im zweiten Objekt einer Liste | Verschachtelung übersprungen |
| HTML | Sichtbarer Absatz | Sichtbarer Text fehlt |
| PDF mit Text | Zweite Seite | Nur erste Seite gelesen |
| DOCX | Tabellenzelle | Nur Absätze gelesen |
| XLSX | Zweites Blatt, letzte befüllte Zelle | Nur erstes Blatt gelesen |
| EML | Base64-kodierter TXT-Anhang | Nur Nachrichtentext gelesen |
| ZIP | TXT in einem Unterordner | Archivinhalt übergangen |
| SQLite | TEXT-Spalte der zweiten Tabelle | Nur erste Tabelle gelesen |

Fünf weitere Dateien prüfen fachliche Unterschiede. Der [Integrationstest](../tests/test_synthetic_data.py) prüft die folgenden Fälle über die CLI.

| Datei | Text bzw. extrahierte Zellen | Erwartete Typen |
| --- | --- | --- |
| TXT | `IBAN DE89 3704 0044 0532 0130 00` | `IBAN` |
| TXT | `IBAN DE88 3704 0044 0532 0130 00` | keine, falsche Prüfziffer |
| TXT | `BIC COBADEFFXXX` | `BIC` |
| TXT | `COBADEFFXXX` | keine, fehlender Bankkontext |
| CSV | `Email: fall-k@example.test` und `Karte: 4111 1111 1111 1111` | `EMAIL`, `CREDIT_CARD` |

**Abnahme für P0** bei Standard-Regex ohne Whitelist, Cache oder Modelle. Alle 25 Dateien sind vollständig lesbar. Die zehn Paare ergeben zehn Dateien mit je einem `EMAIL`-Fund und zehn ohne Fund. Insgesamt sind das 13 Dateien mit und 12 ohne Fund. Pro Datei Typ und Wert prüfen. Eine korrekte Gesamtsumme kann eine Vertauschung verdecken.

## Formatmatrix für den Ausbau

P1 erweitert die alltäglichen Fachfälle und die Extraktionsprüfung. P2 braucht zusätzliche Abhängigkeiten, spezielle Dateierzeuger oder größere Ressourcen. Die P0-Formate erhalten in P1 weitere Varianten. Jede Endungsvariante zunächst mit einer kleinen Datei über die Registry prüfen. Für jeden Prozessor mindestens einen spezifischen Extraktionsfall vorsehen.

| Stufe | Formate | Synthetischer Inhalt und Prüfpunkt |
| --- | --- | --- |
| P1 | TXT, MD, MARKDOWN, MDOWN, MKD | Supportnotiz mit Namen, Umlauten, E-Mail im Codeblock, LF/CRLF, sehr langen Zeilen und Treffern an Abschnittsgrenzen |
| P1 | CSV, XLSX, XLS, ODS | Gehaltsliste mit IBAN, Steuer-ID und führenden Nullen. CSV mit Komma, Semikolon, Tab, Anführungszeichen, UTF-8-BOM und Windows-1252. Mehrere Blätter, Leerzellen und gespeicherte Formelwerte separat prüfen |
| P1 | DOCX, ODT, RTF, PDF mit Text | Bewerbung, Vertrag und Arztbrief. Absätze, Tabellen, DOCX-Kopf- und Fußzeilen, Seitenwechsel, getrennte Textläufe und Sonderzeichen |
| P1 | PPTX, PPT | Schulungsfolien mit Kontakt im Textfeld und einer zweiten Adresse ausschließlich in den Sprechernotizen |
| P1 | HTML, HTM, JSON, YAML, YML | Webformular und API-Export. Sichtbarer Text, Listen und verschachtelte Werte. HTML-Kommentar und Skript mit eigenen Markern als verbotene Extrakte |
| P1 | PROPERTIES, INI, CFG, CONF, ENV | Supportkonfiguration mit Dokumentations-IP, Kontakt und erfundenem Passwort. Kommentare getrennt von Werten prüfen. `app.env` und die versteckte Datei `.env` gesondert testen |
| P1 | EML, MBOX, MSG | Antwortkette, HTML- und Textteil, Absender, Empfänger, mehrere Nachrichten, DOCX-Anhang und eingebettete Mail. Pro Fundort anderer Wert. Für MSG eine vollständig synthetische Outlook-Datei samt Erzeugungsnachweis bereitstellen |
| P1 | VCF, ICS, ICAL, IFB | Adressbuch und Termine mit Telefon, Organisator, Teilnehmern, Ort und gefalteten Zeilen. Auch Frei-/Gebucht-Meldung ohne Personenbezug |
| P1 | SQLITE, SQLITE3, DB | CRM mit mehreren Tabellen, Text, UTF-8-Text im BLOB, NULL und rein numerischem Feld. Zahlen allein werden bei der Extraktion ausgelassen |
| P1 | ZIP | Gemischter Export aus PDF, CSV, EML und weiterem ZIP. Lesbaren Teil trotz defektem Eintrag finden und Teilerfolg mit Grund melden |
| P1 | XML, TIF, LOG, fehlende oder falsche Endung | Auswahl mit und ohne Magic-Erkennung protokollieren. XML-Attribut und Elementtext zusätzlich direkt am XML-Prozessor testen. Logzeile auch als TXT zum Vergleich |
| P2 | Bild-PDF und gemischtes PDF | Eine Seite mit Text, eine Seite nur als Bild. Mit und ohne OCR vergleichen, inklusive Drehung, geringer Auflösung und Verwechslungen wie O/0 |
| P2 | JPG, JPEG, PNG, GIF, BMP, TIFF, WEBP | Gerenderte Testformulare und Screenshots mit Kontaktfeld, daneben ein leeres Formular. Bildverarbeitung mit kompatiblem multimodalem Modell getrennt von PDF-OCR messen |
| P2 | DOC, 7Z, TAR.GZ, verschlüsselte oder beschädigte Dokumente | Kontrollfälle für fehlende Unterstützung bzw. Fehler. Status und Fortsetzung beim nächsten lesbaren Dokument prüfen |

**Stand nach den P1-Formatprüfungen.** Die Registry erkennt `.xml` und `.tif` direkt. Die Bildanalyse bleibt modellabhängig. Logdateien ohne unterstützte Endung lassen sich über die optionale MIME-Erkennung als Klartext lesen. Das [P1-Paket](p1-coverage.md) prüft auch den Unterschied zwischen `app.env` und einer versteckten `.env`.

## P4 – Bildinhalte und versteckte Informationen

Die [P4-Testmatrix](p4/README.md) trennt Personen und individuelle Merkmale im Bild, medizinische Inhalte, sichtbare Kennungen, EXIF/IPTC/XMP, DICOM-Patientenfelder, Codes, Vorschaubilder und Pfadangaben. Alle 148 Varianten haben maschinenlesbare Sollwerte. Beim Vergleich die Abdeckung des Scanners und die Ergebnisse der separaten Referenzleser getrennt ausweisen.

## Welche Daten soll der Scanner finden?

Die Tabelle ordnet alle 34 kanonischen Typen einem Testkontext zu. Maßgeblich für Regex sind die [konfigurierten Muster](../pbd_toolkit/core/config_types.json). Fachliche Annotationen bleiben engineübergreifend gleich. Je Profil wird zusätzlich festgelegt, welche davon das Profil erkennen soll.

| Kontext | Typen | Positive Fälle und Gegenproben |
| --- | --- | --- |
| Kontakt und Netzwerk | `EMAIL`, `PHONE`, `IP_ADDRESS`, `POSTAL_CODE` | Subdomains, nationale und internationale Nummern, IPv4, PLZ mit Ortsbezug. Daneben fehlerhafte Adressen, Versionsnummern und fünfstellige Artikelnummern |
| Zahlungsverkehr | `IBAN`, `BIC`, `CREDIT_CARD`, `TAX_ID` | Deutsche und alphanumerische ausländische IBAN, Karten mit Leerzeichen oder Bindestrichen, Steuer-ID. Prüfziffer einzeln ändern, BIC mit und ohne Kontext |
| Identitäts- und Versicherungsnummern | `PENSION_ID`, `SSN`, `PASSPORT`, `NATIONAL_ID`, `MRN` | Rentenversicherung, Sozialversicherungsformate US/AT/CH, Pass, deutscher Ausweis, Patienten-ID. Gegenproben mit Seriennummern, fehlendem Präfix und falscher Länge |
| Hinweise im Text | `SIGNAL_WORD`, `PGP_KEY` | „Krankmeldung“ und reiner PGP-Anfangsmarker. Ein leeres Formular kann ein Signalwort enthalten, ohne eine Diagnose oder einen privaten Schlüssel zu enthalten |
| Stammdaten und Dokumente | `PERSON`, `ADDRESS`, `LOCATION`, `ORGANIZATION`, `DATE`, `ID_DOCUMENT`, `VEHICLE` | Fiktive Personalakte, Anschrift, Geburtsdatum, Ausweisbeschreibung und Fuhrparkzuordnung. Vergleich mit Monatsnamen, Ortsnamen als Nachnamen und neutralen Terminen |
| Medizin und Biometrie | `HEALTH`, `MEDICAL_CONDITION`, `MEDICATION`, `BIOMETRIC` | Fiktiver Befund, Krankheit, Verordnung und Beschreibung einer Fingerabdruckerfassung. Daneben allgemeine Fachtexte und leere Feldbezeichnungen |
| Besonders sensible Aussagen | `POLITICAL`, `RELIGIOUS`, `SEXUAL_ORIENTATION`, `ETHNIC_ORIGIN`, `CRIMINAL`, `SENSITIVE` | Ausschließlich explizite Angaben über erfundene Personen. Allgemeine Nachrichten ohne individuellen Bezug als Gegenprobe. Keine Zuschreibungen aus Namen ableiten |
| Finanzen und Zugang | `FINANCIAL`, `CREDENTIALS` | Gehaltsangabe und funktionsloser Testzugang in einem Supportticket. Daneben Listenpreis und Anleitung zum Passwortwechsel |

Die ersten vier Zeilen enthalten Regex-Ziele. Für die übrigen Typen je nach verfügbarer Zuordnung GLiNER, spaCy, Vektorsuche oder LLM getrennt auswerten. Ein Typ ohne passende Engine bleibt als Abdeckungslücke sichtbar. Bei AT-Sozialversicherungsnummern das konfigurierte Punktmuster und die landesübliche Schreibweise separat prüfen. Eine passende Zeichenfolge allein belegt keine fachliche Gültigkeit.

## Erzeugung und Bereitstellung

1. **Fälle definieren.** Unter `eval/` Fallvorlagen mit stabiler ID, Sprache, Fachkontext, synthetischen Werten und erwarteten Treffern versionieren. Nur erfundene Personen und Organisationen, reservierte Domains wie `example.test`, Dokumentationsnetze und ausdrücklich ausgewiesene Testnummern verwenden. Keine Produktivexporte, echten Schlüssel oder erreichbaren Zugangsdaten. Metadaten, Autoren, Dateipfade und eingebettete Inhalte mitprüfen.
2. **Dateien erzeugen.** Der [P0-Generator](../scripts/generate_testdata.py) arbeitet ohne Zufallsquelle. Für spätere Zufallsvarianten einen festen Seed vorsehen. Für P0 genügen Standardbibliothek, python-docx, openpyxl und ein PDF-Erzeuger mit Textschicht. Gleiche fachliche Werte gezielt in mehrere Formate schreiben. Erwartungswerte aus den Vorlagen ableiten und unabhängig prüfen, niemals aus Scannerergebnissen übernehmen.
3. **Eingaben trennen.** Nur die 25 P0-Dateien unter `Testdaten/synthetic_data_collection/` einchecken. Der Lauf `regex_smoke` liest den ganzen Ordner. Ein Limit von 25 markiert selbst einen Lauf über genau 25 Dateien als vorzeitig beendet. Größere Pakete und Fehlerfälle in eigenen Verzeichnissen erzeugen und dafür explizite Szenarien anlegen. Die aktuelle Variante `regex_full` schließt PPTX aus. Für vollständige Formatprüfungen den Ausschluss weglassen.
4. **Sollwerte bereitstellen.** Unter `eval/` außerhalb des Scanpfads das Dateiverzeichnis mit relativen Pfaden, Fall-ID, Profil, Sollstatus, Fundort, Typ, Wert und ggf. Fehlergrund pflegen. Daraus getrennt die Formate für [evaluate und eval-extraction](README.md) erzeugen. Extraktionspfade sind relativ zum Manifest. Textpositionen als Start inklusive und Ende exklusive im jeweiligen Referenztext speichern. Für Anhänge Fundort über eindeutige Textmarker prüfen. Keine Binärdatei-Offsets voraussetzen.
5. **Pakete ausliefern.** Kleines Paket direkt aus Git nutzen. Erweiterte Bestände als versionierte ZIP-Datei mit Eingabeordner, separatem Sollwertordner, Anleitung, Seed, Generatorversion und SHA-256-Prüfsummen bereitstellen. Für den Scan nur den entpackten Eingabeordner wählen. Berichte außerhalb ablegen. Bei variablen Binärmetadaten zusätzlich die extrahierten Inhalte vergleichen.
6. **Umfang skalieren.** Für Lasttests zunächst 1.000, danach 10.000 Dateien erzeugen. Verteilung nach Format, Größe und Trefferquote festhalten. Duplikate und Änderungen separat steuern. Vorherigen Lauf ohne Änderungen wiederholen, dann genau eine Datei ändern. Kaltstart, Cache und inkrementellen Scan getrennt messen.

Im [P0-Manifest](p0.json) ist der Dateipfad die Fall-ID. Profil und Sollstatus gelten für das gesamte Paket. Der DOCX-Fall enthält die aufeinanderfolgenden Absätze „Ende“ und „Anfang“. Der verbotene Text `EndeAnfang` zeigt, ob der Prozessor die Absatzgrenze entfernt hat. Ein fehlender Fund bei vorhandenem E-Mail-Extrakt weist dagegen auf die Erkennung oder Filterung hin.

## Abnahme und Reihenfolge

| Schritt | Fertig, wenn … |
| --- | --- |
| P0 – Referenzbestand | Der Offline-Scan erfüllt alle 25 Dateierwartungen. Extraktions-Recall beträgt 1,0 bei null verbotenen Textstellen. Die bestehenden CI-Grenzen bleiben erfüllt. |
| P1 – Erkennungsqualität | Mindestens 150 deutsche und 100 englische Annotationen sowie mindestens zehn Beispiele je Typ mit eigener Qualitätsgrenze liegen vor. Schwere Negativfälle getrennt auswerten. Für eindeutige Negativfälle gilt null Fehlalarme. Für mehrdeutige Fälle Fehlalarme je 100 Dokumente und F1 je Typ vor Festlegung weiterer Grenzen berichten. |
| P1 – Vollständigkeit | Jede Formatgruppe hat einen dokumentierten Status. PDF, DOCX, ODT, ZIP, MSG und MBOX ergänzen das Extraktionsmanifest. Bei teilweise lesbaren Dateien sowohl den enthaltenen Treffer als auch den Grund für die Lücke prüfen. |
| P1 – Berichte | CLI und API liefern für dieselben Eingaben vergleichbare kanonische Treffer. JSON und CSV stichprobenartig abgleichen. Whitelist, Deduplizierung, Schweregrad und Maskierung mit festgelegten Sollwerten prüfen. Maskierte Ausgaben dürfen die ursprünglichen Testwerte nicht offenlegen. |
| P2 – Zusatzprofile und Last | Modelle, Versionen, OCR-Sprachen und Systemabhängigkeiten dokumentieren. Lokale Modelltests getrennt vom Offline-Test ausführen. Externe Dienste nur explizit aktiviert verwenden. Bei gleicher Hardware und gleichem Bestand Median mehrerer Läufe vergleichen und gemäß Qualitätsplan über 30 % Laufzeitregression melden und den Performance-Test fehlschlagen lassen. |
| [P3 – Dokumentbilder](p3/README.md) | Zwölf ImageGen-Motive jeweils mit und ohne eingetragene Daten in zwei Qualitätsstufen prüfen. Zeichenpositionen und Bildkoordinaten kontrollieren. OCR-Fehler, Regex-Treffer, Fehlalarme auf neutralen Bildern und Modellfehler getrennt ausweisen. |

Für Fehlerfälle die Statuswerte aus [test_scan_coverage.py](../tests/test_scan_coverage.py) verwenden. Eine vollständig gelesene Datei ohne Treffer von `no_text_found`, `partly_scanned`, `unsupported_type`, `failed`, `excluded` und `unchanged` unterscheiden. Bei Mailanhängen die Grenzen von 50 Anhängen, 50 MiB je Anhang und drei Verschachtelungsebenen jeweils an der Grenze und knapp darüber prüfen. Große Grenzfälle lokal erzeugen oder in pytest die Grenzen für kleine Beispiele herabsetzen.

Bei der Auswertung dieselbe Fallfamilie über alle Formate zusammenhalten. Eine Adresse in zehn Dateiformaten zählt als zehn Extraktionsprüfungen und als ein unabhängiges Sprachbeispiel. Neue Texte für Modellvergleiche getrennt von den Vorlagen zur Regeloptimierung halten.
