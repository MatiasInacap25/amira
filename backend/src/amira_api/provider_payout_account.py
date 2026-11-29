"""Provider-owned payout account registration (simulated rail).

The first account of a profile is active at once when its holder RUT matches the profile RUT. Any later change is
saved as ``pending`` and only the admin review (``admin.review``) makes it the account that receives payouts.
"""

from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from amira_api.clock import as_utc, utc_now
from amira_api.models import CuentaDesembolso, Perfil
from amira_api.provider_profile_schemas import (
    PAYOUT_BANKS,
    PayoutAccountView,
    ProviderPayoutAccountUpdate,
    ProviderPayoutAccountView,
)
from amira_api.provider_tax import provider_tax_identity

SIMULATED_PROVIDER = "simulated"


def rut_key(value: str | None) -> str:
    """Comparable form of a RUT, tolerant of dots, dashes and case (same rule as the admin review)."""
    return value.strip().replace(".", "").replace("-", "").lower() if value else ""


def profile_rut(profile: Perfil) -> str | None:
    return provider_tax_identity(profile)[1]


def _view(account: CuentaDesembolso) -> PayoutAccountView:
    number = account.account_number or ""
    return PayoutAccountView(
        bank=account.bank_name,
        account_type=account.account_type,
        account_number_masked=f"****{number[-4:]}" if number else "",
        holder_rut=account.holder_rut,
        status=account.registration_status,
        payouts_enabled=account.payouts_enabled,
        created_at=as_utc(account.created_at),
        updated_at=as_utc(account.updated_at),
    )


def _accounts(session: Session, profile: Perfil) -> list[CuentaDesembolso]:
    return list(session.scalars(
        select(CuentaDesembolso)
        .where(CuentaDesembolso.profile_id == profile.id, CuentaDesembolso.registration_status != "replaced")
        .order_by(CuentaDesembolso.created_at.desc(), CuentaDesembolso.id.desc())
    ))


def payout_account_view(session: Session, profile: Perfil) -> ProviderPayoutAccountView:
    accounts = _accounts(session, profile)
    latest = accounts[0] if accounts else None
    active = next((a for a in accounts if a.registration_status == "active" and a.payouts_enabled), None)
    return ProviderPayoutAccountView(
        profile_rut=profile_rut(profile),
        banks=list(PAYOUT_BANKS),
        account=_view(latest) if latest else None,
        active_account=_view(active) if active is not None and active is not latest else None,
    )


def save_payout_account(session: Session, profile: Perfil, update: ProviderPayoutAccountUpdate) -> None:
    """Stage the new account in the caller's transaction (the profile row is already locked)."""
    existing = _accounts(session, profile)
    first = not existing
    active_now = first and rut_key(update.holder_rut) == rut_key(profile_rut(profile))
    for account in existing:
        if account.registration_status == "pending":
            account.registration_status = "replaced"
            account.payouts_enabled = False
    session.add(CuentaDesembolso(
        id=uuid4(),
        profile_id=profile.id,
        provider=SIMULATED_PROVIDER,
        provider_account_id=f"sim_acct_{uuid4().hex}",
        registration_status="active" if active_now else "pending",
        holder_rut=update.holder_rut,
        bank_name=update.bank,
        account_type=update.account_type,
        account_number=update.account_number,
        payouts_enabled=active_now,
        created_at=utc_now(),
    ))
    session.flush()
