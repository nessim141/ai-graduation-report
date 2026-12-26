import pytest

from app.core.structured_logging import JsonLogFormatter
from app.core.config import settings
from app.services.azure_errors import AzureIntegrationError
from app.services.presentation_planner import create_plan
from app.graph import presentation_workflow


def workflow_data():
    section = {
        "section_id": "section-1",
        "parent_id": None,
        "title": "System Architecture",
        "page_start": 4,
        "page_end": 4,
        "content": "The system uses an API and private cloud storage.",
        "summary": "The system uses an API and private cloud storage.",
        "priority": "critical",
        "importance_score": 4.8,
        "treatment": "dedicated_slide",
        "score_explanation": "Core system design.",
    }
    plan = create_plan("Graduation Project", [section])
    return {
        "project_id": "project-1",
        "document_id": "document-1",
        "presentation_id": "presentation-1",
        "title": "Graduation Project",
        "analysis": {
            "project_title": "Graduation Project",
            "project_domain": "Cloud computing",
            "sections": [section],
        },
        "document": {
            "document_id": "document-1",
            "title": "Graduation Project",
            "sections": [{key: value for key, value in section.items() if key != "summary"}],
        },
        "plan": plan.model_dump(mode="json"),
    }


def test_local_langgraph_generates_one_slide_with_valid_source_links(monkeypatch):
    monkeypatch.setattr(settings, "ai_analysis_provider", "rule_based")
    monkeypatch.setattr(settings, "search_backend", "local")

    slides, evaluation = presentation_workflow.generate_reviewed_slides(**workflow_data())

    assert len(slides) == 1
    assert [slide.slide_number for slide in slides] == [1]
    assert evaluation["overall_status"] == "approved"
    assert slides[0].sources[0].section == "section-1"
    assert slides[0].sources[0].page == 4
    assert slides[0].title == "Graduation Project"


def test_foundry_workflow_requires_azure_search_instead_of_local_evidence(monkeypatch):
    monkeypatch.setattr(settings, "ai_analysis_provider", "foundry_langgraph")
    monkeypatch.setattr(settings, "search_backend", "local")
    state = {
        **workflow_data(),
        "project_context": "Graduation Project.",
    }

    with pytest.raises(AzureIntegrationError, match="SEARCH_BACKEND=azure_ai_search"):
        presentation_workflow._research_agent(state)


def test_research_agent_synthesizes_each_slide_and_only_selects_retrieved_citations(monkeypatch):
    data = workflow_data()
    evidence = [[]]
    evidence[0] = [{
        "chunk_id": "retrieved-chunk",
        "content": "The system uses a sensor network.",
        "page_number": 4,
        "section": "Architecture",
        "section_id": "section-1",
    }]
    observed = {}
    monkeypatch.setattr(settings, "ai_analysis_provider", "foundry_langgraph")
    monkeypatch.setattr(presentation_workflow, "search_is_configured", lambda: True)
    monkeypatch.setattr(presentation_workflow, "retrieve_many", lambda *args, **kwargs: evidence)

    def fake_json_from_model(node_name, prompt, payload, deployment):
        observed["node"] = node_name
        observed["prompt"] = prompt
        observed["slide_count"] = len(payload["slides"])
        observed["deployment"] = deployment
        return {
            "slides": [
                {
                    "slide_number": number,
                    "research_brief": "Sensor network architecture." if number == 1 else "",
                    "source_chunk_ids": ["retrieved-chunk"] if number == 1 else [],
                }
                for number in range(1, 2)
            ]
        }

    monkeypatch.setattr(presentation_workflow, "_json_from_model", fake_json_from_model)

    result = presentation_workflow._research_agent(data)

    assert "Evidence Research Agent" in observed["prompt"]
    assert observed["slide_count"] == 1
    assert observed["deployment"] == settings.azure_foundry_research_deployment
    assert result["research_briefs"][0]["source_chunk_ids"] == ["retrieved-chunk"]
    assert result["research_briefs"][0]["research_brief"] == "Sensor network architecture."


