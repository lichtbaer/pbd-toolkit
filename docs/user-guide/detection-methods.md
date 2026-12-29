# PII Detection Methods

The pbD Toolkit supports multiple detection engines that can be used independently or in combination for comprehensive PII detection.

## Regular Expression-Based Detection

Regular expression (regex) pattern matching is a fast, rule-based approach for detecting structured PII.

### Usage

Enable regex detection:

```bash
pbd-toolkit scan /data --regex
```

### Supported Patterns

#### German Pension Insurance Numbers

**Pattern**: `REGEX_RVNR`

Detects German public pension insurance fund IDs (*Deutsche Rentenversicherungsnummern*).

Format:
- Two digits: Insurance provider (02-89)
- Two digits: Day of birth (01-31)
- Two digits: Month of birth (01-12)
- Three digits: Year of birth (last two digits + gender code)
- One letter: First letter of first name (A-Z)
- Three digits: Additional identifier

Example: `15070649C103`

#### IBAN (International Bank Account Numbers)

**Pattern**: `REGEX_IBAN`

Detects IBANs, optimized for German bank accounts.

Format:
- Two letters: Country code
- Two digits: Check digits
- Up to 30 alphanumeric characters (may include spaces)

Example: `DE11 2003 8978 4565 1232 00`

#### Email Addresses

**Pattern**: `REGEX_EMAIL`

Detects email addresses in common formats.

Format: `local-part@domain`

Example: `user@example.com`

**Note**: The pattern is simplified and may not match all valid RFC-compliant addresses, but covers the vast majority of real-world email addresses.

#### IPv4 Addresses

**Pattern**: `REGEX_IPV4`

Detects IPv4 addresses.

Format: Four octets (0-255) separated by dots

Example: `192.168.1.1`

#### Signal Words

**Pattern**: `REGEX_WORDS`

Detects German keywords commonly associated with personal data:
- Abmahnung (warning/cease and desist)
- Bewerbung (application)
- Zeugnis (certificate/reference)
- Entwicklungsbericht (development report)
- Gutachten (expert opinion)
- Krankmeldung (sick note)

#### Private PGP Keys

**Pattern**: `REGEX_PGPPRV`

Detects private PGP keys.

Format: Begins with `BEGIN PGP PRIVATE KEY`

#### Phone Numbers

**Pattern**: `REGEX_PHONE`

Detects phone numbers in various formats:
- German mobile: `01761234567`, `+49 176 1234567`
- International: `+1 555 123 4567`, `+44 20 7946 0958`
- National formats: Various country-specific formats

**Note**: The pattern is broad and may match some non-phone numbers. Consider using a whitelist to filter known false positives.

#### Tax ID (Steuer-ID)

**Pattern**: `REGEX_TAX_ID`

Detects German tax identification numbers (*Steueridentifikationsnummer*).

Format: 11 digits

Example: `12345678901`

**Note**: This pattern matches any 11-digit number. In practice, tax IDs are often found near keywords like "Steuer-ID", "TIN", or "IdNr". Consider context checking for better accuracy.

#### BIC (Bank Identifier Code)

**Pattern**: `REGEX_BIC`

Detects BIC codes (also known as SWIFT codes) used for international bank transfers.

Format:
- 4 letters: Bank code
- 2 letters: Country code
- 2 alphanumeric: Location code
- Optional 3 alphanumeric: Branch code

Example: `DEUTDEFF` or `DEUTDEFF500`

#### Postal Codes (Germany)

**Pattern**: `REGEX_POSTAL_CODE`

Detects German postal codes (*Postleitzahlen*).

Format: 5 digits (00000-99999)

Example: `10115` (Berlin)

**Note**: This pattern matches any 5-digit number. Postal codes are most relevant when found in combination with street addresses or city names. Consider context checking for better accuracy.

#### Extended Signal Words

**Pattern**: `REGEX_SIGNAL_WORDS_EXTENDED`

Detects extended German keywords commonly associated with personal data across multiple categories:

