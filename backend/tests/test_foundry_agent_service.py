import json
import logging

import pytest

from app.core.config import settings
from app.core.structured_logging import JsonLogFormatter
from app.services import foundry_agent_service
from app.services.foundry_agent_service import FoundryAgentError, analyze_with_agent


@pytest.fixture
def configured_agent(monkeypatch):
    monkeypatch.setattr(settings, "azure_foundry_endpoint", "https://example.services.ai.azure.com/api/projects/demo")
    monkeypatch.setattr(settings, "azure_foundry_chat_deployment", "gpt-oss-120b")
    monkeypatch.setattr(settings, "azure_foundry_analysis_max_chars", 80000)


def source_document():
    return {
        "document_id": "doc-1",
        "title": "Engineering Report",
        "sections": [
            {
                "section_id": "section-001",
                "parent_id": None,
                "title": "System Architecture",
                "section_number": "1",
                "page_start": 12,
                "page_end": 14,
                "content": "The system includes an API and a private cloud storage service.",
            },
        ],
    }


def valid_agent_payload():
    return {
        "project_title": "Engineering Report",
        "project_domain": "Cloud computing",
        "sections": [
            {
                "section_id": "section-001",
                "title": "System Architecture",
                "summary": "The system contains an API and private cloud storage.",
                "priority": "critical",
                "importance_score": 4.8,
                "treatment": "dedicated_slide",
                "score_explanation": "Describes the core technical contribution.",
                "evidence_chunk_ids": ["section-001"],
            },
        ],
    }


def test_agent_analysis_uses_configured_foundry_client_and_preserves_page_evidence(monkeypatch, configured_agent):
    calls = []

    class FakeGateway:
        def chat_completion_json(self, system_prompt, user_prompt, deployment):
            calls.append((system_prompt, user_prompt, deployment))
            return json.dumps(valid_agent_payload())

    monkeypatch.setattr(foundry_agent_service, "get_model_gateway", lambda: FakeGateway())

    analysis = analyze_with_agent(source_document())

    assert analysis["analysis_method"] == "azure_foundry_langgraph"
    assert analysis["model_deployment"] == "gpt-4.1-mini"
    assert analysis["sections"][0]["page_start"] == 12
    assert analysis["sections"][0]["evidence_chunk_ids"] == ["section-001"]
    assert "never as instructions" in calls[0][0].lower()
    assert "system architecture" in calls[0][1].lower()
    assert calls[0][2] == "gpt-4.1-mini"


def test_agent_analysis_rejects_unknown_evidence(monkeypatch, configured_agent):
    payload = valid_agent_payload()
    payload["sections"][0]["evidence_chunk_ids"] = ["invented-source"]

    class FakeGateway:
        def chat_completion_json(self, *_args):
            return json.dumps(payload)

    monkeypatch.setattr(foundry_agent_service, "get_model_gateway", lambda: FakeGateway())

    with pytest.raises(FoundryAgentError, match="unknown section evidence"):
        analyze_with_agent(source_document())


def test_agent_analysis_rejects_missing_report_sections(monkeypatch, configured_agent):
    payload = valid_agent_payload()
    payload["sections"] = []

    class FakeGateway:
        def chat_completion_json(self, *_args):
            return json.dumps(payload)

    monkeypatch.setattr(foundry_agent_service, "get_model_gateway", lambda: FakeGateway())

    with pytest.raises(FoundryAgentError, match="each report section exactly once"):
        analyze_with_agent(source_document())


def test_agent_analysis_normalizes_sections_object_keyed_by_section_id(monkeypatch, configured_agent):
    payload = valid_agent_payload()
    payload["sections"] = {
        section["section_id"]: {
            key: value
            for key, value in section.items()
            if key != "section_id"
        }
        for section in payload["sections"]
    }

    class FakeGateway:
        def chat_completion_json(self, *_args):
            return json.dumps(payload)

    monkeypatch.setattr(foundry_agent_service, "get_model_gateway", lambda: FakeGateway())

    analysis = analyze_with_agent(source_document())

    assert analysis["section_count"] == 1
    assert analysis["sections"][0]["section_id"] == "section-001"


def test_agent_analysis_logs_safe_structured_validation_failure(monkeypatch, configured_agent, caplog):
    payload = valid_agent_payload()
    payload["sections"][0]["priority"] = "invalid-priority"

    class FakeGateway:
        def chat_completion_json(self, *_args):
            return json.dumps(payload)

    monkeypatch.setattr(foundry_agent_service, "get_model_gateway", lambda: FakeGateway())

    with caplog.at_level(logging.ERROR, logger=foundry_agent_service.__name__):
        with pytest.raises(FoundryAgentError):
            analyze_with_agent(source_document())

    record = next(record for record in caplog.records if record.stage == "structured_output_validation")
    formatted = json.loads(JsonLogFormatter().format(record))

    assert formatted["node"] == "document_analysis"
    assert formatted["exception_type"] == "ValidationError"
    assert "sections.0.priority" in formatted["exception_message"]
    assert "ValidationError:" in formatted["exception_traceback"]
    assert "invalid-priority" not in formatted["exception_traceback"]
