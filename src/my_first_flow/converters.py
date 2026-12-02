"""A converter that repairs bad JSON locally before asking the LLM again.

crewai calls ``converter_cls`` when a task's raw answer does not parse into its
``output_pydantic`` model. The default Converter goes straight to another LLM
call; this one first strips code fences / prose and repairs the JSON
(json_repair), and only then falls back to the LLM-based conversion. If even
that fails, crewai returns the raw text instead of raising, and the flow
raises a clear error.
"""

from __future__ import annotations

import re
from typing import Any

import json_repair
from pydantic import BaseModel, ValidationError

from crewai.utilities.converter import Converter

_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.S)


def repair_to_model(text: Any, model: type[BaseModel]) -> BaseModel | None:
    if isinstance(text, model):
        return text
    if isinstance(text, BaseModel):
        text = text.model_dump_json()
    if not isinstance(text, str) or not text.strip():
        return None
    m = _FENCE.search(text)
    candidate = m.group(1) if m else text
    start = candidate.find("{")
    if start > 0:
        candidate = candidate[start:]
    try:
        obj = json_repair.repair_json(candidate, return_objects=True)
    except Exception:
        return None
    if not isinstance(obj, dict):
        return None
    try:
        return model.model_validate(obj)
    except ValidationError:
        return None


class RepairingConverter(Converter):
    def to_pydantic(self, current_attempt: int = 1) -> BaseModel:
        repaired = repair_to_model(self.text, self.model)
        if repaired is not None:
            return repaired
        return super().to_pydantic(current_attempt)

    async def ato_pydantic(self, current_attempt: int = 1) -> BaseModel:
        repaired = repair_to_model(self.text, self.model)
        if repaired is not None:
            return repaired
        return await super().ato_pydantic(current_attempt)

    def to_json(self, current_attempt: int = 1):
        repaired = repair_to_model(self.text, self.model)
        if repaired is not None:
            return repaired.model_dump_json()
        return super().to_json(current_attempt)