**Medical**: Diagnose, Therapie, Medikament, Krankheit, Behandlung, Arzt, Klinik, Krankenhaus, Patient, Symptom, Operation, Rezept

**Financial**: Gehalt, Lohn, Einkommen, Vermögen, Schulden, Kredit, Darlehen, Kontostand, Überweisung, Rechnung, Mahnung

**Legal**: Klage, Anwalt, Gericht, Urteil, Vertrag, Vereinbarung, Einverständniserklärung, Datenschutzerklärung

**Application/Employment**: Lebenslauf, CV, Bewerbung, Referenz, Arbeitszeugnis, Qualifikation, Erfahrung, Kompetenz

This extends the original signal words pattern (`REGEX_WORDS`) with additional categories.

#### Credit Card Numbers

**Pattern**: `REGEX_CREDIT_CARD`

Detects credit card numbers with automatic validation using the Luhn algorithm.

**Supported card types**:
- Visa: Starts with 4, 13 or 16 digits
- Mastercard: Starts with 51-55, 16 digits
- American Express: Starts with 34 or 37, 15 digits
- Discover: Starts with 6011 or 65, 16 digits
- Diners Club: Starts with 3, 14 digits

**Validation**: All detected numbers are validated using the Luhn algorithm. Only numbers that pass the Luhn check are reported, significantly reducing false positives.

**Example**: `4111111111111111` (test number)

**Security Note**: Credit card numbers are highly sensitive data. Ensure proper handling and storage of any detected numbers.

#### Passport Numbers

**Pattern**: `REGEX_PASSPORT`

Detects passport numbers in common formats.

**Format**: 1-2 letters followed by 6-9 digits

**Example**: `A12345678`, `DE123456789`

**Note**: Format varies by country. This pattern covers common formats but may not match all passport number formats.

#### Personalausweis Number (Germany)

**Pattern**: `REGEX_PERSONALAUSWEIS`

Detects German ID card numbers (*Personalausweisnummer*).

**Format**: 9 characters (letters and numbers)
- First character is always a letter (C, F, G, H, J, K, L, M, N, P, R, T, V, W, X, Y, Z)
- Followed by 8 alphanumeric characters

**Example**: `C12345678`

#### Social Security Numbers (US)

**Pattern**: `REGEX_SSN_US`

Detects US Social Security Numbers.

**Format**: `XXX-XX-XXXX` or `XXXXXXXXX`
- Area number (first 3 digits): Cannot be 000, 666, or 900-999
- Group number (middle 2 digits): Cannot be 00
- Serial number (last 4 digits): Cannot be 0000

**Example**: `123-45-6789`

**Note**: This pattern includes basic validation but may still produce false positives. Use with caution.

#### Social Security Numbers (Austria)

**Pattern**: `REGEX_SSN_AT`

Detects Austrian Social Security Numbers (*Sozialversicherungsnummer*).

**Format**: `XXX.XX.XXXX` (3 digits, 2 digits, 4 digits)

**Example**: `123.45.6789`

#### AHV Number (Switzerland)

**Pattern**: `REGEX_SSN_CH`

Detects Swiss AHV numbers (*AHV-Nummer*).

**Format**: `756.XXXX.XXXX.XX`
- Always starts with 756 (Switzerland country code)
- Followed by 4 digits, 4 digits, and 2 digits

**Example**: `756.1234.5678.90`

#### Medical Record Numbers

**Pattern**: `REGEX_MRN`

Detects medical record numbers (MRN) or patient IDs.

**Format**: Looks for keywords "MRN", "Medical Record Number", or "Patient ID" followed by 6-12 alphanumeric characters

**Example**: `MRN: ABC123456`, `Patient ID: 1234567890`

**Note**: Format varies by institution. This pattern is context-aware and looks for common keywords.

### Configuration

Regex patterns are defined in `config_types.json`. Each pattern includes:
- `label`: Internal identifier
- `value`: Display name in output
- `expression`: Regular expression pattern
- `validation`: Optional validation for this rule
- `regex_compiled_pos`: Optional legacy value ignored during detection

