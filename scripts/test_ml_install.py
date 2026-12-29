"""Optional CPU compatibility check for [gliner,vector] with no model downloads."""

import os
import tempfile
from pathlib import Path


def check_engines(root: Path) -> None:
    import torch
    from gliner import GLiNER
    from gliner.config import GLiNERConfig
    from transformers import BertConfig, BertModel, BertTokenizer

    from pbd_toolkit.core.config import Config
    from pbd_toolkit.core.engines.gliner_engine import GLiNEREngine
    from pbd_toolkit.core.engines.vector_engine import VectorEngine

    # Both engines use a tiny random local backbone. Test runtime compatibility,
    # tensor operations and span mapping, without scoring detection quality.
    torch.manual_seed(189)
    tokens = "[PAD] [UNK] [CLS] [SEP] [MASK] alice bob name person address street city pays bank berlin ."
    vocab = {token: i for i, token in enumerate(tokens.split())}
    path = root / "bert"
    BertTokenizer(vocab=vocab, model_max_length=128).save_pretrained(path)
    config = BertConfig(
        vocab_size=len(vocab),
        hidden_size=32,
        num_hidden_layers=1,
        num_attention_heads=2,
        intermediate_size=64,
        max_position_embeddings=128,
    )
    BertModel(config).eval().save_pretrained(path)

    examples = root / "examples.json"
    examples.write_text('{"VECTOR_SYNTHETIC": ["alice pays bob"]}', encoding="utf-8")
    vector = VectorEngine(
        Config(
            use_vector_search=True,
            vector_model=str(path),
            vector_threshold=0.99999,
            vector_custom_exemplars=str(examples),
        )
    )
    text = "alice pays bob"
    assert [r.entity_type for r in vector.detect(text)] == ["VECTOR_SYNTHETIC"]
    assert not vector.detect("berlin")

    gliner = GLiNER.from_config(
        GLiNERConfig(model_name=str(path), hidden_size=32, max_len=32, max_width=2),
        backbone_from_pretrained=True,
        local_files_only=True,
    )
    gliner.eval()
    engine = GLiNEREngine(
        Config(use_ner=True, ner_model=gliner, ner_labels=["person"], ner_threshold=0.0)
    )
    hits = engine.detect(text)
    assert hits and all(
        hit.text == text[hit.offset : hit.offset + len(hit.text)]
        and 0 <= hit.confidence <= 1
        for hit in hits
    )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as work:
        os.environ.update(
            CUDA_VISIBLE_DEVICES="",
            HF_HOME=work,
            HF_HUB_OFFLINE="1",
            HF_HUB_DISABLE_TELEMETRY="1",
            OMP_NUM_THREADS="1",
        )
        check_engines(Path(work))
    print("OK: offline CPU inference with GLiNER and SentenceTransformers")
