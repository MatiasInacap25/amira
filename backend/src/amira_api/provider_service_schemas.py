"""Response models for contracted-service queries shared by the provider and customer routes.

Responses never carry contact details (phone, email, RUT): the counterpart is named only.
"""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from amira_api.public_schemas import PublicResponse, _to_camel

ServiceStatus = Literal["confirmed", "in_progress", "completed", "disputed", "cancelled"]


class ServiceListItem(PublicResponse):
    service_id: UUID
    status: ServiceStatus
    service_type_name: str
    service_at: datetime | None
    amount: int | None
    # Any ISO 4217 code, as stored on the accepted quotation. A narrower type would fail the whole page on one row.
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    origin_commune: str | None
    destination_commune: str | None
    is_exclusive: bool
    counterpart_name: str
    assignment_count: int


class ServicePage(PublicResponse):
    items: list[ServiceListItem]
    total: int
    limit: int
    offset: int


class ServiceAssignment(PublicResponse):
    driver_id: UUID
    driver_first_name: str
    vehicle_id: UUID
    vehicle_label: str
    plate: str


class ServiceCancellation(PublicResponse):
    cancelled_at: datetime
    cancelled_by: Literal["customer", "provider", "admin"]
    refunded_amount: float
    retained_amount: float
    currency: Literal["CLP"] = "CLP"
    simulated: bool = True


class AmountBreakdownView(PublicResponse):
    """IVA breakdown of the service amount, in whole CLP. The commission fields are provider-only: null for customers."""

    total: int
    net: int
    iva: int
    commission: int | None = None
    commission_net: int | None = None
    commission_iva: int | None = None
    carrier_amount: int | None = None


class CustomerServiceRating(PublicResponse):
    rating: int
    comment: str | None
    created_at: datetime


class TowedVehicleView(PublicResponse):
    make: str | None
    model: str | None
    plate: str


class ServiceDetail(ServiceListItem):
    chat_id: UUID
    description: str | None
    # Full location of the service. Only the two parties of the service can read the detail.
    origin_region: str | None = None
    destination_region: str | None = None
    origin_address: str | None = None
    destination_address: str | None = None
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
    payout_deadline_at: datetime | None
    viewer_role: Literal["customer", "provider"]
    can_cancel: bool = False
    cancellation: ServiceCancellation | None = None
    can_manage: bool
    # True when the viewer is one of the drivers assigned to the service. Always false for customers.
    viewer_assigned: bool
    # True once the completion photo exists. The storage key and the signed URL are never part of any response.
    delivery_photo_available: bool
    # "Transporte de mercadería" services need the customer's tax document before they can start. Key and URL never leave the server.
    # False for service types without a carta de porte (tow); the UI hides that section.
    waybill_required: bool = True
    towed_vehicle: TowedVehicleView | None = None
    merchandise_document_required: bool = False
    merchandise_document_uploaded_at: datetime | None = None
    # Customer-only: the consent time and the claim state. Providers always get false for the actions.
    customer_consent_at: datetime | None
    claim_open: bool
    can_claim: bool
    can_consent: bool
    assignments: list[ServiceAssignment]
    # Provider-only: the shared trip this service is linked to, or null. Customers always get null.
    shared_trip_id: UUID | None = None
    # Null when the service has no amount. Nothing is stored: the breakdown is computed from the amount.
    amount_breakdown: AmountBreakdownView | None = None
    # Customer-only: the customer's rating of this service, or null when not rated. Always null for providers.
    rating: CustomerServiceRating | None = None


class DeliveryPhotoUrl(PublicResponse):
    url: str
    expires_at: datetime


class ServiceLocationInput(BaseModel):
    """GPS position sent by the driver's browser. Bounds reject bad input before any row is written."""

    model_config = ConfigDict(extra="forbid", alias_generator=_to_camel, populate_by_name=True)

    latitude: float = Field(ge=-90, le=90, allow_inf_nan=False)
    longitude: float = Field(ge=-180, le=180, allow_inf_nan=False)
    # Meters. Anything above 100 km is not a useful GPS accuracy, so it is refused.
    accuracy: float | None = Field(default=None, ge=0, le=100000, allow_inf_nan=False)


class ServiceLocation(PublicResponse):
    latitude: float
    longitude: float
    accuracy: float | None
    updated_at: datetime


class AssignmentDriverOption(PublicResponse):
    driver_id: UUID
    first_name: str
    last_name: str
    # True only for the owner's own independent driver row.
    is_owner: bool
    # False while the driver's certificates are not verified; such a driver cannot be assigned.
    verified: bool


class AssignmentVehicleOption(PublicResponse):
    vehicle_id: UUID
    vehicle_label: str
    plate: str


class AssignmentOptions(PublicResponse):
    drivers: list[AssignmentDriverOption]
    vehicles: list[AssignmentVehicleOption]


class ServiceAssignmentPair(BaseModel):
    model_config = ConfigDict(extra="forbid", alias_generator=_to_camel, populate_by_name=True)

    driver_id: UUID
    vehicle_id: UUID


class ServiceAssignmentsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", alias_generator=_to_camel, populate_by_name=True)

    assignments: list[ServiceAssignmentPair] = Field(min_length=1)
    confirm_same_day_conflicts: bool = False

    @model_validator(mode="after")
    def drivers_and_vehicles_are_unique(self) -> "ServiceAssignmentsUpdate":
        drivers = [pair.driver_id for pair in self.assignments]
        vehicles = [pair.vehicle_id for pair in self.assignments]
        if len(set(drivers)) != len(drivers):
            raise ValueError("Each driver can be assigned only once per service.")
        if len(set(vehicles)) != len(vehicles):
            raise ValueError("Each vehicle can be assigned only once per service.")
        return self


class SameDayConflict(PublicResponse):
    driver_id: UUID
    service_id: UUID
    service_at: datetime | None


class SameDayConflictResponse(PublicResponse):
    detail: str
    conflicts: list[SameDayConflict]
