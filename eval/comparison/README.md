# Offline-Vergleich der Regex-Erkennung

[Messbericht](baseline.md) · [Einzelergebnisse](observations.jsonl) · [Sollwerte und SHA-256](v1.json)

Der Referenzlauf vom 29.12.2026 vergleicht den [Fork nach #200](https://github.com/lichtbaer/pbd-toolkit/commit/268f61e147515278cabe578424f6c13699a1cc11)
mit einem [historischen HBDI-Stand vom 25.11.2025](https://github.com/lichtbaer/pbd-toolkit/tree/42360c40cd8f805f8ef7e11ec8858ab6e01a035b)
aus derselben Git-Historie. Für die neuere [openCode-Revision aus #186](https://gitlab.opencode.de/hbdi/pbd-toolkit/-/commit/2ba99fee38af244575df91262ef79912efe0452c)
liegt noch keine Messung vor. Die folgenden Werte gelten nur für diese beiden getesteten Revisionen und zehn unterschiedliche Fachbeispiele.

| Revision | Whitelist | Richtige Treffer | Fehlalarme | Auslassungen | Mikro-F1 |
| --- | --- | ---: | ---: | ---: | ---: |
| HBDI 2025 | aus | 24 | 8 | 28 | 0,5714 |
| HBDI 2025 | an | 20 | 8 | 24 | 0,5556 |
| Fork | aus | 48 | 4 | 4 | 0,9231 |
| Fork | an | 40 | 4 | 4 | 0,9091 |

Beide Revisionen lasen alle 40 gültigen Dateien vollständig und erkannten die absichtlich beschädigte DOCX-Datei als Fehler. Vier Dateiformate wiederholen dieselben zehn Texte. Daraus lässt sich keine allgemeine Rangfolge der Erkennungsqualität ableiten.

## Lauf wiederholen

Voraussetzungen sind ein vollständiger lokaler Git-Klon, CPython 3.12 unter Linux oder macOS und die Abhängigkeiten aus dem eingefrorenen Lockfile. Im Projektstamm für die Referenz eine separate Basisumgebung ohne Extras anlegen. Die einmalige Vorbereitung setzt einen gefüllten uv-Cache oder einen Paketabruf voraus.

```bash
pin=268f61e147515278cabe578424f6c13699a1cc11
mkdir -p dist/comparison-env
git show "$pin:pyproject.toml" > dist/comparison-env/pyproject.toml
git show "$pin:uv.lock" > dist/comparison-env/uv.lock
uv sync --project dist/comparison-env --python 3.12 --frozen --no-install-project
```

Der folgende Lauf funktioniert ohne Netzwerk, Zugangsdaten, Modellgewichte oder eine laufende API. Für jeden Lauf einen neuen Ausgabeordner verwenden.

```bash
dist/comparison-env/.venv/bin/python -m scripts.comparison --historical --output dist/reference
diff -u eval/comparison/observations.jsonl dist/reference/observations.jsonl
```

- `report.md` zeigt Extraktion, Erkennung nach Typ, Laufzeit, Speicher, Ausfälle, Softwarestände und Regeln.
- `report.json` enthält zusätzlich die Prüfsummen jeder Datei, alle Einzelergebnisse, ausgeschlossene Typen und die effektive Konfiguration.
- `observations.jsonl` enthält je Lauf und Datei eine sortierte Zeile ohne Zeitmessungen. Die Tripel geben Typ, Start und exklusives Ende in Unicode-Codepunkten an. Ein Vergleich zeigt auch Fehler, die sich in der Summe aufheben.

Für Änderungen an den Regeln, etwa [#188](https://github.com/lichtbaer/pbd-toolkit/issues/188), den zu prüfenden Commit angeben. Bei geändertem Lockfile die passende Umgebung separat einrichten und abweichende Abhängigkeiten im Vergleich kennzeichnen.

```bash
dist/comparison-env/.venv/bin/python -m scripts.comparison --historical \
  --fork "$(git rev-parse HEAD)" --output dist/candidate
diff -u dist/reference/observations.jsonl dist/candidate/observations.jsonl
```

Der Runner exportiert nur lokale Git-Objekte in temporäre Verzeichnisse. Änderungen im Arbeitsbaum gehören nicht zur Messung des Scanners. Nur vertrauenswürdige Commits verwenden, denn die Adapter führen deren Python-Code aus. Prüfsummen werden bei der Erzeugung und nach jedem Lauf kontrolliert. Beide Programme erhalten dieselben Dateien, aber keine Sollwerte.

## Was wird gemessen?

1. **Extraktion.** Pro Text entstehen TXT, HTML, DOCX und PDF. In HTML und DOCX ist die erste Mailadresse über unterschiedlich formatierte Abschnitte verteilt. Nur führender und abschließender Leerraum wird beim Vergleich entfernt. Die Extraktionsrate zählt exakt wiederhergestellte gültige Texte geteilt durch alle gültigen Dateien. Die defekte Datei ist eine eigene Kontrolle. Fehler, unvollständige Texte, Abweichungen und übersprungene Dateien erscheinen im Bericht. Die Erkennung wird für die gemeinsame Menge der in allen vier Läufen korrekt extrahierten Dateien ausgewertet.
2. **Erkennung.** Verglichen werden E-Mail, IBAN und IPv4. Die historischen Typen `REGEX_EMAIL`, `REGEX_IBAN` und `REGEX_IPV4` entsprechen `EMAIL`, `IBAN` und `IP_ADDRESS`. Weitere Labels werden separat gezählt. Pro Datei kann jede Vorhersage genau eine Annotation desselben Typs mit identischen Grenzen erfüllen. Wiederholungen und überlappende Typen bleiben getrennt. Bei Mikro-Werten werden alle Vorkommen gemeinsam gezählt. Makro-Werte mitteln die Einzelwerte aller Typen mit Sollvorkommen. Bei leerem Nenner ist der Einzelwert null.
3. **Whitelist.** In jedem Format entfernt die aktive Liste zwei Vorkommen von `allow@example.test` aus den Sollwerten. Der Detektor muss sie selbst unterdrücken. Die historische CLI prüft Teilzeichenketten, der Fork prüft den vollständigen Wert. Die Beispiele enthalten keine weiteren Werte mit dieser Teilzeichenkette. Das mittlere Vorkommen `probe@example.test` muss erhalten bleiben.
4. **Ressourcen.** Jeder Lauf erhält einen frischen Interpreter auf derselben Maschine. Die Laufzeit umfasst Adapter- und Scannerimporte, Extraktion und Erkennung einschließlich der Ausgabe der historischen CLI. Das Extrahieren der Git-Objekte und die Erzeugung des Korpus liegen außerhalb der Messung. Der Spitzenwert umfasst den jeweiligen Hauptprozess (Linux `VmHWM`, macOS `ru_maxrss`). Zusätzliche Prozesse wie der Regex-Worker des Forks sind ausgenommen. Der Referenzlauf lief auf einer geteilten Linux-Maschine mit vier CPU-Kernen als Kontingent und 16 GiB Speicherlimit. Einzelmessungen erlauben keine Aussage über Geschwindigkeit oder Gesamtbedarf im Produktivbetrieb.

Die historische CLI läuft mit `--regex` und ihren eigenen Regeln. Der Adapter erfasst die Eingabe und das Ergebnis beim Aufruf von `PiiMatchContainer.add_matches_regex`, weil der CSV-Export keine Offsets enthält. Bei einem fehlenden Treffer liest er den Text im aufrufenden Scan-Code aus. Ein unerwartetes Aufrufmuster bricht die Messung ab. Der dort obligatorische GLiNER-Import erhält einen inaktiven Platzhalter. Der Fork nutzt die echten Dateiprozessoren, die gebündelte Regex-Engine, Prüfziffern- und Kontextprüfung und deaktiviert die Deduplizierung.

Beide Prozesse verwenden denselben Parser-Stand aus dem Fork-Lockfile. Die [historischen Installationsvorgaben](https://github.com/lichtbaer/pbd-toolkit/blob/42360c40cd8f805f8ef7e11ec8858ab6e01a035b/requirements.txt) weichen bei Beautiful Soup und pdfminer.six ab. Dieser kontrollierte Vergleich bildet deshalb keine historische Standardinstallation nach. Ohne identische geprüfte Offline-Gewichte, Labeldefinitionen und Schwellenwerte bleibt GLiNER unbewertet. Zusätzliche Formate und Modelle werden in den [separaten Evaluierungen](../README.md) untersucht.

## Befunde und nächste Prüfung

- Im Fall `repeat` meldet die historische CLI nur den ersten von drei Treffern. Steht der erste auf der Whitelist, liefert sie keinen. Ein möglicher kleiner Verbesserungsschritt ist die Iteration über alle nicht überlappenden Treffer mit anschließender Prüfung jedes einzelnen Treffers. Auch eine Prüfziffernprüfung für die absichtlich ungültige IBAN aus `invalid` ist prüfenswert.
- Bei beiden Revisionen löst die Versionsnummer in `version` einen IP-Fehlalarm aus. In `overlap` findet die Engine die E-Mail-Adresse, aber die zugleich annotierte IPv4-Adresse im lokalen Teil fehlt. Eine fachliche Entscheidung zur Behandlung eingebetteter Entitäten muss vor einer Änderung der Sollwerte dokumentiert werden.
- CI prüft die Messlogik und den Mehrfachtrefferfall. Neue Qualitäts- oder Laufzeitgrenzen sind erst nach Prüfung der Referenzwerte sinnvoll. Es werden keine Daten oder Ergebnisse an das Ursprungsprojekt übertragen.

Für den noch ausstehenden openCode-Lauf unterstützt der Runner experimentell einen lokalen Klon mit dem exakt gepinnten Commit. Der Netzwerkproxy der Messumgebung verweigerte den Zugriff. Quellstruktur, Typen und CLI-Aufrufe müssen an dieser Revision noch geprüft werden. Der Runner bricht bei fehlender Revision oder nicht unterstützter Struktur ab und wechselt nie automatisch zum historischen Stand.

```bash
dist/comparison-env/.venv/bin/python -m scripts.comparison \
  --opencode /pfad/zum/hbdi-klon --output dist/opencode
```
