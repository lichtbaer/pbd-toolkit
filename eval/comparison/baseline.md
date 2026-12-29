# Regex comparison with HBDI historical

- Fork `268f61e147515278cabe578424f6c13699a1cc11`
- Reference `42360c40cd8f805f8ef7e11ec8858ab6e01a035b`
- Python 3.12.14 on Linux-6.18.64-x86_64-with-glibc2.41
- Shared dependencies beautifulsoup4 4.15.0, charset-normalizer 3.5.3, cryptography 51.0.1, lxml 6.2.1, pdfminer-six 20260107, python-docx 1.2.0, soupsieve 4.1.6
- Fork lock SHA-256 `a8a8db16c59e85b4cb12e70eb93f14435e132b12ac92c0ba98be6d7e2d3eda41`
- Corpus v1 SHA-256 `e77b99be36248a00e24622eeb20c9aaf6855558eb325c157716a86b58b5acd88`

This reference predates the openCode revision in #186. No measurement of current HBDI quality is implied. Both use the fork parser stack. The historical requirements specify beautifulsoup4 ~=4.14.2 and pdfminer.six ==20250506.

## Extraction and resource use

Exact document coverage excludes the deliberately broken file. Only inputs extracted correctly by every run enter scoring.

| Run | Exact / valid | Recall | Scored | Seconds | Worker peak MiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| hbdi-plain | 40 / 40 | 1.0000 | 40 | 0.575 | 41.2 |
| hbdi-whitelist | 40 / 40 | 1.0000 | 40 | 0.705 | 41.8 |
| fork-plain | 40 / 40 | 1.0000 | 40 | 2.508 | 94.5 |
| fork-whitelist | 40 / 40 | 1.0000 | 40 | 1.908 | 94.6 |

One observation per run including imports. Peak RSS excludes child processes such as the fork regex worker. Timing is descriptive only.

## Detection

| Run | Type | TP | FP | FN | Precision | Recall | F1 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| hbdi-plain | EMAIL | 12 | 0 | 12 | 1.0000 | 0.5000 | 0.6667 |
| hbdi-plain | IBAN | 4 | 4 | 4 | 0.5000 | 0.5000 | 0.5000 |
| hbdi-plain | IP_ADDRESS | 8 | 4 | 12 | 0.6667 | 0.4000 | 0.5000 |
| hbdi-plain | micro | 24 | 8 | 28 | 0.7500 | 0.4615 | 0.5714 |
| hbdi-plain | macro | – | – | – | 0.7222 | 0.4667 | 0.5556 |
| hbdi-whitelist | EMAIL | 8 | 0 | 8 | 1.0000 | 0.5000 | 0.6667 |
| hbdi-whitelist | IBAN | 4 | 4 | 4 | 0.5000 | 0.5000 | 0.5000 |
| hbdi-whitelist | IP_ADDRESS | 8 | 4 | 12 | 0.6667 | 0.4000 | 0.5000 |
| hbdi-whitelist | micro | 20 | 8 | 24 | 0.7143 | 0.4545 | 0.5556 |
| hbdi-whitelist | macro | – | – | – | 0.7222 | 0.4667 | 0.5556 |
| fork-plain | EMAIL | 24 | 0 | 0 | 1.0000 | 1.0000 | 1.0000 |
| fork-plain | IBAN | 8 | 0 | 0 | 1.0000 | 1.0000 | 1.0000 |
| fork-plain | IP_ADDRESS | 16 | 4 | 4 | 0.8000 | 0.8000 | 0.8000 |
| fork-plain | micro | 48 | 4 | 4 | 0.9231 | 0.9231 | 0.9231 |
| fork-plain | macro | – | – | – | 0.9333 | 0.9333 | 0.9333 |
| fork-whitelist | EMAIL | 16 | 0 | 0 | 1.0000 | 1.0000 | 1.0000 |
| fork-whitelist | IBAN | 8 | 0 | 0 | 1.0000 | 1.0000 | 1.0000 |
| fork-whitelist | IP_ADDRESS | 16 | 4 | 4 | 0.8000 | 0.8000 | 0.8000 |
| fork-whitelist | micro | 40 | 4 | 4 | 0.9091 | 0.9091 | 0.9091 |
| fork-whitelist | macro | – | – | – | 0.9333 | 0.9333 | 0.9333 |

## Settings and exceptions

### hbdi-plain

- Bundled regex rules SHA-256 `e49f72ef39a195257356128cad83d053929f3f827bc9ff0973f5ea37acc7f4ef`
- Whitelist off
- Extraction exceptions and skips broken.docx (failed)
- Out-of-scope labels none

### hbdi-whitelist

- Bundled regex rules SHA-256 `e49f72ef39a195257356128cad83d053929f3f827bc9ff0973f5ea37acc7f4ef`
- Whitelist allow@example.test
- Extraction exceptions and skips broken.docx (failed)
- Out-of-scope labels none

### fork-plain

- Bundled regex rules SHA-256 `fa22d3bd9c4abbf94b86439f46fcdbcb3d82bf26a7e1d1651375613130a6a948`
- Whitelist off
- Extraction exceptions and skips broken.docx (failed)
- Out-of-scope labels none

### fork-whitelist

- Bundled regex rules SHA-256 `fa22d3bd9c4abbf94b86439f46fcdbcb3d82bf26a7e1d1651375613130a6a948`
- Whitelist allow@example.test
- Extraction exceptions and skips broken.docx (failed)
- Out-of-scope labels none

Exact type and code-point spans are matched once per file. Macro scores average the types with gold occurrences. Only ten distinct synthetic texts are rendered in four formats. They do not form independent population samples.

NER — Not evaluated. Equivalent offline GLiNER weights and settings were not established.

## Installed environment

PyYAML 6.0.5, Pygments 2.21.0, RTFDE 0.1.2.2, annotated-doc 0.0.7, annotated-types 0.8.0, beautifulsoup4 4.15.0, certifi 2026.11.20, cffi 2.1.1, charset-normalizer 3.5.3, colorclass 2.2.2, compressed-rtf 1.0.7, cryptography 51.0.1, defusedxml 0.7.1, easygui 0.98.3, ebcdic 2.0.1, et_xmlfile 2.0.0, extract-msg 0.60.1, idna 3.22, lark 1.3.1, lxml 6.2.1, markdown-it-py 4.4.0, mdurl 0.1.2, msoffcrypto-tool 6.1.2, odfpy 1.4.1, olefile 0.47, oletools 0.60.2, openpyxl 3.1.5, pcodedmp 1.2.6, pdfminer.six 20260107, pillow 13.0.0, pycparser 3.12, pydantic 2.14.4, pydantic_core 2.50.5, pyparsing 3.3.4, python-docx 1.2.0, python-pptx 1.0.2, red-black-tree-mod 1.22, requests 2.34.2, rich 15.0.0, shellingham 1.5.4, soupsieve 4.1.6, striprtf 0.0.35, tinycss2 1.5.1, tqdm 4.70.2, typer 0.29.5, typing-inspection 0.4.5, typing_extensions 4.16.0, tzlocal 5.4.5, urllib3 2.8.1, webencodings 0.6.1, xlrd 2.0.2, xlsxwriter 3.3.7
