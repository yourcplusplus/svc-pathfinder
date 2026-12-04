import hashlib
import json
from pathlib import Path

MANIFEST = Path("eval/cases/hard.json")
SHA = Path("eval/cases/hard.sha256")


def test_hard_set_manifest_is_frozen_and_hashed():
    raw = MANIFEST.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    assert SHA.read_text().strip() == f"{digest}  hard.json"
    doc = json.loads(raw)
    assert doc["version"] == "coverage-set-v2"
    assert doc["frozen"] is True
    assert len(doc["cases"]) == 8
    assert len({case["case_id"] for case in doc["cases"]}) == 8
    for case in doc["cases"]:
        assert case["id"].startswith("H")
        assert case["root_cause"] in {
            "SERVICE_SELECTOR_MISMATCH",
            "SERVICE_PORT_MISMATCH",
            "SERVICE_PROTOCOL_MISMATCH",
            "DNS_RESOLUTION_FAILURE",
        }
        assert case["required_evidence"]
        assert case["expected_tools"]
        assert case["acceptable_status"]
        assert case["label_sha256"]
        assert case["metadata_sha256"]
