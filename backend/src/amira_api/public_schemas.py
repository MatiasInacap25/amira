"""Explicit response models for marketplace browsing and quote requests."""

from datetime import datetime, UTC
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError, ValidatorFunctionWrapHandler, field_validator
from pydantic_core import PydanticCustomError


def _to_camel(value: str) -> str:
    first, *rest = value.split("_")
    return first + "".join(part.capitalize() for part in rest)


class PublicResponse(BaseModel):
    model_config = ConfigDict(alias_generator=_to_camel, populate_by_name=True)


class PublicProviderService(PublicResponse):
    service_type_id: UUID
    name: str


class PublicProfileService(PublicProviderService):
    # Lets the request form adapt to the type (a tow request asks for the vehicle instead of cargo data).
    slug: str | None = None


class PublicServiceItem(PublicResponse):
    profile_id: UUID
    provider_name: str
    category: str
    description: str | None
    location: str | None
    commune_code: str | None = None
    commune_name: str | None = None
    region_name: str | None = None
    logo_url: str | None = None
    services: list[PublicProviderService]


class PublicServiceType(PublicResponse):
    id: UUID
    slug: str
    name: str


class PublicServiceTypePage(PublicResponse):
    items: list[PublicServiceType]


class PublicServicePage(PublicResponse):
    items: list[PublicServiceItem]
    total: int
    limit: int
    offset: int


class PublicRouteStop(PublicResponse):
    stop_number: int
    estimated_at: datetime | None


class PublicSharedRoute(PublicResponse):
    total_weight: float | None
    total_volume: float | None
    remaining_weight: float | None
    remaining_volume: float | None
    trip_id: UUID
    profile_id: UUID
    provider_name: str
    origin: str
    destination: str
    origin_commune_code: str | None = None
    destination_commune_code: str | None = None
    departure_at: datetime | None
    stops: list[PublicRouteStop]


class PublicSharedRoutePage(PublicResponse):
    items: list[PublicSharedRoute]
    total: int
    limit: int
    offset: int


class PublicProviderDriver(PublicResponse):
    first_name: str
    last_name: str
    is_owner: bool


class PublicProviderVehicle(PublicResponse):
    brand: str
    model: str
    year: int | None
    maximum_weight: Decimal | None


class PublicProviderRating(PublicResponse):
    rating: int
    comment: str | None
    created_at: datetime


class PublicProviderRatingSummary(PublicResponse):
    average_rating: float | None
    rating_count: int
    recent: list[PublicProviderRating]


class PublicProviderProfile(PublicResponse):
    profile_id: UUID
    provider_name: str
    kind: Literal["company", "independent_driver"]
    description: str | None
    location: str | None
    commune_code: str | None = None
    commune_name: str | None = None
    region_name: str | None = None
    owner_name: str
    drivers: list[PublicProviderDriver]
    services: list[PublicProfileService]
    vehicles: list[PublicProviderVehicle]
    ratings: PublicProviderRatingSummary


class ServiceRequestCreate(BaseModel):
    model_config = ConfigDict(
        alias_generator=_to_camel,
        populate_by_name=True,
        extra="forbid",
        str_strip_whitespace=True,
    )

    profile_id: UUID
    service_type_id: UUID
    origin_commune_code: str = Field(pattern=r"^\d{5}$")
    destination_commune_code: str = Field(pattern=r"^\d{5}$")
    origin: str = Field(min_length=1, max_length=300)
    destination: str = Field(min_length=1, max_length=300)
    requested_at: datetime | None = None
    estimated_weight: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    package_count: int | None = Field(default=None, strict=True, ge=1, le=2_147_483_647)
    estimated_volume: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=3)
    description: str | None = Field(default=None, max_length=4000)
    cargo_measurements: str | None = Field(default=None, max_length=2000)
    towed_vehicle_make: str | None = Field(default=None, max_length=60)
    towed_vehicle_model: str | None = Field(default=None, max_length=60)
    towed_vehicle_plate: str | None = Field(default=None, max_length=10)
    accepts_sharing: bool = False
    # Joining a shared trip: origin and destination are then the customer's pickup and delivery addresses.
    requested_trip_id: UUID | None = None

    @field_validator("estimated_weight", "estimated_volume", mode="wrap")
    @classmethod
    def estimated_dimensions_must_fit_precision(cls, value, handler: ValidatorFunctionWrapHandler, info):
        try:
            return handler(value)
        except ValidationError:
            label = "El peso estimado (kg)" if info.field_name == "estimated_weight" else "El volumen estimado (m³)"
            raise PydanticCustomError("estimated_dimension_invalid", f"{label} debe ser un número válido no negativo.") from None

    @field_validator("package_count", mode="wrap")
    @classmethod
    def package_count_must_be_positive(cls, value, handler: ValidatorFunctionWrapHandler):
        try:
            return handler(value)
        except ValidationError:
            raise PydanticCustomError("package_count_invalid", "Ingresa un número entero válido de bultos (al menos uno).") from None

    @field_validator("requested_at")
    @classmethod
    def requested_at_must_have_timezone(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise PydanticCustomError("requested_at_timezone", "La fecha solicitada debe incluir zona horaria.")
        if value is not None and value < datetime.now(UTC):
            raise PydanticCustomError("requested_at_past", "La fecha solicitada no puede estar en el pasado.")
        return value


class ServiceRequestCreated(PublicResponse):
    request_id: UUID
    status: str


class ProviderRequestCounts(PublicResponse):
    pending: int
    accepted: int
    rejected: int


class ProviderRequestItem(PublicResponse):
    request_id: UUID
    status: str
    origin: str | None
    destination: str | None
    requested_at: datetime | None
    created_at: datetime
    estimated_weight: Decimal | None
    estimated_volume: Decimal | None
    description: str | None
    cargo_measurements: str | None
    towed_vehicle_make: str | None = None
    towed_vehicle_model: str | None = None
    towed_vehicle_plate: str | None = None
    service_name: str
    chat_id: UUID | None
    origin_commune_code: str | None = None
    origin_commune_name: str | None = None
    origin_region_name: str | None = None
    destination_commune_code: str | None = None
    destination_commune_name: str | None = None
    destination_region_name: str | None = None
    is_exclusive: bool = False
    requested_trip_id: UUID | None = None
    customer_first_name: str
    # Shared with the provider only after acceptance; see the customer name policy in the inbox task.
    customer_last_name: str | None = None


class ProviderRequestPage(PublicResponse):
    items: list[ProviderRequestItem]
    total: int
    limit: int
    offset: int
    counts: ProviderRequestCounts


class ProviderRequestDecision(PublicResponse):
    request_id: UUID
    status: str
    chat_id: UUID | None


class ProviderServiceDriverAssignmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", alias_generator=_to_camel, populate_by_name=True)
    driver_id: UUID


class ProviderServiceDriverAssignment(PublicResponse):
    service_id: UUID
    driver_id: UUID
