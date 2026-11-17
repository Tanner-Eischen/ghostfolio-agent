"""Validated settings shared by chat, saved configuration, and evaluations."""

from pydantic import BaseModel, ConfigDict, Field


class VerificationConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fact_checking: bool = True
    hallucination_detection: bool = True
    confidence_scoring: bool = True
    hitl_enabled: bool = False
    confidence_threshold: float = Field(default=70, ge=0, le=100)
    strict_mode: bool = False