The earliest match wins. At the same start position, the first matching
expression in list order wins. See [authoring regex rules](../developer/config-reference.md#authoring-regex-rules).

### Advantages

- **Fast**: Pattern matching is very efficient
- **Deterministic**: Same input always produces same results
- **Low resource usage**: No model loading required
- **Customizable**: Easy to add new patterns

### Limitations

- **False positives**: May match non-PII that looks similar
- **Language-specific**: Some patterns are optimized for German data
- **Structured data only**: Works best with formatted data

## AI-Based Named Entity Recognition (NER)

AI-powered detection using multiple analytical engines. The toolkit supports several detection engines that can be used individually or in combination.

### Usage

Enable NER detection:

```bash
pbd-toolkit scan /data --ner
```

**Note**: Requires the GLiNER model to be downloaded (see [Installation](../getting-started/installation.md)).

### Supported Entity Types

#### Person Names

**Label**: `NER_PERSON`

Detects names of individuals.

Example: "Max Mustermann", "Dr. Jane Smith"

#### Locations

**Label**: `NER_LOCATION`

Detects geographical locations (cities, countries, addresses).

Example: "Berlin", "United States", "123 Main Street"

#### Health Data (Experimental)

**Label**: `NER_HEALTH`

Detects health-related information.

**Warning**: This is experimental and may have poor quality results.

#### Passwords (Experimental)

**Label**: `NER_PASSWORD`

Detects potential passwords.

**Warning**: This is experimental and may have poor quality results. Use with caution.

#### Biometric Data

**Label**: `NER_BIOMETRIC`

Detects biometric information such as:
- Fingerprints
- Facial recognition data
- Iris scans
- DNA information

**Relevance**: Very high - Biometric data is considered special category data under GDPR Article 9.

**Warning**: This is a new feature and detection quality may vary. Results should be reviewed carefully.

#### Political Affiliation

**Label**: `NER_POLITICAL`

Detects political affiliations, party memberships, and political opinions.

**Relevance**: Very high - Political opinions are considered special category data under GDPR Article 9.

**Warning**: This is a new feature and detection quality may vary. Results should be reviewed carefully.

#### Religious Belief

**Label**: `NER_RELIGIOUS`

Detects religious affiliations and beliefs.

**Relevance**: Very high - Religious beliefs are considered special category data under GDPR Article 9.

**Warning**: This is a new feature and detection quality may vary. Results should be reviewed carefully.

#### Sexual Orientation

**Label**: `NER_SEXUAL_ORIENTATION`

Detects mentions of sexual orientation.

**Relevance**: Very high - Sexual orientation is considered special category data under GDPR Article 9.

**Warning**: This is a sensitive category. Detection quality may vary. Results should be reviewed carefully. High false positive rates could cause issues.

#### Ethnic Origin

**Label**: `NER_ETHNIC_ORIGIN`

Detects ethnic or racial information.

**Relevance**: Very high - Ethnic origin is considered special category data under GDPR Article 9.

**Warning**: This is a sensitive category. Detection quality may vary. Results should be reviewed carefully.

#### Criminal Convictions

**Label**: `NER_CRIMINAL_CONVICTION`

Detects mentions of criminal convictions or criminal records.

**Relevance**: Very high - Criminal conviction data is considered special category data under GDPR Article 10.

**Warning**: This is a sensitive category. Detection quality may vary. Results should be reviewed carefully.

#### Financial Information

**Label**: `NER_FINANCIAL`

Detects detailed financial information beyond simple monetary amounts.

**Relevance**: High - Financial data is highly sensitive.

**Examples**: Bank account details, income information, financial records, investment information, debt information.

**Note**: More specific than generic "money" amounts. Focuses on financial context and detailed financial data.

#### Medical Conditions

**Label**: `NER_MEDICAL_CONDITION`

Detects medical conditions, diagnoses, and health status information.

**Relevance**: Very high - Medical conditions are considered special category data under GDPR Article 9.

**Examples**: Diagnoses, symptoms, medical history, health status.

**Note**: More specific than generic "health data". Focuses on medical conditions and diagnoses.

#### Medication

**Label**: `NER_MEDICATION`

Detects medication names, prescriptions, and pharmaceutical information.

**Relevance**: Very high - Medication information is considered health data under GDPR Article 9.

**Examples**: Medication names, prescription information, dosage information, pharmaceutical products.

### Confidence Scores

NER detection provides confidence scores (0.0 to 1.0) indicating how certain the model is about each detection. The default threshold is 0.5, meaning only detections with confidence ≥ 0.5 are reported.

Adjust threshold in `config_types.json`:

```json
{
  "settings": {
    "ner_threshold": 0.5
  }
}
```

### Configuration

NER labels are defined in `config_types.json`. Each label includes:
- `label`: Internal identifier
- `value`: Display name in output
- `term`: Term used by the GLiNER model

### Advantages

- **Context-aware**: Understands context, not just patterns
- **Flexible**: Can detect unstructured PII
- **Confidence scores**: Provides reliability indicators
- **Language-agnostic**: Works with multiple languages

### Limitations

- **Slower**: Model inference takes time
- **Resource-intensive**: Requires significant memory and CPU/GPU
- **Model dependency**: Requires model download (~500MB)
- **False positives/negatives**: AI models are not perfect
- **Experimental features**: Some entity types have poor quality

## Additional Detection Engines

### spaCy NER Engine

German-specific Named Entity Recognition using spaCy models optimized for German text.

**Usage**:

```bash
pbd-toolkit scan /data --spacy-ner --spacy-model de_core_news_lg
```

**Available Models**:
- `de_core_news_sm` - Small model (fast, lower accuracy)
- `de_core_news_md` - Medium model (balanced)
- `de_core_news_lg` - Large model (slower, higher accuracy, default)

**Installation**:

```bash
pip install spacy
python -m spacy download de_core_news_lg
```

**Advantages**:
- Optimized for German text
- Fast inference
- Local execution (no API calls)
- Good accuracy for German names and locations

**Limitations**:
- German-focused (may not work well for other languages)
- Requires model download (~500MB for large model)

### Ollama LLM Engine

Local LLM-based detection using Ollama. Runs completely offline.

**Usage**:

```bash
pbd-toolkit scan /data --ollama --ollama-model llama3.2
```

**Configuration**:
- `--ollama-url`: Ollama API base URL (default: `http://localhost:11434`)
- `--ollama-model`: Model to use (default: `llama3.2`)
- **Dimensions**: Configured in `config_types.json` under `ollama-ner`. Each entry defines a `term` (name) and `description` (guidance for the model).

**Installation**:

1. Install Ollama: https://ollama.ai
2. Download a model:
   ```bash
   ollama pull llama3.2
   ollama pull mistral
   ```

**Features**:
- Completely local (no data leaves your system)
- No API costs
- Supports various models
- Good for complex PII detection
- **Robustness**: Includes automatic retries and adaptive rate limiting to prevent server overload

**Limitations**:
- Requires Ollama server running
- Slower than specialized NER models
- Requires significant local resources

### PydanticAI Unified LLM Engine

Unified LLM-based detection using PydanticAI. Replaces the old OpenAI-Compatible and Multimodal engines with a single, type-safe solution.

**Usage**:

```bash
# With Ollama (local, offline)
pbd-toolkit scan /data --pydantic-ai --pydantic-ai-provider ollama --pydantic-ai-model llama3.2

# With OpenAI
pbd-toolkit scan /data --pydantic-ai --pydantic-ai-provider openai \
    --pydantic-ai-api-key YOUR_KEY --pydantic-ai-model gpt-3.5-turbo

# With Anthropic Claude
pbd-toolkit scan /data --pydantic-ai --pydantic-ai-provider anthropic \
    --pydantic-ai-api-key YOUR_KEY

# Multimodal image detection (OpenAI-compatible endpoint)
# Use --multimodal (images) and a vision-capable model on an OpenAI-compatible server (OpenAI, vLLM, LocalAI).
pbd-toolkit scan /data/images --multimodal \
    --multimodal-api-key YOUR_KEY \
    --multimodal-api-base https://api.openai.com/v1 \
    --multimodal-model gpt-4o-mini
```

**Recommended local combo (uncomplicated)**:

```bash
# Text PII: Ollama (local)
# Image PII: vLLM or LocalAI (OpenAI-compatible, local)
pbd-toolkit scan /data \
  --pydantic-ai --pydantic-ai-provider ollama --pydantic-ai-model llama3.2 \
  --multimodal --multimodal-api-base http://localhost:8000/v1 --multimodal-model microsoft/llava-1.6-vicuna-7b
```

**Configuration**:
- `--pydantic-ai-provider`: Provider (`ollama`, `openai`, `anthropic`) - default: `openai`
- `--pydantic-ai-model`: Model name (auto-determined if not specified)
- `--pydantic-ai-api-key`: API key (or use `OPENAI_API_KEY`, `ANTHROPIC_API_KEY` env vars)
- `--pydantic-ai-base-url`: Custom base URL (e.g., for local Ollama: `http://localhost:11434`)

**Supported Image Formats** (multimodal):
- JPEG (.jpg, .jpeg)
- PNG (.png)
- GIF (.gif)
- BMP (.bmp)
- TIFF (.tiff, .tif)
- WebP (.webp)

**What It Detects**:
- All PII types (names, emails, phones, addresses, IDs, etc.)
- In text files and images
- Structured, type-safe outputs

**Advantages**:
- Type-safe structured outputs with Pydantic validation
- Unified interface for all LLM providers
- Supports local (Ollama) and cloud (OpenAI, Anthropic) providers
- Multimodal image detection support
- Adaptive rate limiting
- Better error handling and retry logic

**Limitations**:
- Cloud providers require API key and internet connection
- API costs apply for cloud providers
- Slower than specialized NER models
- Local Ollama requires significant resources

### Multimodal Image Detection (OpenAI-compatible)

The `--multimodal` option performs **real image analysis** by sending the image to an OpenAI-compatible API using `POST /chat/completions` with an `image_url` payload.

**Works with**:
- OpenAI
- vLLM (OpenAI-compatible server)
- LocalAI (OpenAI-compatible server)

**Note about Ollama**:
Ollama is supported for **text** detection. For **image** detection, use a local OpenAI-compatible server (vLLM/LocalAI).

**Requirements**:
- `requests` installed (included in `requirements.txt`)
- A vision-capable model configured on your endpoint

**Limitations**:
- Requires API access (OpenAI, vLLM, or LocalAI)
- Slower than text-based detection
- API costs may apply (depending on provider)
- Images are sent to external service (unless using local models)
- Requires significant API timeout for large images

**Privacy Considerations**:
- Images are sent to external APIs unless using local models
- For sensitive data, use local models (vLLM/LocalAI)
- See [Open-Source Models Guide](open-source-models.md) for local setup

**Example Use Cases**:
- Scanning screenshots for PII
- Analyzing scanned documents
- Detecting PII in photos of documents
- Finding sensitive information in image files

### Vector Search Engine

Semantic similarity-based PII detection using sentence-transformers embeddings. The engine embeds each text chunk and compares it against a library of pre-defined PII exemplar texts – one set per category. If the cosine similarity exceeds the configured threshold, the chunk is flagged.

**Usage**:

```bash
# Standalone – fully local, no API needed
pbd-toolkit scan /data --vector-search

# Adjust sensitivity (lower threshold = more recall, more false positives)
pbd-toolkit scan /data --vector-search --vector-threshold 0.65

# Better German/multilingual coverage
pbd-toolkit scan /data --vector-search \
    --vector-model paraphrase-multilingual-MiniLM-L12-v2

# Save FAISS index for later cross-document analysis
pbd-toolkit scan /data --vector-search --vector-save-index ./output/my_index
```

**Triage mode** – use vector search as a cheap pre-filter in front of expensive LLM engines:

```bash
# Chunks without a PII signal are skipped before being sent to the LLM
# This can reduce LLM API calls by 70-90% on typical document collections
pbd-toolkit scan /data \
    --vector-search --vector-triage \
    --pydantic-ai --pydantic-ai-provider ollama --pydantic-ai-model llama3.2
```

**Installation**:

```bash
pip install "pbd-toolkit[vector]"
```

**Configuration**:

| Flag | Default | Description |
|---|---|---|
| `--vector-search` | – | Enable vector-based detection |
| `--vector-triage` | – | Use as pre-filter for other engines |
| `--vector-model` | `all-MiniLM-L6-v2` | Sentence-transformers model |
| `--vector-threshold` | `0.75` | Cosine similarity cut-off (0.0–1.0) |
| `--vector-save-index` | – | Path prefix to save FAISS index after scan |
| `--vector-load-index` | – | Path prefix to load a pre-built FAISS index |
| `--vector-custom-exemplars` | – | Path to a YAML or JSON file with custom exemplar texts |

**Detected PII categories** (13 built-in):

| Category | Examples detected |
|---|---|
| `VECTOR_PERSON` | Full names, titles, age references |
| `VECTOR_ADDRESS` | Street addresses, postal codes, cities |
| `VECTOR_EMAIL` | Email addresses |
| `VECTOR_PHONE` | Phone and fax numbers |
| `VECTOR_ID_DOCUMENT` | ID cards, passports, driver's licenses |
| `VECTOR_SSN` | Social security numbers (DE/AT/CH/US) |
| `VECTOR_FINANCIAL` | IBANs, bank accounts, BIC codes |
| `VECTOR_CREDITCARD` | Credit card numbers, CVVs |
| `VECTOR_HEALTH` | Diagnoses, prescriptions, insurance IDs |
| `VECTOR_BIOMETRIC` | Fingerprints, face recognition, iris scans |
| `VECTOR_LOCATION` | GPS coordinates, location tracking data |
| `VECTOR_VEHICLE` | License plates, VINs |
| `VECTOR_CREDENTIALS` | Usernames/passwords, API tokens, SSH keys |

**Custom exemplars**:

Domain-specific PII categories can be added or extended with a YAML or JSON exemplar file:

```bash
pbd-toolkit scan /data --vector-search --vector-custom-exemplars ./my_exemplars.yaml
```

**YAML format** (`my_exemplars.yaml`):

```yaml
VECTOR_PATIENT_ID:
  - "Patienten-ID: 12345"
  - "Patient identifier P-98765"
  - "Krankenversicherungsnummer 123456789"

VECTOR_EMPLOYEE_ID:
  - "Mitarbeiternummer: MA-4711"
  - "Employee badge number 00815"
```

**JSON format** (`my_exemplars.json`):

```json
{
  "VECTOR_PATIENT_ID": [
    "Patienten-ID: 12345",
    "Patient identifier P-98765"
  ]
}
```

- Each key becomes a detection category label (appears in output as `entity_type`)
- Each value is a list of exemplar strings – ideally 3–10 representative phrases per category
- Custom categories are merged with the 13 built-in categories; both are active during the scan
- To **replace** a built-in category, use the same key (e.g. `VECTOR_HEALTH`) with your own exemplars

**Privacy considerations**:
- Default model (`all-MiniLM-L6-v2`) runs **completely locally** – no network calls
- For better multilingual (DE/EN) accuracy: `paraphrase-multilingual-MiniLM-L12-v2` (also local)
- FAISS index stores embeddings (vectors) and chunk metadata on disk – no raw text is sent anywhere
- Using OpenAI embeddings (`--vector-model text-embedding-ada-002`) would require a network call

**Advantages**:
- **Semantic understanding**: Catches implicit PII (e.g. "Patientendaten aktualisiert" → `VECTOR_HEALTH`)
- **Language-agnostic**: Works across German, English, and mixed content
- **No LLM needed**: Fast local inference with sentence-transformers
- **Triage mode**: Cuts LLM costs significantly on large collections

**Limitations**:
- **Chunk-level precision**: Returns the whole chunk as finding, not an exact span (unlike regex/NER)
- **Threshold sensitivity**: Requires tuning for each corpus – start with `0.75` and adjust
- **Model download**: ~80 MB for the default model (cached after first use)
- **False positives**: Semantically similar non-PII text may exceed the threshold

## Combined Usage

Use multiple engines together for comprehensive detection:

```bash
# Basic combination
pbd-toolkit scan /data --regex --ner

# All local engines
pbd-toolkit scan /data \
    --regex \
    --ner \
    --spacy-ner --spacy-model de_core_news_lg \
    --vector-search

# Vector as triage + LLM for precise extraction
pbd-toolkit scan /data \
    --vector-search --vector-triage \
    --pydantic-ai --pydantic-ai-provider ollama --pydantic-ai-model llama3.2

# German-focused, structured + semantic
pbd-toolkit scan /data \
    --regex \
    --spacy-ner --spacy-model de_core_news_lg \
    --vector-search --vector-model paraphrase-multilingual-MiniLM-L12-v2

# With image detection
pbd-toolkit scan /data \
    --regex \
    --ner \
    --multimodal --multimodal-api-key YOUR_KEY
```

### When to Use Each Method

**Use Regex when**:
- You need fast processing
- You're looking for structured data (emails, IBANs, phone numbers)
- You have limited computational resources
- You need deterministic results

**Use NER (GLiNER/spaCy) when**:
- You need to detect unstructured PII (names, locations)
- You're analyzing natural language text
- You can tolerate longer processing times

**Use Vector Search when**:
- You need semantic detection (implicit PII, varied phrasing)
- You want to triage a large collection before sending to an LLM
- You want fully local detection without a heavy NER model
- You need multilingual coverage (DE + EN in same corpus)

**Use LLM (PydanticAI/Ollama) when**:
- You need the highest accuracy on unstructured text
- You want detailed entity extraction with context
- Cost and latency are acceptable

## Performance Comparison

| Engine | Speed | Memory | Accuracy (Structured) | Accuracy (Semantic) | Local | Cost |
|--------|-------|--------|----------------------|---------------------|-------|------|
| Regex | Very Fast | Low | High | None | Yes | Free |
| GLiNER | Slow | High | Medium | High | Yes | Free |
| spaCy | Medium | Medium | Medium | High (German) | Yes | Free |
| Vector Search | Fast | Low–Med | Low | High | Yes | Free |
| Ollama | Very Slow | Very High | Medium | Very High | Yes | Free |
| OpenAI (PydanticAI) | Slow | Low | High | Very High | No | Paid |
| Multimodal | Very Slow | Low | Medium | High (Images) | Optional | Paid/Free |

## Engine Selection Guide

**For German text analysis**:
- `--spacy-ner --spacy-model de_core_news_lg` for names/locations
- `--regex` for structured data
- `--vector-search --vector-model paraphrase-multilingual-MiniLM-L12-v2` for semantic coverage

**For maximum privacy**:
- `--ollama` or `--vector-search` – fully local, no data leaves your system

**For large collections with LLM budget**:
- `--vector-search --vector-triage --pydantic-ai` – vector pre-filters; only relevant chunks reach the LLM

**For speed**:
- `--regex` for fastest results
- Add `--vector-search` for semantic coverage without model-loading overhead

**For comprehensive coverage**:
- `--regex --ner --spacy-ner --vector-search`

## Best Practices

1. **Start with regex** for quick scans of structured data
2. **Add vector search** as a fast semantic layer without heavy dependencies
3. **Use vector triage** when running LLM engines on large collections to cut costs
4. **Use whitelist** to filter known false positives
5. **Adjust thresholds** – both `--vector-threshold` and `ner_threshold` in `config_types.json`
6. **Monitor performance** – NER and LLM engines are slow on large datasets
7. **Combine methods** for maximum coverage in critical scans
