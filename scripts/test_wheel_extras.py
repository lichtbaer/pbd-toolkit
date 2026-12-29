"""Offline smoke tests for the installed [api,spacy] wheel, outside the checkout."""

import logging
import tempfile
import time
from pathlib import Path

import spacy
from fastapi.testclient import TestClient
from spacy.training import Example

from pbd_toolkit.api.app import create_app
from pbd_toolkit.core.config import Config
from pbd_toolkit.core.engines.spacy_engine import SpacyNEREngine


def check_ner(model: Path) -> None:
    # Fit one synthetic example to exercise the native NER stack, serialization
    # and toolkit adapter without fetching weights or measuring model quality.
    spacy.util.fix_random_seed(42)
    nlp = spacy.blank("de")
    nlp.add_pipe("ner")
    text = "Hallo Testperson"
    example = Example.from_dict(nlp.make_doc(text), {"entities": [(6, 16, "PER")]})
    optimizer = nlp.initialize(lambda: [example])
    for _ in range(12):
        nlp.update([example], sgd=optimizer)
    nlp.to_disk(model)

    config = Config(
        use_spacy_ner=True, spacy_model_name=str(model), logger=logging.getLogger()
    )
    (hit,) = SpacyNEREngine(config).detect(text)
    assert (hit.text, hit.entity_type, hit.offset) == ("Testperson", "NER_PERSON", 6)


def check_api(work: Path) -> None:
    data = work / "data"
    data.mkdir()
    (data / "sample.txt").write_text("demo@example.invalid", encoding="utf-8")
    app = create_app(
        analytics_db_path=str(work / "analytics.db"),
        allowed_scan_roots=[str(data)],
        api_key="smoke-test",
    )
    scans = "/api/v1/scans"
    with TestClient(app) as client:
        assert client.get(scans).status_code == 401
        client.headers["Authorization"] = "Bearer smoke-test"
        response = client.post(scans, json={"path": str(data), "engines": ["regex"]})
        assert response.status_code == 202, response.text
        url = f"{scans}/{response.json()['session_id']}"
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            result = client.get(url)
            assert result.status_code == 200, result.text
            if result.json()["status"] != "running":
                break
            time.sleep(0.1)
        else:
            raise TimeoutError("API scan did not finish")
        assert result.json()["status"] == "completed", result.text
        assert result.json()["total_matches"] == 1


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        check_ner(root / "model")
        check_api(root)
    print("OK: installed spaCy pipeline and authenticated API scan")
