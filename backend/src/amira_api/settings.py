from functools import lru_cache
import logging
from uuid import UUID

from typing import Annotated

from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from pydantic import Field, SecretStr, field_validator, model_validator

logger = logging.getLogger(__name__)

DEV_SMS_MFA_BYPASS_APP_ENVS = frozenset({"development", "local", "test"})


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "Amira API"
    app_env: str = "development"
    # Development-only: lets an aal1 password session skip SMS MFA. Never enabled in production.
    dev_skip_sms_mfa: bool = False
    admin_user_ids: Annotated[frozenset[UUID], NoDecode] = frozenset()
    resend_api_key: SecretStr | None = None
    invitation_sender_email: str | None = None
    frontend_base_url: str | None = None
    cors_origins: str = "http://localhost:3000"
    database_url: str | None = None
    # Session connection (not the transaction pooler) for LISTEN. Falls back to DATABASE_URL when unset.
    realtime_database_url: str | None = None
    supabase_jwt_issuer: str | None = None
    supabase_jwt_audience: str = "authenticated"
    supabase_publishable_key: SecretStr | None = None
    independent_driver_type_id: UUID | None = None
    company_driver_type_id: UUID | None = None
    email_fallback_secret: SecretStr | None = None
    # Development-only: signs simulated payment checkouts and confirmations. Required for the simulated adapter.
    payment_simulator_secret: SecretStr | None = None
    payment_provider: str = "mercado_pago"
    mercado_pago_access_token: SecretStr | None = None
    mercado_pago_test_seller_id: str | None = None
    mercado_pago_webhook_secret: SecretStr | None = None
    # Server-to-server secret for POST /api/payments/confirm, sent in the X-Amira-Payment-Webhook-Secret header.
    payment_webhook_secret: SecretStr | None = None
    # Supabase Storage for delivery photos. The service-role key is server-side only; never a NEXT_PUBLIC_* value.
    supabase_url: str | None = None
    supabase_service_role_key: SecretStr | None = None
    # The bucket is private and is created by an operator (see backend/README.md), never by code.
    service_evidence_bucket: str = "service-evidence"
    service_evidence_max_bytes: int = Field(default=8 * 1024 * 1024, gt=0)
    service_evidence_url_ttl_seconds: int = Field(default=300, gt=0)
    # The customer's guia de despacho or factura for merchandise services lives in the same private evidence bucket.
    merchandise_document_max_bytes: int = Field(default=5 * 1024 * 1024, gt=0)
    merchandise_document_url_ttl_seconds: int = Field(default=300, gt=0)
    # Chat image attachments use their own private bucket, created by an operator like the one above.
    chat_attachments_bucket: str = "chat-attachments"
    chat_attachment_max_bytes: int = Field(default=5 * 1024 * 1024, gt=0)
    chat_attachment_url_ttl_seconds: int = Field(default=300, gt=0)
    # Customer images on a service request use their own private bucket. It has no default: unset means fail closed.
    request_images_bucket: str | None = None
    request_image_url_ttl_seconds: int = Field(default=300, gt=0)
    # Provider vehicle photos use their own private bucket. No default: unset means fail closed (503).
    vehicle_images_bucket: str | None = None
    vehicle_image_url_ttl_seconds: int = Field(default=300, gt=0)
    # Provider insurance policy PDFs use their own private bucket. No default: unset means fail closed (503).
    insurance_policies_bucket: str | None = None
    insurance_policy_max_bytes: int = Field(default=5 * 1024 * 1024, gt=0)
    insurance_policy_url_ttl_seconds: int = Field(default=300, gt=0)
    # Boleta evidence uses a separate private bucket. No default: unset means fail closed (503).
    tax_evidence_bucket: str | None = None
    activity_certificate_max_bytes: int = Field(default=5 * 1024 * 1024, gt=0)
    tax_evidence_max_bytes: int = Field(default=5 * 1024 * 1024, gt=0)
    tax_evidence_url_ttl_seconds: int = Field(default=300, gt=0)
    # Driver certificate verification through Verifik. The token is server-side only; without it (and without the
    # development simulator) the verification endpoints answer 503.
    verifik_api_token: SecretStr | None = None
    verifik_base_url: str = "https://api.verifik.co"
    # Development-only: the simulated verifier, allowed only when APP_ENV is set explicitly to development, local or test.
    verifik_simulator: bool = False
    # Development-only demo: every submission calls the Verifik sandbox with its sample certificate and is taken as the
    # driver's own, so it is verified. Needs VERIFIK_API_TOKEN (a sandbox token) and APP_ENV development/local/test.
    verifik_sandbox_demo: bool = False
    # Official certificate PDFs returned by Verifik live in their own private bucket. No default: unset means fail closed.
    driver_certificates_bucket: str | None = None
    driver_certificate_url_ttl_seconds: int = Field(default=300, gt=0)
    service_claim_window_hours: int = Field(default=24, gt=0)
    # Platform commission withheld from each payout, as a whole percent of the gross payment (0 to 99).
    payout_commission_percent: int = Field(default=15, ge=0, lt=100)
    # Issuer of the simulated commission invoices. Demo values by default; the real legal identity is set per deployment.
    amira_legal_name: str = "[DEMO] Amira SpA"
    amira_tax_id: str = "76.000.000-0"

    @field_validator("admin_user_ids", mode="before")
    @classmethod
    def parse_admin_user_ids(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        try:
            return frozenset(UUID(part.strip()) for part in value.split(",") if part.strip())
        except ValueError:
            raise RuntimeError("ADMIN_USER_IDS must contain comma-separated UUIDs.") from None

    @property
    def allowed_origins(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def dev_sms_mfa_bypass_active(self) -> bool:
        # Enforced here as well as in the validator: model_construct skips validation, so the auth path must
        # not rely on it. An unset APP_ENV (default 'development') never activates the bypass.
        return (
            self.dev_skip_sms_mfa
            and "app_env" in self.model_fields_set
            and self.app_env.strip().lower() in DEV_SMS_MFA_BYPASS_APP_ENVS
        )

    @model_validator(mode="after")
    def fail_closed_dev_sms_mfa_bypass_outside_allowlist(self) -> "Settings":
        # Fail closed: an unset APP_ENV (which defaults to an allowlisted value) and any value outside the
        # allowlist (including typos and empty values) refuse the bypass.
        # RuntimeError, not ValueError: pydantic wraps ValueError and echoes every input
        # (including DATABASE_URL) into the traceback, which would leak secrets into logs.
        if self.dev_skip_sms_mfa:
            if "app_env" not in self.model_fields_set:
                raise RuntimeError("DEV_SKIP_SMS_MFA requires APP_ENV to be set explicitly to development, local or test.")
            if self.app_env.strip().lower() not in DEV_SMS_MFA_BYPASS_APP_ENVS:
                allowed = ", ".join(sorted(DEV_SMS_MFA_BYPASS_APP_ENVS))
                raise RuntimeError(f"DEV_SKIP_SMS_MFA requires APP_ENV to be one of: {allowed}.")
        return self


def warn_if_dev_sms_mfa_bypass_active(settings: Settings) -> None:
    if settings.dev_sms_mfa_bypass_active:
        logger.warning("DEV_SKIP_SMS_MFA is enabled: aal1 password sessions skip SMS MFA. Development only.")


@lru_cache
def get_settings() -> Settings:
    return Settings()
