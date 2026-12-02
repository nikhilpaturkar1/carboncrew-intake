"""Deterministic rules for the intake: the category catalog, the task guardrail,
and the post-processing that fixes the answer so the spec's rules always hold.

Agents judge (which sources exist, which documents to ask for); this module
decides everything that must always be true (scope, unit, readiness).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Any

from crewai import TaskOutput

from my_first_flow.schemas import IntakeOutput


@dataclass(frozen=True)
class Category:
    scope: int
    unit: str  # canonical expected_unit
    allowed_units: frozenset[str]
    documents: tuple[str, ...]  # suggested document types
    label: str


def _c(scope, unit, allowed, docs, label):
    return Category(scope, unit, frozenset(allowed), tuple(docs), label)


# Scope 1 and Scope 2 only. Anything else (business travel, commuting, waste,
# purchased goods...) is Scope 3 and must never appear.
CATEGORIES: dict[str, Category] = {
    "stationary_combustion_gas": _c(1, "kWh", {"kWh"}, ["gas bills", "annual gas meter statement"], "Natural gas burned on site (boilers, heating, cooking)"),
    "stationary_combustion_heating_oil": _c(1, "liters", {"liters"}, ["heating oil delivery invoices"], "Heating oil burned on site"),
    "stationary_combustion_lpg": _c(1, "liters", {"liters", "kg"}, ["LPG delivery invoices"], "LPG/propane burned on site"),
    "stationary_combustion_diesel": _c(1, "liters", {"liters"}, ["generator fuel purchase receipts", "generator fuel log"], "Diesel burned in stationary equipment (generators)"),
    "process_emissions": _c(1, "kg", {"kg"}, ["process gas purchase records"], "Process gases released on site"),
    "fugitive_refrigerants": _c(1, "kg", {"kg"}, ["refrigerant service / top-up records"], "Refrigerant leakage from owned AC/refrigeration"),
    "mobile_combustion_petrol": _c(1, "liters", {"liters", "km"}, ["fuel card statements", "fuel receipts", "vehicle mileage logs"], "Petrol company-owned/leased vehicles"),
    "mobile_combustion_diesel": _c(1, "liters", {"liters", "km"}, ["fuel card statements", "fuel receipts", "vehicle mileage logs"], "Diesel company-owned/leased vehicles"),
    "mobile_combustion_hybrid": _c(1, "liters", {"liters", "km"}, ["fuel card statements", "fuel receipts", "vehicle mileage logs"], "Hybrid company-owned/leased vehicles (fuel part)"),
    "purchased_electricity": _c(2, "kWh", {"kWh"}, ["electricity bills", "supplier annual consumption statement"], "Purchased grid electricity (incl. heat pumps/electric heating)"),
    "ev_charging_electricity": _c(2, "kWh", {"kWh", "km"}, ["charge-point provider statements", "EV mileage logs"], "Electricity for company EVs charged off-site"),
    "district_heating": _c(2, "kWh", {"kWh"}, ["district heating bills"], "Purchased district heating"),
    "purchased_steam": _c(2, "kWh", {"kWh"}, ["steam supply invoices"], "Purchased steam"),
    "purchased_cooling": _c(2, "kWh", {"kWh"}, ["district cooling invoices"], "Purchased cooling"),
}

UNIT_ALIASES = {
    "kwh": "kWh", "kilowatt hours": "kWh", "kilowatt-hours": "kWh",
    "l": "liters", "litre": "liters", "litres": "liters", "liter": "liters", "liters": "liters",
    "km": "km", "kilometers": "km", "kilometres": "km",
    "kg": "kg", "kilograms": "kg",
}

SCOPE3_HINTS = re.compile(
    r"business travel|commut|flight|air travel|waste|purchased goods|supply chain|"
    r"scope 3|scope3|employee travel|hotel|freight|shipping|upstream|downstream",
    re.I,
)


def category_catalog_text() -> str:
    """Catalog rendered for the task prompt."""
    lines = []
    for cid, c in CATEGORIES.items():
        units = "/".join(sorted(c.allowed_units))
        lines.append(f"- {cid} (Scope {c.scope}, unit {units}): {c.label}; typical documents: {', '.join(c.documents)}")
    return "\n".join(lines)


def normalize_unit(unit: str) -> str:
    return UNIT_ALIASES.get(unit.strip().lower(), unit.strip())


# ---------------------------------------------------------------- period ---

def parse_period(text: str) -> tuple[date, date]:
    """'2025' -> calendar year; 'YYYY-MM-DD/YYYY-MM-DD' -> custom period."""
    text = text.strip()
    if re.fullmatch(r"\d{4}", text):
        y = int(text)
        return date(y, 1, 1), date(y, 12, 31)
    m = re.fullmatch(r"(\d{4}-\d{2}-\d{2})\s*(?:/|to|\.\.)\s*(\d{4}-\d{2}-\d{2})", text)
    if not m:
        raise ValueError(
            f"reporting_period {text!r} must be 'YYYY' or 'YYYY-MM-DD/YYYY-MM-DD'"
        )
    start, end = date.fromisoformat(m.group(1)), date.fromisoformat(m.group(2))
    if end <= start:
        raise ValueError(f"reporting_period end {end} is not after start {start}")
    return start, end


# ------------------------------------------------------------- guardrail ---

def _as_intake(output: TaskOutput) -> IntakeOutput | None:
    if isinstance(output.pydantic, IntakeOutput):
        return output.pydantic
    from my_first_flow.converters import repair_to_model

    return repair_to_model(output.raw, IntakeOutput)


def intake_guardrail(output: TaskOutput):  # returns (bool, Any); unannotated on purpose
    """Send the agent back when the answer needs re-judgment (not just a fix)."""
    intake = _as_intake(output)
    if intake is None:
        return (False, "Return ONE JSON object matching the IntakeOutput schema, no prose.")

    problems: list[str] = []
    ids = [s.source_id for s in intake.emission_sources]
    if len(ids) != len(set(ids)):
        problems.append("source_id values must be unique.")
    for s in intake.emission_sources:
        if s.category not in CATEGORIES:
            hint = " It looks like Scope 3, which is out of scope: drop it." if SCOPE3_HINTS.search(f"{s.category} {s.notes or ''}") else ""
            problems.append(f"Source {s.source_id}: category {s.category!r} is not in the catalog.{hint} Use one of: {', '.join(CATEGORIES)}.")
    covered = {r.source_id for r in intake.data_requirements}
    for s in intake.emission_sources:
        if s.present and s.source_id not in covered:
            problems.append(f"Present source {s.source_id} has no DataRequirement; add one.")
    for r in intake.data_requirements:
        if r.source_id not in ids:
            problems.append(f"DataRequirement references unknown source_id {r.source_id!r}.")
        if not r.document_types:
            problems.append(f"DataRequirement for {r.source_id} lists no document_types.")
    if problems:
        return (False, "Fix these and return the full JSON again:\n- " + "\n- ".join(problems))
    return (True, output.raw)


# ------------------------------------------------------------ enforcement ---

def enforce_rules(
    intake: IntakeOutput,
    period_override: tuple[date, date] | None = None,
) -> tuple[IntakeOutput, list[str]]:
    """Fix the answer so the spec's hard rules hold. Returns (fixed, fixes)."""
    out = intake.model_copy(deep=True)
    fixes: list[str] = []
    questions = list(out.open_questions)

    # Never Scope 3, never an uncatalogued category.
    kept = []
    for s in out.emission_sources:
        cat = CATEGORIES.get(s.category)
        if cat is None:
            fixes.append(f"dropped source {s.source_id}: category {s.category!r} not Scope 1/2 catalog")
            continue
        if s.scope != cat.scope:
            fixes.append(f"{s.source_id}: scope {s.scope} -> {cat.scope} (by category)")
            s.scope = cat.scope  # type: ignore[assignment]
        kept.append(s)
    out.emission_sources = kept
    by_id = {s.source_id: s for s in kept}

    # Requirements only for confirmed sources, scope/unit fixed by category.
    reqs = []
    for r in out.data_requirements:
        src = by_id.get(r.source_id)
        if src is None:
            fixes.append(f"dropped requirement for unknown/removed source {r.source_id}")
            continue
        if not src.present:
            fixes.append(f"dropped requirement for unconfirmed source {r.source_id}")
            continue
        cat = CATEGORIES[src.category]
        unit = normalize_unit(r.expected_unit)
        if unit not in cat.allowed_units:
            fixes.append(f"{r.source_id}: unit {r.expected_unit!r} -> {cat.unit} (category {src.category})")
            unit = cat.unit
        r.expected_unit = unit
        if r.scope != src.scope:
            fixes.append(f"{r.source_id}: requirement scope {r.scope} -> {src.scope}")
            r.scope = src.scope  # type: ignore[assignment]
        reqs.append(r)
    out.data_requirements = reqs

    # Unconfirmed sources must be surfaced, never silently dropped.
    for s in kept:
        if not s.present and not any(s.source_id in q for q in questions):
            questions.append(f"[{s.source_id}] Please confirm whether {CATEGORIES[s.category].label.lower()} applies{f' at {s.site}' if s.site else ''}.")
            fixes.append(f"added open question for unconfirmed source {s.source_id}")

    p = out.profile
    if period_override:
        if (p.reporting_period_start, p.reporting_period_end) != period_override:
            fixes.append(f"reporting period set from input: {period_override[0]}..{period_override[1]}")
        p.reporting_period_start, p.reporting_period_end = period_override
    if p.reporting_period_start and p.reporting_period_end and p.reporting_period_end <= p.reporting_period_start:
        fixes.append("cleared invalid reporting period (end not after start)")
        p.reporting_period_start = p.reporting_period_end = None
    if len(p.sites) > p.site_count:
        fixes.append(f"site_count {p.site_count} -> {len(p.sites)} (sites listed)")
        p.site_count = len(p.sites)

    for missing, q in (
        (not (p.reporting_period_start and p.reporting_period_end), "What reporting period should the footprint cover (calendar year or start/end dates)?"),
        (not p.region, "Which region/state are the sites in? (drives the emission-factor set)"),
        (not p.country, "Which country is the organization in?"),
        (not p.legal_name, "What is the organization's legal name?"),
    ):
        if missing and q not in questions:
            questions.append(q)
    out.open_questions = questions

    covered = {r.source_id for r in reqs if r.required}
    ready = (
        bool(p.reporting_period_start and p.reporting_period_end)
        and bool(p.region)
        and bool(p.country)
        and bool(p.legal_name)
        and any(s.present for s in kept)
        and all(s.source_id in covered for s in kept if s.present)
        and not questions
    )
    if ready != out.ready_for_collection:
        fixes.append(f"ready_for_collection {out.ready_for_collection} -> {ready} (computed)")
    out.ready_for_collection = ready
    return out, fixes
