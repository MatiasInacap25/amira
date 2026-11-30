"""Request and response models for the provider contract and insurance policy routes."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

CoverageType = Literal["responsabilidad_civil", "carga"]
PolicyStatus = Literal["pending", "approved", "rejected"]


class ContractAcceptance(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: str


class ContractView(BaseModel):
    version: str
    title: str
    body: str
    notice: str
    accepted: bool
    accepted_at: datetime | None


class InsurancePolicyView(BaseModel):
    id: UUID
    insurer: str
    policy_number: str
    coverage_type: CoverageType
    insured_amount: int
    valid_from: date
    valid_to: date
    status: PolicyStatus
    rejection_reason: str | None
    expired: bool
    counts: bool
    created_at: datetime


class InsurancePolicyList(BaseModel):
    policies: list[InsurancePolicyView]
    # Days left of the counting policy that lasts longest, only when 30 or fewer.
    expires_in_days: int | None


class PolicyPdfUrl(BaseModel):
    url: str
    expires_in: int