def test_research_agent_normalizes_slides_object_keyed_by_slide_number(monkeypatch):
    data = workflow_data()
    evidence = [[]]
    monkeypatch.setattr(settings, "ai_analysis_provider", "foundry_langgraph")
    monkeypatch.setattr(presentation_workflow, "search_is_configured", lambda: True)
    monkeypatch.setattr(presentation_workflow, "retrieve_many", lambda *args, **kwargs: evidence)
    monkeypatch.setattr(
        presentation_workflow,
        "_json_from_model",
        lambda *args, **kwargs: {
            "slides": {
                f"slide_{number}": {
                    "research_brief": f"Brief {number}",
                    "source_chunk_ids": [],
                }
                for number in range(1, 2)
            }
        },
    )

    result = presentation_workflow._research_agent(data)

    assert len(result["research_briefs"]) == 1
    assert result["research_briefs"][0]["slide_number"] == 1


def test_research_agent_rejects_citations_outside_retrieved_evidence(monkeypatch):
    data = workflow_data()
    evidence = [[]]
    evidence[0] = [{
        "chunk_id": "retrieved-chunk",
        "content": "The system uses a sensor network.",
        "page_number": 4,
        "section": "Architecture",
        "section_id": "section-1",
    }]
    monkeypatch.setattr(settings, "ai_analysis_provider", "foundry_langgraph")
    monkeypatch.setattr(presentation_workflow, "search_is_configured", lambda: True)
    monkeypatch.setattr(presentation_workflow, "retrieve_many", lambda *args, **kwargs: evidence)
    monkeypatch.setattr(
        presentation_workflow,
        "_json_from_model",
        lambda *args, **kwargs: {
            "slides": [
                {
                    "slide_number": number,
                    "research_brief": "",
                    "source_chunk_ids": ["not-retrieved"] if number == 1 else [],
                }
                for number in range(1, 2)
            ]
        },
    )

    with pytest.raises(AzureIntegrationError, match="outside its retrieved sources"):
        presentation_workflow._research_agent(data)


def test_workflow_agents_use_task_specific_model_deployments(monkeypatch):
    data = workflow_data()
    state = {
        **data,
        "project_context": "Graduation project.",
        "narrative": "Context to conclusion.",
        "research_briefs": [
            {"slide_number": number, "research_brief": "", "source_chunk_ids": []}
            for number in range(1, 2)
        ],
        "evidence_by_slide": [[]],
    }
    deployments = []

    def fake_json_from_model(node_name, prompt, payload, deployment):
        deployments.append(deployment)
        if "Document Analyst" in prompt:
            return {"project_context": "Analyzed project.", "key_findings": []}
        if "Presentation Architect" in prompt:
            return {"narrative": "Context to conclusion."}
        if "Slide Content and Visual Agent" in prompt:
            return {
                "slides": [
                    {
                        "slide_number": number,
                        "title": f"Slide {number}",
                        "key_points": [],
                        "speaker_notes": "",
                        "diagram_required": False,
                        "source_chunk_ids": [],
                    }
                    for number in range(1, 2)
                ]
            }
        return {"overall_status": "approved", "issues": []}

    monkeypatch.setattr(settings, "ai_analysis_provider", "foundry_langgraph")
    monkeypatch.setattr(presentation_workflow, "_json_from_model", fake_json_from_model)

    state.update(presentation_workflow._document_analyst(state))
    state.update(presentation_workflow._presentation_architect(state))
    state.update(presentation_workflow._slide_content_agent(state))
    presentation_workflow._quality_evaluator(state)

    assert deployments == [
        settings.azure_foundry_document_analysis_deployment,
        settings.azure_foundry_architect_deployment,
        settings.azure_foundry_slide_content_deployment,
        settings.azure_foundry_quality_deployment,
    ]


def test_postgres_graph_checkpointer_uses_shared_bounded_pool(monkeypatch):
    from langgraph.checkpoint import postgres

    pool = object()
    monkeypatch.setattr(settings, "database_backend", "postgres")
    monkeypatch.setattr(presentation_workflow, "get_postgres_pool", lambda: pool)

    class FakePostgresSaver:
        def __init__(self, connection_pool):
            self.connection_pool = connection_pool

    monkeypatch.setattr(postgres, "PostgresSaver", FakePostgresSaver)

    with presentation_workflow._get_checkpointer() as checkpointer:
        assert checkpointer.connection_pool is pool
