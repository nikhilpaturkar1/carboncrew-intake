"""Offline tests: no API key, no network (stub LLM)."""

import os
import sys
from pathlib import Path

os.environ["CREWAI_TRACING_ENABLED"] = "false"
os.environ["CREWAI_DISABLE_TELEMETRY"] = "true"
os.environ.setdefault("MODEL", "anthropic/claude-sonnet-5-5")
sys.path.insert(0, str(Path(__file__).parent))

import pytest  # noqa: E402

from stub_llm import StubLLM  # noqa: E402

from my_first_flow import main as flow_main  # noqa: E402
from my_first_flow.converters import repair_to_model  # noqa: E402
from my_first_flow.rules import enforce_rules, parse_period  # noqa: E402
from my_first_flow.schemas import IntakeOutput  # noqa: E402

GOOD = {
    "profile": {
        "legal_name": "Brightwater Bakery Ltd", "country": "United Kingdom",
        "region": "Greater Manchester", "reporting_period_start": "2025-01-01",
        "reporting_period_end": "2025-12-31", "sector": "bakery",
        "employee_count": 28, "site_count": 2, "sites": ["Salford", "Didsbury"],
    },
    "emission_sources": [
        {"source_id": "S1-gas-salford", "scope": 1, "category": "stationary_combustion_gas", "site": "Salford", "present": True},
        {"source_id": "S1-gen-salford", "scope": 1, "category": "stationary_combustion_diesel", "site": "Salford", "present": False},
        {"source_id": "S1-vans-diesel", "scope": 2, "category": "mobile_combustion_diesel", "present": True},
        {"source_id": "S2-elec-salford", "scope": 2, "category": "purchased_electricity", "site": "Salford", "present": True},
    ],
    "data_requirements": [
        {"source_id": "S1-gas-salford", "document_types": ["gas bills"], "expected_unit": "liters", "scope": 1, "required": True},
        {"source_id": "S1-vans-diesel", "document_types": ["fuel card statements"], "expected_unit": "Litres", "scope": 2, "required": True},
        {"source_id": "S2-elec-salford", "document_types": ["electricity bills"], "expected_unit": "kWh", "scope": 2, "required": True},
    ],
    "open_questions": ["[S1-gen-salford] Did the standby generator run in 2025?"],
    "ready_for_collection": True,
}


def test_enforce_rules_fixes_units_scopes_and_readiness():
    fixed, fixes = enforce_rules(IntakeOutput.model_validate(GOOD))
    reqs = {r.source_id: r for r in fixed.data_requirements}
    assert reqs["S1-gas-salford"].expected_unit == "kWh"  # liters invalid for gas
    assert reqs["S1-vans-diesel"].expected_unit == "liters"  # alias normalized
    assert reqs["S1-vans-diesel"].scope == 1  # scope fixed by category
    assert {s.source_id: s.scope for s in fixed.emission_sources}["S1-vans-diesel"] == 1
    assert fixed.ready_for_collection is False  # open question remains
    assert fixes


def test_scope3_dropped_and_missing_region_blocks_ready():
    data = {**GOOD, "open_questions": [],
            "profile": {**GOOD["profile"], "region": None},
            "emission_sources": GOOD["emission_sources"] + [
                {"source_id": "S3-flights", "scope": 1, "category": "business_travel", "present": True}],
            }
    data["emission_sources"] = [s for s in data["emission_sources"] if s["present"]]
    fixed, _ = enforce_rules(IntakeOutput.model_validate(data))
    assert all(s.category != "business_travel" for s in fixed.emission_sources)
    assert fixed.ready_for_collection is False
    assert any("region" in q for q in fixed.open_questions)


def test_ready_true_when_complete():
    data = {**GOOD, "open_questions": [],
            "emission_sources": [s for s in GOOD["emission_sources"] if s["present"]]}
    fixed, _ = enforce_rules(IntakeOutput.model_validate(data))
    assert fixed.ready_for_collection is True


def test_period_parsing():
    assert str(parse_period("2025")[0]) == "2025-01-01"
    assert str(parse_period("2024-04-01/2025-03-31")[1]) == "2025-03-31"
    with pytest.raises(ValueError):
        parse_period("last year")


def test_converter_repairs_fenced_trailing_comma_json():
    import json
    bad = "Here you go:\n```json\n" + json.dumps(GOOD)[:-1] + ",}\n```"
    assert repair_to_model(bad, IntakeOutput) is not None


def test_flow_end_to_end_with_stub(monkeypatch):
    stub = StubLLM(responses=[GOOD])
    monkeypatch.setattr(
        "my_first_flow.crews.intake_crew.intake_crew.build_llm", lambda *_: stub
    )
    flow = flow_main.IntakeFlow()
    result = flow.kickoff(inputs={**flow_main.TEST_INPUTS, "reporting_period": "2025"})
    out = IntakeOutput.model_validate(result)
    assert out.ready_for_collection is False
    assert "Brightwater" in stub_prompt(stub)  # inputs reached the prompt
    assert "stationary_combustion_gas" in stub_prompt(stub)  # catalog reached it


def test_missing_required_input_raises():
    with pytest.raises(Exception):
        flow_main.IntakeFlow().kickoff(inputs={})


def stub_prompt(stub):
    from stub_llm import prompt_text
    return "\n".join(prompt_text(c) for c in stub.calls)


def test_guardrail_sends_agent_back_on_uncatalogued_category(monkeypatch):
    bad = {**GOOD, "emission_sources": GOOD["emission_sources"] + [
        {"source_id": "S3-commute", "scope": 1, "category": "employee_commuting", "present": True}]}
    stub = StubLLM(responses=[bad, GOOD])
    monkeypatch.setattr(
        "my_first_flow.crews.intake_crew.intake_crew.build_llm", lambda *_: stub
    )
    result = flow_main.IntakeFlow().kickoff(inputs=flow_main.TEST_INPUTS)
    assert all(s["category"] != "employee_commuting" for s in result["emission_sources"])
    assert "not in the catalog" in stub_prompt(stub)  # feedback reached the retry
