"""Typer parameters for detection engines and image analysis. Defaults come from ScanOptions."""

import typer

from pbd_toolkit.core.scan_options import ScanOptions

# Analysis methods (at least one required, validated later)
regex = typer.Option(
    ScanOptions.regex, "--regex", help="Use regular expressions for analysis"
)
ner = typer.Option(
    ScanOptions.ner,
    "--ner",
    help="Use AI-based Named Entity Recognition for analysis (GLiNER)",
)

# Additional NER engines
spacy_ner = typer.Option(
    ScanOptions.spacy_ner, "--spacy-ner", help="Use spaCy NER models for detection"
)
spacy_model = typer.Option(
    ScanOptions.spacy_model,
    "--spacy-model",
    help="spaCy model to use (default: de_core_news_lg)",
    case_sensitive=False,
)

# LLM engines
ollama = typer.Option(
    ScanOptions.ollama, "--ollama", help="Use Ollama LLM for detection"
)
ollama_url = typer.Option(
    ScanOptions.ollama_url,
    "--ollama-url",
    help="Ollama API base URL (default: http://localhost:11434)",
)
ollama_model = typer.Option(
    ScanOptions.ollama_model,
    "--ollama-model",
    help="Ollama model to use (default: llama3.2)",
)
openai_compatible = typer.Option(
    ScanOptions.openai_compatible,
    "--openai-compatible",
    help="Use OpenAI-compatible API for detection",
)
openai_api_base = typer.Option(
    ScanOptions.openai_api_base,
    "--openai-api-base",
    help="OpenAI-compatible API base URL",
)
openai_api_key = typer.Option(
    ScanOptions.openai_api_key,
    "--openai-api-key",
    help="OpenAI API key (or set OPENAI_API_KEY env var)",
)
openai_model = typer.Option(
    ScanOptions.openai_model,
    "--openai-model",
    help="OpenAI model to use (default: gpt-4o-mini)",
)

# Multimodal image detection
multimodal = typer.Option(
    ScanOptions.multimodal,
    "--multimodal",
    help="Use multimodal models for image PII detection",
)
multimodal_api_base = typer.Option(
    ScanOptions.multimodal_api_base,
    "--multimodal-api-base",
    help="Endpoint that receives the images; required unless text already uses an OpenAI-compatible endpoint",
)
multimodal_api_key = typer.Option(
    ScanOptions.multimodal_api_key,
    "--multimodal-api-key",
    help="Multimodal API key (defaults to --openai-api-key or OPENAI_API_KEY)",
)
multimodal_model = typer.Option(
    ScanOptions.multimodal_model,
    "--multimodal-model",
    help="Multimodal model to use (default: gpt-4-vision-preview)",
)
multimodal_timeout = typer.Option(
    ScanOptions.multimodal_timeout,
    "--multimodal-timeout",
    help="Multimodal API timeout in seconds (default: 60)",
)

# PydanticAI unified engine
pydantic_ai = typer.Option(
    ScanOptions.pydantic_ai,
    "--pydantic-ai",
    help="Use PydanticAI unified LLM engine (recommended, replaces --ollama, --openai-compatible, --multimodal)",
)
pydantic_ai_provider = typer.Option(
    ScanOptions.pydantic_ai_provider,
    "--pydantic-ai-provider",
    help="LLM provider for PydanticAI (default: openai)",
    case_sensitive=False,
)
pydantic_ai_model = typer.Option(
    ScanOptions.pydantic_ai_model,
    "--pydantic-ai-model",
    help="Model name for PydanticAI (auto-determined from provider if not specified)",
)
pydantic_ai_api_key = typer.Option(
    ScanOptions.pydantic_ai_api_key,
    "--pydantic-ai-api-key",
    help="API key for PydanticAI (or use provider-specific env vars)",
)
pydantic_ai_base_url = typer.Option(
    ScanOptions.pydantic_ai_base_url,
    "--pydantic-ai-base-url",
    help="Base URL for PydanticAI (for custom endpoints)",
)

# Vector search engine
vector_search = typer.Option(
    ScanOptions.vector_search,
    "--vector-search",
    help="Use vector-based semantic similarity for PII detection (requires: pip install sentence-transformers)",
)
vector_triage = typer.Option(
    ScanOptions.vector_triage,
    "--vector-triage",
    help="Use vector search as a pre-filter: only chunks with a PII signal are forwarded to other engines (saves LLM API calls)",
)
vector_model = typer.Option(
    ScanOptions.vector_model,
    "--vector-model",
    help="Sentence-transformers model for vector search (default: all-MiniLM-L6-v2)",
)
vector_threshold = typer.Option(
    ScanOptions.vector_threshold,
    "--vector-threshold",
    help="Cosine similarity threshold for vector PII detection (default: 0.75)",
)
vector_save_index = typer.Option(
    ScanOptions.vector_save_index,
    "--vector-save-index",
    help="Path prefix to save the FAISS document index after scanning (enables cross-document analysis)",
)
vector_load_index = typer.Option(
    ScanOptions.vector_load_index,
    "--vector-load-index",
    help="Path prefix of a previously saved FAISS index to load before scanning",
)
vector_index_no_text = typer.Option(
    ScanOptions.vector_index_no_text,
    "--vector-index-no-text",
    help="Do not store chunk text in the saved index metadata (.meta). Query previews become unavailable, but the index no longer duplicates scanned PII.",
)
vector_custom_exemplars = typer.Option(
    ScanOptions.vector_custom_exemplars,
    "--vector-custom-exemplars",
    help="Path to a YAML or JSON file with additional PII exemplar categories for vector search. "
    "Existing built-in categories are extended; new names add new detection categories.",
)
image_privacy = typer.Option(
    ScanOptions.image_privacy,
    "--image-privacy",
    help="Scan image metadata, paths, codes and DICOM patient fields locally",
)
image_ocr = typer.Option(
    ScanOptions.image_ocr,
    "--image-ocr",
    help="Read visible image text locally with Tesseract (includes --image-privacy)",
)
image_faces = typer.Option(
    ScanOptions.image_faces,
    "--image-faces",
    help="Locate frontal and profile faces locally with OpenCV (includes --image-privacy)",
)
image_raw_size = typer.Option(
    ScanOptions.image_raw_size,
    "--image-raw-size",
    help="Dimensions WIDTHxHEIGHT of headerless 16-bit little-endian RGGB files (includes --image-privacy)",
)
