"""Request and response models for the provider profile settings routes."""

from datetime import date, datetime
import re
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

DESCRIPTION_MAX_LENGTH = 2000
NAME_MAX_LENGTH = 160
SERVICE_TYPE_IDS_MAX_LENGTH = 50
# Chilean commune codes (Comunas.Codigo) are exactly 5 digits; models.py enforces the same format in ck_commune_code_format.
COMMUNE_CODE_LENGTH = 5
COMMUNE_CODE_PATTERN = r"^[0-9]{5}$"


class ProviderProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # description, commune_code and service_type_ids have no defaults: an omitted field is a 422, never an implicit clear.
    # Explicit null (description, commune_code) and [] (service_type_ids) remain valid draft saves.
    description: str | None = Field(max_length=DESCRIPTION_MAX_LENGTH)
    commune_code: str | None = Field(
        max_length=COMMUNE_CODE_LENGTH,
        pattern=COMMUNE_CODE_PATTERN,
    )
    service_type_ids: list[UUID] = Field(max_length=SERVICE_TYPE_IDS_MAX_LENGTH)
    name: str | None = Field(default=None, max_length=NAME_MAX_LENGTH)

    # mode="before" strips first, so the length bounds in Field measure the stored text, not the padded input.
    @field_validator("description", mode="before")
    @classmethod
    def _blank_description_is_absent(cls, value: object) -> object:
        if value is None or not isinstance(value, str):
            return value
        return value.strip() or None

    @field_validator("name", mode="before")
    @classmethod
    def _name_must_not_be_blank(cls, value: object) -> object:
        if value is None or not isinstance(value, str):
            return value
        if not value.strip():
            raise ValueError("name must not be blank")
        return value.strip()


class ProviderProfileView(BaseModel):
    name: str
    kind: Literal["company", "independent_driver"]
    description: str | None
    commune_code: str | None
    service_type_ids: list[UUID]
    published: bool
    missing: list[Literal["description", "commune", "service_types", "driver_verification", "tax_verification", "boleta_enablement", "contract", "insurance"]]


TaxReviewStatus = Literal["pending", "verified", "rejected"]

TAX_FIELD_MESSAGES = {
    "legal_name": "Ingresa la razón social.",
    "activity_code": "Ingresa un código de giro de seis dígitos.",
    "activity_description": "Ingresa una descripción del giro de hasta 200 caracteres.",
    "tax_address": "Ingresa una dirección tributaria de hasta 200 caracteres.",
    "tax_commune_code": "Selecciona una comuna tributaria válida.",
    "activity_start_date": "Ingresa una fecha de inicio de actividades válida y no futura.",
    "declares_active_activities": "Debes declarar que tienes inicio de actividades vigente en el SII.",
    "boleta_enabled_declared": "Debes declarar que estás habilitado para emitir boleta electrónica en el SII.",
}


class ProviderTaxDataUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    legal_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)] | None = None
    activity_code: str = Field(pattern=r"^[0-9]{6}$")
    activity_description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    tax_address: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    tax_commune_code: str = Field(pattern=COMMUNE_CODE_PATTERN)
    activity_start_date: date
    declares_active_activities: Literal[True]
    boleta_enabled_declared: Literal[True]

    @field_validator("activity_start_date", mode="before")
    @classmethod
    def _iso_date_only(cls, value: object) -> date:
        if not isinstance(value, str) or re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value) is None:
            raise ValueError("Expected an ISO calendar date.")
        return date.fromisoformat(value)

    @field_validator("declares_active_activities", "boleta_enabled_declared", mode="before")
    @classmethod
    def _explicit_true_only(cls, value: object) -> bool:
        if value is not True:
            raise ValueError("Expected a true declaration.")
        return True


class ProviderTaxDataView(BaseModel):
    legal_name: str | None
    tax_id: str | None
    activity_code: str | None
    activity_description: str | None
    tax_address: str | None
    tax_commune_code: str | None
    activity_start_date: date | None
    declares_active_activities: bool
    boleta_enabled_declared: bool
    boleta_enabled_declared_at: datetime | None
    has_activity_certificate: bool
    activity_certificate_uploaded_at: datetime | None
    has_evidence: bool
    evidence_uploaded_at: datetime | None
    status: TaxReviewStatus | None
    rejection_reason: str | None
    reviewed_at: datetime | None


class TaxEvidenceUrl(BaseModel):
    url: str
    expires_in: int
    kind: Literal["pdf", "image"]


PAYOUT_BANKS = (
    "Banco de Chile", "Banco Estado", "Banco Santander", "Banco BCI", "Scotiabank", "Banco Itaú", "Banco Security",
    "Banco Falabella", "Banco Ripley", "Banco Consorcio", "Banco BICE", "Banco Internacional", "Coopeuch",
    "Mercado Pago", "Tenpo",
)
PayoutAccountType = Literal["corriente", "vista", "ahorro"]
PayoutAccountStatus = Literal["pending", "active", "rejected", "disabled"]

PAYOUT_FIELD_MESSAGES = {
    "bank": "Selecciona un banco de la lista.",
    "account_type": "Selecciona un tipo de cuenta válido.",
    "account_number": "Ingresa un número de cuenta de 4 a 20 dígitos.",
    "holder_rut": "Ingresa un RUT chileno válido.",
}


class ProviderPayoutAccountUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bank: Literal[PAYOUT_BANKS]  # type: ignore[valid-type]
    account_type: PayoutAccountType
    account_number: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9]{4,20}$")]
    holder_rut: str

    @field_validator("holder_rut")
    @classmethod
    def _valid_rut(cls, value: str) -> str:
        from amira_api.account_schemas import AccountProvisionRequest

        return AccountProvisionRequest.normalize_rut(value)


class PayoutAccountView(BaseModel):
    bank: str | None
    account_type: str | None
    account_number_masked: str
    holder_rut: str | None
    status: PayoutAccountStatus
    payouts_enabled: bool
    created_at: datetime
    updated_at: datetime


class ProviderPayoutAccountView(BaseModel):
    profile_rut: str | None
    banks: list[str]
    account: PayoutAccountView | None
    # The account that still receives payouts while a newer one waits for admin approval.
    active_account: PayoutAccountView | None
