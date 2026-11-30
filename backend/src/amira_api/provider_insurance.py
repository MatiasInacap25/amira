"""Insurance policy rules: when a policy counts toward publishing and when its expiry deserves a warning."""

from datetime import date
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from amira_api.clock import utc_now
from amira_api.models import PolizaSeguro

SANTIAGO = ZoneInfo("America/Santiago")
EXPIRY_WARNING_DAYS = 30
COVERAGE_TYPES = ("responsabilidad_civil", "carga")


def chile_today() -> date:
    return utc_now().astimezone(SANTIAGO).date()


def policy_counts(policy: PolizaSeguro, today: date) -> bool:
    return policy.status == "approved" and policy.valid_from <= today <= policy.valid_to


def counting_policies(session: Session, profile_id: UUID, today: date | None = None) -> list[PolizaSeguro]:
    today = today or chile_today()
    return list(session.execute(
        select(PolizaSeguro).where(
            PolizaSeguro.profile_id == profile_id,
            PolizaSeguro.status == "approved",
            PolizaSeguro.valid_from <= today,
            PolizaSeguro.valid_to >= today,
        ).order_by(PolizaSeguro.valid_to.desc())
    ).scalars())


def has_counting_policy(session: Session, profile_id: UUID) -> bool:
    return bool(counting_policies(session, profile_id))


def days_until_expiry(session: Session, profile_id: UUID) -> int | None:
    """Days left of the counting policy that lasts longest, when that is 30 or fewer; None when there is no warning."""
    today = chile_today()
    policies = counting_policies(session, profile_id, today)
    if not policies:
        return None
    days = (policies[0].valid_to - today).days
    return days if days <= EXPIRY_WARNING_DAYS else None
