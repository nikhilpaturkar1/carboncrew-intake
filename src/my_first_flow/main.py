#!/usr/bin/env python
"""CarbonCrew Intake Coordinator flow.

validate_inputs (code) -> run_intake (crew: one agent judges sources/documents)
-> finalize (code: enforce scope/unit/readiness rules, return IntakeOutput JSON).
"""

import json
import sys
from datetime import date
from typing import Any, Optional
from uuid import uuid4

from pydantic import Field, ValidationError

from crewai.flow import Flow, listen, start
from crewai.flow.runtime import FlowState

from my_first_flow.crews.intake_crew.intake_crew import IntakeCrew
from my_first_flow.converters import repair_to_model
from my_first_flow.rules import category_catalog_text, enforce_rules, parse_period
from my_first_flow.schemas import IntakeOutput


class IntakeState(FlowState):
    # --- inputs -------------------------------------------------------------
    intake_answers: str = Field(
        description=(
            "Required. The organization's answers to the CarbonCrew intake "
            "interview: legal name, country, region/state, reporting period, "
            "sector, employees, sites, heating per site, other on-site fuel, "
            "vehicles (count + fuel), purchased electricity (+ green tariff), "
            "purchased steam/cooling, and which bills/records they have. Free "
            "text or Q&A."
        )
    )
    follow_up_answers: str = Field(
        default="",
        description=(
            "Optional. Answers to open_questions from a previous run; they "
            "override the intake answers where they conflict. Default: empty."
        ),
    )
    reporting_period: str = Field(
        default="",
        description=(
            "Optional. Reporting period override: 'YYYY' (calendar year) or "
            "'YYYY-MM-DD/YYYY-MM-DD'. Default: empty = taken from the answers; "
            "if neither gives one, ready_for_collection is False."
        ),
    )
    # --- working fields -------------------------------------------------------
    period_start: Optional[date] = None
    period_end: Optional[date] = None
    rule_fixes: list[str] = []
    intake_output: Optional[dict[str, Any]] = None


class IntakeFlow(Flow[IntakeState]):
    def _create_initial_state(self) -> IntakeState:
        # Flow builds state before inputs arrive; a required input (no default)
        # would fail there. Construct without validation; kickoff(inputs=...)
        # validates, and validate_inputs() rejects a missing intake_answers.
        try:
            return super()._create_initial_state()
        except ValidationError:
            state = IntakeState.model_construct()
            object.__setattr__(state, "id", str(uuid4()))
            return state

    @start()
    def validate_inputs(self, crewai_trigger_payload: dict | None = None):
        answers = getattr(self.state, "intake_answers", None)
        if crewai_trigger_payload and not answers:
            answers = crewai_trigger_payload.get("intake_answers")
            self.state.intake_answers = answers or ""
        if not answers or not str(answers).strip():
            raise ValueError("intake_answers is required and must not be empty")
        if self.state.reporting_period.strip():
            self.state.period_start, self.state.period_end = parse_period(
                self.state.reporting_period
            )
        return len(answers)

    @listen(validate_inputs)
    def run_intake(self, _):
        result = IntakeCrew().crew().kickoff(
            inputs={
                "intake_answers": self.state.intake_answers.strip(),
                "follow_up_answers": self.state.follow_up_answers.strip() or "(none)",
                "reporting_period": self.state.reporting_period.strip() or "(not given)",
                "category_catalog": category_catalog_text(),
            }
        )
        intake = result.pydantic
        if not isinstance(intake, IntakeOutput):
            intake = repair_to_model(result.raw, IntakeOutput)
        if intake is None:
            raise RuntimeError(
                "Intake Coordinator did not return a valid IntakeOutput JSON object"
            )
        return intake

    @listen(run_intake)
    def finalize(self, intake: IntakeOutput):
        override = (
            (self.state.period_start, self.state.period_end)
            if self.state.period_start and self.state.period_end
            else None
        )
        fixed, fixes = enforce_rules(intake, override)
        self.state.rule_fixes = fixes
        self.state.intake_output = fixed.model_dump(mode="json")
        for f in fixes:
            print(f"[rule fix] {f}")
        return self.state.intake_output


TEST_INPUTS: dict[str, str] = {
    "intake_answers": (
        "Legal name: Brightwater Bakery Ltd. Country: United Kingdom. "
        "Region: Greater Manchester, England. Reporting period: calendar year 2025. "
        "Sector: food manufacturing and retail (bakery). About 28 employees, 2 sites: "
        "the Salford production bakery and the Didsbury shop. "
        "Heating: the Salford bakery has a natural gas boiler and two gas-fired ovens; "
        "the Didsbury shop is heated with an air-source heat pump. "
        "Other fuel: there is a small diesel standby generator at Salford, but we're "
        "not sure whether it ran at all in 2025. "
        "Vehicles: we lease 2 diesel delivery vans and own 1 fully electric van that "
        "is charged at the Salford site. "
        "Electricity: we buy grid electricity at both sites; Salford is on a "
        "100% renewable green tariff, Didsbury is on a standard tariff. "
        "No purchased steam, district heating or cooling. "
        "Records: we have monthly gas and electricity bills for both sites and fuel "
        "card statements for the vans; no fuel log for the generator. "
        "Staff fly to a trade fair once a year and most commute by bus."
    ),
    "follow_up_answers": "",
    "reporting_period": "",
}


def kickoff():
    """`crewai run` entry point. Optional JSON inputs as argv[1], else TEST_INPUTS."""
    inputs = json.loads(sys.argv[1]) if len(sys.argv) > 1 else TEST_INPUTS
    result = IntakeFlow().kickoff(inputs=inputs)
    print(json.dumps(result, indent=2))
    # Return None: the console script exits with kickoff()'s return value.


def plot():
    print(IntakeFlow().plot("intake_flow.html", show=False))


def run_with_trigger():
    """Run the flow with a trigger payload (JSON as argv[1])."""
    if len(sys.argv) < 2:
        raise Exception("No trigger payload provided. Please provide JSON payload as argument.")
    try:
        trigger_payload = json.loads(sys.argv[1])
    except json.JSONDecodeError:
        raise Exception("Invalid JSON payload provided as argument")
    # Not returned: this is a console script, and a non-None return exits 1.
    fields = ("intake_answers", "follow_up_answers", "reporting_period")
    inputs = {k: trigger_payload[k] for k in fields if k in trigger_payload}
    IntakeFlow().kickoff({"crewai_trigger_payload": trigger_payload, **inputs})


if __name__ == "__main__":
    kickoff()
