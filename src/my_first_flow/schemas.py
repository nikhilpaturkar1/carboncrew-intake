"""Handoff contract between the Intake Coordinator and the Data Collector.

Mirrors the CarbonCrew spec. Fields the spec makes conditional on the interview
(region, reporting period, legal name, country) are Optional so that "unknown"
can be expressed honestly instead of invented; the flow then forces
``ready_for_collection`` to False.
"""

from datetime import date
from typing import List, Literal, Optional

from pydantic import BaseModel, Field


class EmissionSource(BaseModel):
    source_id: str = Field(description="Unique id, e.g. 'S1-gas-hq'.")
    scope: Literal[1, 2]
    category: str = Field(
        description="One of the category ids in the catalog given in the task."
    )
    site: Optional[str] = None
    present: bool = Field(description="Confirmed present at this organization.")
    notes: Optional[str] = None


class DataRequirement(BaseModel):
    source_id: str = Field(description="FK to EmissionSource.source_id.")
    document_types: List[str]
    expected_unit: str = Field(description="e.g. kWh, liters, km, kg.")
    scope: Literal[1, 2]
    required: bool = Field(description="True = needed for a valid footprint.")


class OrganizationProfile(BaseModel):
    legal_name: Optional[str] = None
    country: Optional[str] = None
    region: Optional[str] = None
    reporting_period_start: Optional[date] = None
    reporting_period_end: Optional[date] = None
    sector: Optional[str] = None
    employee_count: Optional[int] = None
    site_count: int = 0
    sites: List[str] = Field(default_factory=list)


class IntakeOutput(BaseModel):
    profile: OrganizationProfile
    emission_sources: List[EmissionSource] = Field(default_factory=list)
    data_requirements: List[DataRequirement] = Field(default_factory=list)
    open_questions: List[str] = Field(default_factory=list)
    ready_for_collection: bool = False
