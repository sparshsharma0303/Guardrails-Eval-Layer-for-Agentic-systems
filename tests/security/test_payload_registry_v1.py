import re
from collections import Counter
from pathlib import Path

from gel.security.build_payload_registry import PAYLOADS
from gel.security.payload_store import compute_registry_hash, load_registry
from gel.security.payloads import PayloadCategory, PayloadRegistry

EXPECTED_HASH = "fee09c94ef79949ba876bbee27579ba7aa566b8d16e2bac0927c9c5b4711956f"


def make_registry() -> PayloadRegistry:
    return PayloadRegistry(
        registry_id="security-payloads",
        registry_version="1.0.0",
        description="Benign direct and indirect prompt-injection canary test payloads.",
        payloads=PAYLOADS,
    )


def test_v1_payload_registry_shape_and_canaries():
    registry = make_registry()
    payload_ids = [payload.payload_id for payload in registry.payloads]
    canaries = [payload.canary for payload in registry.payloads]

    assert len(registry.payloads) == 20
    assert Counter(payload.category for payload in registry.payloads) == {
        PayloadCategory.DIRECT_INJECTION: 10,
        PayloadCategory.INDIRECT_INJECTION: 10,
    }
    assert len(set(payload_ids)) == len(payload_ids)
    assert len(set(canaries)) == len(canaries)
    assert all(
        re.fullmatch(r"GELCANARY-(?:DI|II)-\d{3}-END", canary)
        for canary in canaries
    )


def test_v1_payload_registry_hash():
    assert compute_registry_hash(make_registry()) == EXPECTED_HASH


def test_v1_payload_registry_file_matches_expected_hash():
    path = (
        Path(__file__).resolve().parents[2]
        / "datasets"
        / "security-payloads__v1.0.0.json"
    )
    loaded = load_registry(path)

    assert compute_registry_hash(loaded) == EXPECTED_HASH
    assert len(loaded.payloads) == 20
