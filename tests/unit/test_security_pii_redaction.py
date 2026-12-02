from types import SimpleNamespace

import pytest

from backend.core.security import SecurityManager


class StubAnalyzer:
    def analyze(self, text: str, entities: list[str], language: str, allow_list=None) -> list[dict]:
        assert language == "en"
        assert allow_list and "NSW" in allow_list
        assert "PERSON" in entities
        return [{"start": 11, "end": 19, "entity_type": "PERSON"}]


class StubAnonymizer:
    def anonymize(self, text: str, analyzer_results: list[dict], operators: dict) -> SimpleNamespace:
        _ = (analyzer_results, operators)
        return SimpleNamespace(text=text.replace("John Doe", "[NAME]"))


@pytest.mark.unit
def test_redact_pii_replaces_expected_tokens() -> None:
    security = object.__new__(SecurityManager)
    security.analyzer = StubAnalyzer()
    security.anonymizer = StubAnonymizer()

    redacted = security.redact_pii("Citizen John Doe submitted a request.")
    assert "[NAME]" in redacted
    assert "John Doe" not in redacted


@pytest.mark.security
def test_public_place_names_survive_but_personal_details_are_redacted() -> None:
    pytest.importorskip("en_core_web_md")
    manager = SecurityManager()
    text = (
        "The framework supports the wellbeing of NSW, New South Wales and Australia. "
        "Operational technology (OT) and IoT devices are in scope. "
        "Contact Jane Smith in Parramatta or jane.smith@example.com."
    )

    redacted = manager.redact_pii(text)

    for public in ("NSW", "New South Wales", "Australia", "(OT)", "IoT"):
        assert public in redacted
    for private in ("Jane Smith", "Parramatta", "jane.smith@example.com"):
        assert private not in redacted
