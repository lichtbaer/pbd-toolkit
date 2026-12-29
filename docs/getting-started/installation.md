# Installation

## Prerequisites

- CPython 3.11, 3.12 or 3.13 on Linux x86-64
- pip (Python package manager)
- (Optional) Virtual environment (recommended)

## Basic Installation

### 1. Clone or Download the Repository

```bash
git clone <repository-url>
cd pbd-toolkit
```

To use a release instead of the source code, download the `.whl` file from the
[releases page](https://github.com/lichtbaer/pbd-toolkit/releases), create the virtual
environment below and run `pip install ./pbd_toolkit-<version>-py3-none-any.whl`. For
optional features, add the extras: `pip install "./pbd_toolkit-<version>-py3-none-any.whl[office,images]"`.

### 2. Create Virtual Environment (Recommended)

```bash
python3 -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate
```

### 3. Install Dependencies

```bash
pip install -r requirements.txt
```

**Note**: `requirements.txt` is intentionally minimal. For most real-world usage, install feature extras (see below).

## Python 3.13 compatibility

The checks below cover standard CPython on Linux x86-64. The local profile
verification used 3.13.5, glibc 2.41 and uv 0.8.17. CI builds one release wheel
from the source distribution and tests it in clean 3.12 and 3.13 environments
outside the checkout. Use the wheel from a release containing these changes.
The [Docker images](docker.md#build-variants) still use Python 3.12.

| Profile | Verification on 3.13 |
|---|---|
| Base wheel | German and English CLI scans with an IBAN and a synthetic MSG with attachments |
| CI extras (`dev,office,images,magic,llm,api`) and test group `p4` | Frozen install, unit and integration tests, typing, lint, regex quality and extraction checks including DOCX, PDF and MSG. LLM tests use doubles. |
| Installed `api,spacy` wheel | Authenticated API scan with a temporary SQLite database and a small German spaCy NER pipeline trained and reloaded locally |
| `ocr` | Local image-only PDF with English Tesseract and Poppler. Install the [native tools and language packs](#ocr-for-scanned-pdfs) separately. |
| `gliner,vector` | Local CPU inference with a synthetic BERT backbone, GLiNER, SentenceTransformers and separate FAISS index tests |

The local `--all-extras` install (without test group `p4`) passed `uv pip check`. Of 217 external
packages selected by the lock on this platform, 215 have compatible wheels.
`odfpy==1.4.1` and `red-black-tree-mod==1.22` require builds from source,
even for the base install. Prepare those wheels before an offline deployment.
The locked PyTorch 2.16 Linux x86-64 wheel requires glibc 2.28 or newer.
The GLiNER extra now requires GLiNER 0.2.31 and Transformers 5.27.1 at
minimum because the previous DeBERTa implementation used the removed
`torch.jit.script` API.

To repeat the optional checks from a checkout, use a separate environment.
Allow over 3 GB of downloads for the ML dependencies. The inference check
runs offline after installation and uses no pretrained weights.

```bash
export UV_PROJECT_ENVIRONMENT=.venv-ml
uv sync --frozen --python 3.13 --extra dev --extra gliner --extra vector
uv pip check --python .venv-ml/bin/python
.venv-ml/bin/python -I scripts/test_ml_install.py
.venv-ml/bin/python -m pytest -q tests/test_vector_features.py
unset UV_PROJECT_ENVIRONMENT
```

These are compatibility checks. They do not measure pretrained model quality
or verify GPU inference, external services, free-threaded Python, Windows,
macOS, ARM or Alpine Linux.

## Recommended Installation (feature extras)

This repository defines optional extras in `pyproject.toml` so you can install only what you need.

### Common presets

```bash
# Everything needed for development + most features (recommended for contributors)
pip install ".[dev,office,images,magic,llm,gliner,spacy]"

# Same with uv (pip-compatible interface)
uv pip install ".[dev,office,images,magic,llm,gliner,spacy]"

# Minimal runtime (regex + basic text/html/pdf support)
pip install -r requirements.txt
```

### Feature → extra mapping

- **GLiNER NER (`--ner`)**: `pip install ".[gliner]"`
- **spaCy NER (`--spacy-ner`)**: `pip install ".[spacy]"` (plus a model download, see below)
- **Unified LLM engine (`--pydantic-ai`)**: `pip install ".[llm]"`
- **Vector search engine (`--vector-search`)**: `pip install ".[vector]"`
- **Office/email/etc. processors (DOCX/XLSX/MSG/...)**: `pip install ".[office]"`
- **Image validation/processing**: `pip install ".[images]"`
- **Magic-number type detection (`--use-magic-detection`)**: `pip install ".[magic]"`
- **OCR for scanned PDFs**: `pip install ".[ocr]"` (plus system packages, see below)

## Optional Features Setup

### Vector Search Engine

The vector search engine uses sentence-transformers for local semantic similarity detection.

```bash
pip install "pbd-toolkit[vector]"
```

The default model (`all-MiniLM-L6-v2`, ~80 MB) is downloaded automatically from HuggingFace on first use and cached in `~/.cache/huggingface/`.

For better German/multilingual support, use a multilingual model:

```bash
pbd-toolkit scan /data --vector-search \
    --vector-model paraphrase-multilingual-MiniLM-L12-v2
```

This also installs `faiss-cpu`, which `--vector-save-index`, `--vector-load-index` and
`pbd-toolkit query` need.

### Magic Number Detection

For file type detection using magic numbers (file headers), install system dependencies:

**Linux**:
```bash
sudo apt-get install libmagic1  # Debian/Ubuntu
sudo yum install file-devel     # RHEL/CentOS
```

**macOS**:
```bash
brew install libmagic
```

**Windows**:
```bash
pip install python-magic-bin
```

Then install Python package:
```bash
pip install python-magic
```

**Alternative (Pure Python, no system dependencies)**:
```bash
pip install filetype
```

See [File Formats Guide](../user-guide/file-formats.md#magic-number-detection-optional) for usage.

### OCR for Scanned PDFs

Scanned (image-only) PDF pages have no embedded text. When the optional OCR stack is
installed, such pages are automatically OCR'd as a fallback. This requires both the
Python extra **and** system packages (Poppler for rasterisation, Tesseract for OCR):

**Python extra**:
```bash
pip install ".[ocr]"
```

**Linux** (Debian/Ubuntu) — note the German language pack, used by default:
```bash
sudo apt-get install poppler-utils tesseract-ocr tesseract-ocr-deu
```

**macOS**:
```bash
brew install poppler tesseract tesseract-lang
```

By default pages are rasterised at 300 DPI (greyscale) and read with the `deu+eng`
language string. If the matching Tesseract language pack (e.g. `tesseract-ocr-deu`) is
not installed, OCR degrades silently to an empty result (logged at debug level). Tune
the behaviour without code changes via environment variables:

- `PBD_OCR_LANG` — Tesseract language string (default `deu+eng`), e.g. `PBD_OCR_LANG=eng`.
- `PBD_OCR_DPI` — rasterisation DPI (default `300`); lower it (e.g. `200`) to speed up
  large scanned documents at some accuracy cost.

### Multimodal Image Detection

For PII detection in images, you have two options:

**Option 1: Use OpenAI API**
- Requires API key: Set `OPENAI_API_KEY` environment variable or use `--multimodal-api-key`
- Select the endpoint explicitly: `--multimodal-api-base https://api.openai.com/v1`
- No additional installation needed

**Option 2: Use Local Models (Recommended for Privacy)**
- Install vLLM: `pip install vllm`
- Or use LocalAI: See [Open-Source Models Guide](../user-guide/open-source-models.md)

See [Detection Methods](../user-guide/detection-methods.md#multimodal-image-detection-openai-compatible) and [Open-Source Models](../user-guide/open-source-models.md) for detailed setup.

### AI Model Setup (NER)

If you plan to use the AI-based Named Entity Recognition (NER) feature, you need to download the model:

### 1. Install HuggingFace CLI

```bash
pip install "huggingface_hub[cli]"
```

### 2. Authenticate with HuggingFace

```bash
hf auth login
```

### 3. Download the Model

```bash
hf download urchade/gliner_medium-v2.1
```

The model will be cached in your HuggingFace cache directory (typically `~/.cache/huggingface/`).

## Privacy and Telemetry

This project automatically disables telemetry in dependencies to ensure privacy:

- **HuggingFace telemetry**: Automatically disabled via `HF_HUB_DISABLE_TELEMETRY=1`
- **PyTorch telemetry**: Automatically disabled via `TORCH_DISABLE_TELEMETRY=1`
- **tqdm telemetry**: Disabled by default in recent versions

These settings are configured automatically when the application starts. No manual configuration is required.

For complete privacy, you can also set these environment variables in your shell profile:

```bash
# Add to ~/.bashrc or ~/.zshrc
export HF_HUB_DISABLE_TELEMETRY=1
export TORCH_DISABLE_TELEMETRY=1
```

For detailed security and privacy information, see [Security and Privacy Analysis](../about/security-analysis.md).

## Verify Installation

Test the installation:

```bash
pbd-toolkit --help
pbd-toolkit scan --help
```

You should see the help message with the `scan` command and its options.

## Optional: Install as a uv tool

If you want a globally runnable CLI from the local checkout:

```bash
uv tool install .
```

Then run:

```bash
pbd-toolkit --help
```

## spaCy model download (if using `--spacy-ner`)

After installing spaCy, download a German model (example):

```bash
python -m spacy download de_core_news_lg
```

## Optional: Install MkDocs for Documentation

To build and view the documentation locally:

```bash
pip install mkdocs mkdocs-material
mkdocs serve
```

Then open `http://127.0.0.1:8000` in your browser.

## Troubleshooting

### Common Issues

**Import Errors**
- Ensure all dependencies are installed: `pip install -r requirements.txt`
- Verify Python version: `python --version` (should be 3.11+)

**Model Loading Errors**
- Check HuggingFace authentication: `hf auth login`
- Verify model download: `hf download urchade/gliner_medium-v2.1`
- Check available disk space (model is ~500MB)

**Permission Errors**
- On Linux/Mac, you may need to use `python3` instead of `python`
- Ensure you have write permissions for the output directory

**Missing Dependencies**
- Some file processors require additional libraries (e.g., `openpyxl` for Excel support)
- Install missing packages: `pip install <package-name>`

**Magic Detection Not Working**
- Linux: Install `libmagic1` system package
- macOS: Install via Homebrew: `brew install libmagic`
- Windows: Use `python-magic-bin` instead of `python-magic`
- Alternative: Use `filetype` (pure Python, no system dependencies)

**Multimodal Detection Errors**
- Check API key is set correctly
- Verify API endpoint is accessible: `curl http://localhost:8000/v1/models` (for local servers)
- For local models, ensure vLLM or LocalAI server is running
- See [Open-Source Models Guide](../user-guide/open-source-models.md) for troubleshooting
