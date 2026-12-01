"""Relational mapping of the approved Amira ERD.

Python names are English; ``mapped_column`` preserves the Spanish physical
names used by the source diagram. This module defines persistence only and
does not implement marketplace workflows.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    JSON,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    """Shared SQLAlchemy metadata for Alembic and structural tests."""

    type_annotation_map = {dict[str, Any]: JSONB}


class AdminAuditLog(Base):
    __tablename__ = "admin_audit_log"
    __table_args__ = (Index("ix_admin_audit_log_created_at", "created_at", "id"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    # Record the Supabase subject even when the admin has no marketplace account.
    admin_user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(80), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(128), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(500))
    before: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True).with_variant(JSONB(none_as_null=True), "postgresql"))
    after: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True).with_variant(JSONB(none_as_null=True), "postgresql"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class Region(Base):
    __tablename__ = "Regiones"
    __table_args__ = (
        CheckConstraint("\"Codigo\" ~ '^[0-9]{2}$'", name="ck_region_code_format"),
        CheckConstraint('"Orden" > 0', name="ck_region_order_positive"),
        UniqueConstraint("Nombre", name="uq_regiones_nombre"),
    )

    code: Mapped[str] = mapped_column("Codigo", String(2), primary_key=True)
    name: Mapped[str] = mapped_column("Nombre", String(120), nullable=False)
    order: Mapped[int] = mapped_column("Orden", SmallInteger, nullable=False)

    communes: Mapped[list[Commune]] = relationship(back_populates="region")


class Commune(Base):
    __tablename__ = "Comunas"
    __table_args__ = (
        CheckConstraint("\"Codigo\" ~ '^[0-9]{5}$'", name="ck_commune_code_format"),
        UniqueConstraint("Codigo_Region", "Nombre", name="uq_comunas_region_nombre"),
        Index("ix_comunas_codigo_region", "Codigo_Region"),
    )

    code: Mapped[str] = mapped_column("Codigo", String(5), primary_key=True)
    region_code: Mapped[str] = mapped_column("Codigo_Region", ForeignKey("Regiones.Codigo", ondelete="RESTRICT"), nullable=False)
    name: Mapped[str] = mapped_column("Nombre", String(120), nullable=False)

    region: Mapped[Region] = relationship(back_populates="communes")


class Usuario(Base):
    __tablename__ = "Usuario"
    __table_args__ = (
        # Regex CHECKs (RUT, phone) use PostgreSQL's ~ operator and live in migration 20261010_0005.
        Index("uq_usuario_rut", text('"Rut"'), unique=True, postgresql_where=text('"Rut" IS NOT NULL')),
        Index("uq_usuario_correo_normalizado", func.lower(func.btrim(text('"Correo"'))), unique=True),
    )

    id: Mapped[UUID] = mapped_column("ID", Uuid(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    blocked_at: Mapped[datetime | None] = mapped_column("Fecha_Bloqueo", DateTime(timezone=True))
    blocked_reason: Mapped[str | None] = mapped_column("Motivo_Bloqueo", String(500))
    auth_user_id: Mapped[UUID] = mapped_column("ID_Auth_Supabase", Uuid(as_uuid=True), nullable=False, unique=True)
    first_name: Mapped[str] = mapped_column("Nombre", String(120), nullable=False)
    last_name: Mapped[str] = mapped_column("Apellido", String(120), nullable=False)
    email: Mapped[str] = mapped_column("Correo", String(320), nullable=False)
    national_id: Mapped[str | None] = mapped_column("Rut", String(16))
    birth_date: Mapped[date | None] = mapped_column("fecha_nacimiento", Date)
    phone: Mapped[str | None] = mapped_column("Telefono", String(32))
    role_id: Mapped[UUID] = mapped_column("ID_Rol", ForeignKey("Rol_Usuario.ID", ondelete="RESTRICT"), nullable=False, index=True)
    registered_at: Mapped[datetime] = mapped_column("Fecha_registro", DateTime(timezone=True), nullable=False, server_default=func.now())

    role: Mapped[RolUsuario] = relationship(back_populates="users")
    profiles: Mapped[list[Perfil]] = relationship(back_populates="owner")
    driver_record: Mapped[Conductor | None] = relationship(back_populates="user", uselist=False)
    identity_verifications: Mapped[list[VerificacionIdentidad]] = relationship(back_populates="user")
    form_requests: Mapped[list[FormularioServicio]] = relationship(back_populates="customer", foreign_keys="FormularioServicio.customer_id")
    messages: Mapped[list[Mensaje]] = relationship(back_populates="sender", foreign_keys="Mensaje.user_id")
    chat_memberships: Mapped[list[ChatParticipante]] = relationship(back_populates="user")
    ratings: Mapped[list[Valoracion]] = relationship(back_populates="author", foreign_keys="Valoracion.user_id")
    claims: Mapped[list[Reclamo]] = relationship(back_populates="customer")


class RolUsuario(Base):
    __tablename__ = "Rol_Usuario"
    __table_args__ = (
        UniqueConstraint("code", name="uq_rol_usuario_code"),
        CheckConstraint("code IN ('client', 'company_owner', 'company_driver', 'independent_driver', 'demo_fixture')", name="ck_rol_usuario_code_allowed"),
    )

    id: Mapped[UUID] = mapped_column("ID", Uuid(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    name: Mapped[str] = mapped_column("Rol", String(80), nullable=False, unique=True)
    code: Mapped[str] = mapped_column("code", String(64), nullable=False)
    users: Mapped[list[Usuario]] = relationship(back_populates="role")


class TipoConductor(Base):
    __tablename__ = "Tipo_Conductor"

    id: Mapped[UUID] = mapped_column("ID", Uuid(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    name: Mapped[str] = mapped_column("Rol", String(80), nullable=False, unique=True)
    drivers: Mapped[list[Conductor]] = relationship(back_populates="type")


class RolPerfil(Base):
    __tablename__ = "Rol_Perfil"
    __table_args__ = (
        UniqueConstraint("code", name="uq_rol_perfil_code"),
        CheckConstraint("code IN ('company', 'independent_driver', 'demo_fixture')", name="ck_rol_perfil_code_allowed"),
    )

    id: Mapped[UUID] = mapped_column("ID", Uuid(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    name: Mapped[str] = mapped_column("Rol", String(80), nullable=False, unique=True)
    code: Mapped[str] = mapped_column("code", String(64), nullable=False)
    profiles: Mapped[list[Perfil]] = relationship(back_populates="role")


class Perfil(Base):
    __tablename__ = "Perfil"
    __table_args__ = (
        Index("uq_perfil_rut_empresa", text('"Rut_Empresa"'), unique=True, postgresql_where=text('"Rut_Empresa" IS NOT NULL')),
        CheckConstraint("length(trim(\"Rut_Empresa\")) > 0 OR \"Rut_Empresa\" IS NULL", name="ck_perfil_company_tax_id_nonblank"),
        CheckConstraint("kind IN ('company', 'independent_driver')", name="ck_perfil_kind_allowed"),
        CheckConstraint("\"Estado_Tributario\" IN ('pending', 'verified', 'rejected')", name="ck_perfil_tax_status"),
        CheckConstraint("\"Razon_Social\" IS NULL OR kind = 'company'", name="ck_perfil_tax_legal_name_company"),
    )

    id: Mapped[UUID] = mapped_column("ID", Uuid(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    suspended_at: Mapped[datetime | None] = mapped_column("Fecha_Suspension", DateTime(timezone=True))
    suspended_reason: Mapped[str | None] = mapped_column("Motivo_Suspension", String(500))
    owner_user_id: Mapped[UUID] = mapped_column("ID_user", ForeignKey("Usuario.ID", ondelete="RESTRICT"), nullable=False, unique=True)
    description: Mapped[str | None] = mapped_column("Descripcion", Text)
    name: Mapped[str] = mapped_column("Nombre", String(160), nullable=False)
    logo_storage_key: Mapped[str | None] = mapped_column("url_logo", String(512))
    role_id: Mapped[UUID] = mapped_column("Rol_Perfil", ForeignKey("Rol_Perfil.ID", ondelete="RESTRICT"), nullable=False, index=True)
    location: Mapped[str | None] = mapped_column("Ubicacion", String(200))
    commune_code: Mapped[str | None] = mapped_column("Codigo_Comuna", ForeignKey("Comunas.Codigo", ondelete="RESTRICT"), index=True)
    registered_at: Mapped[datetime] = mapped_column("fecha_registro", DateTime(timezone=True), nullable=False, server_default=func.now())
    company_tax_id: Mapped[str | None] = mapped_column("Rut_Empresa", String(16))
    legal_name: Mapped[str | None] = mapped_column("Razon_Social", String(160))
    activity_code: Mapped[str | None] = mapped_column("Giro_Codigo", String(6))
    activity_description: Mapped[str | None] = mapped_column("Giro_Descripcion", String(200))
    tax_address: Mapped[str | None] = mapped_column("Direccion_Tributaria", String(200))
    tax_commune_code: Mapped[str | None] = mapped_column(
        "Codigo_Comuna_Tributaria", ForeignKey("Comunas.Codigo", name="fk_perfil_tax_commune", ondelete="RESTRICT"),
    )
    activity_start_date: Mapped[date | None] = mapped_column("Fecha_Inicio_Actividades", Date)
    boleta_enabled_declared: Mapped[bool] = mapped_column("Declara_Habilitacion_Boleta", Boolean, server_default=text("false"))
    boleta_enabled_declared_at: Mapped[datetime | None] = mapped_column(
        "Fecha_Declaracion_Habilitacion_Boleta", DateTime(timezone=True),
    )
    activity_certificate_key: Mapped[str | None] = mapped_column("Clave_Certificado_Inicio_Actividades", String(512))
    activity_certificate_uploaded_at: Mapped[datetime | None] = mapped_column(
        "Fecha_Carga_Certificado_Inicio_Actividades", DateTime(timezone=True),
    )
    tax_evidence_key: Mapped[str | None] = mapped_column("Clave_Comprobante_Boleta", String(512))
    tax_evidence_uploaded_at: Mapped[datetime | None] = mapped_column(
        "Fecha_Carga_Comprobante_Boleta", DateTime(timezone=True),
    )
    tax_status: Mapped[str | None] = mapped_column("Estado_Tributario", String(20))
    tax_rejection_reason: Mapped[str | None] = mapped_column("Motivo_Rechazo_Tributario", String(500))
    tax_reviewed_at: Mapped[datetime | None] = mapped_column("Fecha_Revision_Tributaria", DateTime(timezone=True))
    kind: Mapped[str] = mapped_column("kind", String(32), nullable=False)
    public_activated_at: Mapped[datetime | None] = mapped_column("public_activated_at", DateTime(timezone=True))

    owner: Mapped[Usuario] = relationship(back_populates="profiles")
    role: Mapped[RolPerfil] = relationship(back_populates="profiles")
    drivers: Mapped[list[Conductor]] = relationship(back_populates="employer_profile", foreign_keys="Conductor.employer_profile_id")
    vehicles: Mapped[list[Vehiculo]] = relationship(back_populates="profile")
    services: Mapped[list[Servicio]] = relationship(back_populates="provider_profile", foreign_keys="Servicio.profile_id")
    available_services: Mapped[list[ServicioDisponible]] = relationship(back_populates="profile")
    trips: Mapped[list[Viaje]] = relationship(back_populates="profile")
    payout_accounts: Mapped[list[CuentaDesembolso]] = relationship(back_populates="profile")
    payouts: Mapped[list[Desembolso]] = relationship(back_populates="beneficiary_profile")


class DriverInvitation(Base):
    __tablename__ = "DriverInvitation"
    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_driver_invitation_token_hash"),
        CheckConstraint("target_email = lower(btrim(target_email))", name="ck_driver_invitation_target_email_normalized"),
        Index("ix_driver_invitation_company_profile_id", "company_profile_id"),
        Index("ix_driver_invitation_expiry", "expires_at"),
    )

    id: Mapped[UUID] = mapped_column("id", Uuid(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    company_profile_id: Mapped[UUID] = mapped_column("company_profile_id", ForeignKey("Perfil.ID", ondelete="CASCADE"), nullable=False)
    target_email: Mapped[str] = mapped_column("target_email", String(320), nullable=False)
    token_hash: Mapped[str] = mapped_column("token_hash", String(128), nullable=False)
    created_by_user_id: Mapped[UUID] = mapped_column("created_by_user_id", ForeignKey("Usuario.ID", ondelete="RESTRICT"), nullable=False)
    created_at: Mapped[datetime] = mapped_column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column("expires_at", DateTime(timezone=True), nullable=False)
    accepted_at: Mapped[datetime | None] = mapped_column("accepted_at", DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column("revoked_at", DateTime(timezone=True))


class DriverInvitationAttempt(Base):
    __tablename__ = "DriverInvitationAttempt"
    __table_args__ = (
        Index("ix_driver_invitation_attempt_identity_created", "auth_user_id", "auth_session_id", "created_at"),
        Index("ix_driver_invitation_attempt_created_at", "created_at"),
    )

    id: Mapped[UUID] = mapped_column("id", Uuid(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    auth_user_id: Mapped[UUID] = mapped_column("auth_user_id", Uuid(as_uuid=True), nullable=False)
    auth_session_id: Mapped[str] = mapped_column("auth_session_id", String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now())


class EmailFallbackChallenge(Base):
    __tablename__ = "EmailFallbackChallenge"
    __table_args__ = (
        CheckConstraint("attempt_count >= 0", name="ck_email_fallback_attempt_count_nonnegative"),
        Index("ix_email_fallback_user_expiry", "user_id", "expires_at"),
        Index("ix_email_fallback_auth_session_created", "auth_user_id", "auth_session_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column("id", Uuid(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    user_id: Mapped[UUID | None] = mapped_column("user_id", ForeignKey("Usuario.ID", ondelete="CASCADE"), nullable=True)
    auth_user_id: Mapped[UUID] = mapped_column("auth_user_id", Uuid(as_uuid=True), nullable=False)
    auth_session_id: Mapped[str] = mapped_column("auth_session_id", String(128), nullable=False)
    code_hash: Mapped[str] = mapped_column("code_hash", String(128), nullable=False)
    activated_at: Mapped[datetime | None] = mapped_column("activated_at", DateTime(timezone=True))
    proof_hash: Mapped[str | None] = mapped_column("proof_hash", String(128))
    proof_expires_at: Mapped[datetime | None] = mapped_column("proof_expires_at", DateTime(timezone=True))
    proof_consumed_at: Mapped[datetime | None] = mapped_column("proof_consumed_at", DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column("expires_at", DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column("consumed_at", DateTime(timezone=True))
    attempt_count: Mapped[int] = mapped_column("attempt_count", Integer, nullable=False, server_default=text("0"))


class Conductor(Base):
    __tablename__ = "Conductor"
    __table_args__ = (UniqueConstraint("ID_user", name="uq_conductor_user"),)

    id: Mapped[UUID] = mapped_column("ID", Uuid(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    user_id: Mapped[UUID] = mapped_column("ID_user", ForeignKey("Usuario.ID", ondelete="RESTRICT"), nullable=False)
    employer_profile_id: Mapped[UUID | None] = mapped_column("ID_perfil", ForeignKey("Perfil.ID", ondelete="RESTRICT"), nullable=True, index=True)
    role_name: Mapped[str | None] = mapped_column("Rol", String(80))
    registered_at: Mapped[datetime] = mapped_column("Fecha_registro", DateTime(timezone=True), nullable=False, server_default=func.now())
    driver_type_id: Mapped[UUID] = mapped_column("Tipo_Conductor", ForeignKey("Tipo_Conductor.ID", ondelete="RESTRICT"), nullable=False, index=True)
    location: Mapped[str | None] = mapped_column("Ubicacion", String(200))
    commune_code: Mapped[str | None] = mapped_column("Codigo_Comuna", ForeignKey("Comunas.Codigo", ondelete="RESTRICT"), index=True)

    user: Mapped[Usuario] = relationship(back_populates="driver_record")
    employer_profile: Mapped[Perfil | None] = relationship(back_populates="drivers", foreign_keys=[employer_profile_id])
    type: Mapped[TipoConductor] = relationship(back_populates="drivers")
    trip_assignments: Mapped[list[ViajeVehiculo]] = relationship(back_populates="driver")
    contracted_services: Mapped[list[Servicio]] = relationship(back_populates="contracted_driver", foreign_keys="Servicio.contracted_driver_id")


class Vehiculo(Base):
    __tablename__ = "Vehiculo"
    __table_args__ = (
        Index("uq_vehiculo_patente_normalizada", func.lower(func.btrim(text('"Patente"'))), unique=True),
        CheckConstraint('"Año" IS NULL OR "Año" BETWEEN 1886 AND 2200', name="ck_vehiculo_year_range"),
        CheckConstraint('"Volumen_maximo" IS NULL OR "Volumen_maximo" > 0', name="ck_vehiculo_max_volume_positive"),
        CheckConstraint('"Peso_maximo" IS NULL OR "Peso_maximo" > 0', name="ck_vehiculo_max_weight_positive"),
    )

    id: Mapped[UUID] = mapped_column("ID", Uuid(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    disabled_at: Mapped[datetime | None] = mapped_column("Fecha_Deshabilitacion", DateTime(timezone=True))
    disabled_reason: Mapped[str | None] = mapped_column("Motivo_Deshabilitacion", String(500))
    profile_id: Mapped[UUID] = mapped_column("ID_Perfil", ForeignKey("Perfil.ID", ondelete="RESTRICT"), nullable=False, index=True)
    plate: Mapped[str] = mapped_column("Patente", String(16), nullable=False)
    brand: Mapped[str] = mapped_column("Marca", String(80), nullable=False)
    model: Mapped[str] = mapped_column("Modelo", String(100), nullable=False)
    year: Mapped[int | None] = mapped_column("Año", SmallInteger)
    maximum_volume: Mapped[Decimal | None] = mapped_column("Volumen_maximo", Numeric(12, 3))
    maximum_weight: Mapped[Decimal | None] = mapped_column("Peso_maximo", Numeric(12, 2))
    registered_at: Mapped[datetime] = mapped_column("fecha_registro", DateTime(timezone=True), nullable=False, server_default=func.now())
    image_storage_key: Mapped[str] = mapped_column("Imagen_Storage_Key", String(512), nullable=False)

    profile: Mapped[Perfil] = relationship(back_populates="vehicles")
    trip_assignments: Mapped[list[ViajeVehiculo]] = relationship(back_populates="vehicle")
    services: Mapped[list[Servicio]] = relationship(back_populates="vehicle", foreign_keys="Servicio.vehicle_id")


class TipoServicio(Base):
    __tablename__ = "Tipos_Servicio"
    __table_args__ = (
        UniqueConstraint("Slug", name="uq_tipos_servicio_slug"),
        CheckConstraint("\"Slug\" ~ '^[a-z0-9]+(-[a-z0-9]+)*$'", name="ck_tipos_servicio_slug_format"),
    )

    id: Mapped[UUID] = mapped_column("ID", Uuid(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    name: Mapped[str] = mapped_column("Nombre_servicio", String(120), nullable=False, unique=True)
    slug: Mapped[str] = mapped_column("Slug", String(120), nullable=False)
    description: Mapped[str | None] = mapped_column("Descripcion", Text)
    deactivated_at: Mapped[datetime | None] = mapped_column("Fecha_Desactivacion", DateTime(timezone=True))
    available_profiles: Mapped[list[ServicioDisponible]] = relationship(back_populates="service_type")
    quotations: Mapped[list[Cotizacion]] = relationship(back_populates="service_type")
    form_requests: Mapped[list[FormularioServicio]] = relationship(back_populates="service_type")


class ServicioDisponible(Base):
    __tablename__ = "Servicios_Disponibles"
    __table_args__ = (UniqueConstraint("ID_Perfil", "ID_Tipo_Servicio", name="uq_servicios_disponibles_profile_type"),)

    id: Mapped[UUID] = mapped_column("ID", Uuid(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    profile_id: Mapped[UUID] = mapped_column("ID_Perfil", ForeignKey("Perfil.ID", ondelete="CASCADE"), nullable=False, index=True)
    service_type_id: Mapped[UUID] = mapped_column("ID_Tipo_Servicio", ForeignKey("Tipos_Servicio.ID", ondelete="RESTRICT"), nullable=False, index=True)

    profile: Mapped[Perfil] = relationship(back_populates="available_services")
    service_type: Mapped[TipoServicio] = relationship(back_populates="available_profiles")


class FormularioServicio(Base):
    __tablename__ = "Formulario_servicio"
    __table_args__ = (
        CheckConstraint('"Peso_Estimado" IS NULL OR "Peso_Estimado" >= 0', name="ck_form_weight_nonnegative"),
        CheckConstraint('"Volumen_Estimado" IS NULL OR "Volumen_Estimado" >= 0', name="ck_form_volume_nonnegative"),
        CheckConstraint('"Cantidad_Bultos" IS NULL OR "Cantidad_Bultos" >= 1', name="ck_form_package_count_positive"),
        CheckConstraint("\"Estado\" IN ('pending', 'accepted', 'rejected')", name="ck_form_status_allowed"),
    )

    id: Mapped[UUID] = mapped_column("ID", Uuid(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    profile_id: Mapped[UUID | None] = mapped_column("ID_Perfil", ForeignKey("Perfil.ID", ondelete="SET NULL"), index=True)
    service_type_id: Mapped[UUID] = mapped_column("Tipo_Servicio", ForeignKey("Tipos_Servicio.ID", ondelete="RESTRICT"), nullable=False, index=True)
    origin: Mapped[str | None] = mapped_column("Origen", String(300))
    destination: Mapped[str | None] = mapped_column("Destino", String(300))
    origin_commune_code: Mapped[str | None] = mapped_column("Codigo_Comuna_Origen", ForeignKey("Comunas.Codigo", ondelete="RESTRICT"), index=True)
    destination_commune_code: Mapped[str | None] = mapped_column("Codigo_Comuna_Destino", ForeignKey("Comunas.Codigo", ondelete="RESTRICT"), index=True)
    estimated_weight: Mapped[Decimal | None] = mapped_column("Peso_Estimado", Numeric(12, 2))
    package_count: Mapped[int | None] = mapped_column("Cantidad_Bultos", Integer)
    estimated_volume: Mapped[Decimal | None] = mapped_column("Volumen_Estimado", Numeric(12, 3))
    requested_at: Mapped[datetime | None] = mapped_column("Fecha", DateTime(timezone=True))
    status: Mapped[str] = mapped_column("Estado", String(40), nullable=False)
    created_at: Mapped[datetime] = mapped_column("Fecha_creacion", DateTime(timezone=True), nullable=False, server_default=func.now())
    description: Mapped[str | None] = mapped_column("Descripcion", Text)
    customer_id: Mapped[UUID] = mapped_column("ID_Usuario", ForeignKey("Usuario.ID", ondelete="RESTRICT"), nullable=False, index=True)
    is_exclusive: Mapped[bool] = mapped_column("es_exclusivo", Boolean, nullable=False, server_default=text("false"))
    requested_trip_id: Mapped[UUID | None] = mapped_column("ID_Viaje", ForeignKey("Viaje.ID", ondelete="SET NULL"), index=True)
    cargo_measurements: Mapped[str | None] = mapped_column("Detalle_Carga_Medidas", Text)
    # Tow requests ("grua") carry the towed vehicle instead of weight and package count.
    towed_vehicle_make: Mapped[str | None] = mapped_column("Vehiculo_Remolcado_Marca", String(60))
    towed_vehicle_model: Mapped[str | None] = mapped_column("Vehiculo_Remolcado_Modelo", String(60))
    towed_vehicle_plate: Mapped[str | None] = mapped_column("Vehiculo_Remolcado_Patente", String(10))

    selected_profile: Mapped[Perfil | None] = relationship(foreign_keys=[profile_id])
    service_type: Mapped[TipoServicio] = relationship(back_populates="form_requests")
    customer: Mapped[Usuario] = relationship(back_populates="form_requests", foreign_keys=[customer_id])
    requested_trip: Mapped[Viaje | None] = relationship(back_populates="form_requests")
    images: Mapped[list[ImagenFormulario]] = relationship(back_populates="form", cascade="all, delete-orphan")
    chats: Mapped[list[Chat]] = relationship(back_populates="form")
    service: Mapped[Servicio | None] = relationship(back_populates="form", uselist=False)


class ImagenFormulario(Base):
    __tablename__ = "Imagenes_Formulario"

    id: Mapped[UUID] = mapped_column("ID", Uuid(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    private_storage_key: Mapped[str] = mapped_column("URL", String(512), nullable=False)
    form_id: Mapped[UUID] = mapped_column("ID_Formulario", ForeignKey("Formulario_servicio.ID", ondelete="CASCADE"), nullable=False, index=True)

    form: Mapped[FormularioServicio] = relationship(back_populates="images")


class Chat(Base):
    __tablename__ = "Chat"

    id: Mapped[UUID] = mapped_column("ID", Uuid(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    created_at: Mapped[datetime] = mapped_column("Fecha_creacion", DateTime(timezone=True), nullable=False, server_default=func.now())
    form_id: Mapped[UUID] = mapped_column("ID_Formulario", ForeignKey("Formulario_servicio.ID", ondelete="CASCADE"), nullable=False, index=True)

    form: Mapped[FormularioServicio] = relationship(back_populates="chats")
    participants: Mapped[list[ChatParticipante]] = relationship(back_populates="chat", cascade="all, delete-orphan")
    messages: Mapped[list[Mensaje]] = relationship(back_populates="chat", foreign_keys="Mensaje.chat_id", cascade="all, delete-orphan")
    quotations: Mapped[list[Cotizacion]] = relationship(back_populates="chat")


class ChatParticipante(Base):
    __tablename__ = "Chat_participantes"
    __table_args__ = (
        UniqueConstraint("ID_Chat", "ID_user", name="uq_chat_participants_chat_user"),
    )

    id: Mapped[UUID] = mapped_column("ID", Uuid(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    user_id: Mapped[UUID] = mapped_column("ID_user", ForeignKey("Usuario.ID", ondelete="CASCADE"), nullable=False, index=True)
    chat_id: Mapped[UUID] = mapped_column("ID_Chat", ForeignKey("Chat.ID", ondelete="CASCADE"), nullable=False, index=True)
    # Messages sent after this time by the other participant are unread. Only ever moves forward.
    last_read_at: Mapped[datetime] = mapped_column(
        "Ultima_Lectura", DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    user: Mapped[Usuario] = relationship(back_populates="chat_memberships")
    chat: Mapped[Chat] = relationship(back_populates="participants")


class Mensaje(Base):
    __tablename__ = "Mensajes"
    __table_args__ = (
        ForeignKeyConstraint(
            ["ID_Chat", "ID_Usuario"],
            ["Chat_participantes.ID_Chat", "Chat_participantes.ID_user"],
            name="fk_message_sender_is_chat_member",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "btrim(\"Contenido\") <> '' OR \"Adjunto_Clave\" IS NOT NULL",
            name="ck_message_text_or_attachment",
        ),
        CheckConstraint(
            '("Adjunto_Clave" IS NULL AND "Adjunto_Tipo" IS NULL AND "Adjunto_Bytes" IS NULL) '
            'OR ("Adjunto_Clave" IS NOT NULL AND "Adjunto_Tipo" IS NOT NULL AND "Adjunto_Bytes" IS NOT NULL)',
            name="ck_message_attachment_all_or_none",
        ),
    )

    id: Mapped[UUID] = mapped_column("ID", Uuid(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    chat_id: Mapped[UUID] = mapped_column("ID_Chat", ForeignKey("Chat.ID", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[UUID] = mapped_column("ID_Usuario", ForeignKey("Usuario.ID", ondelete="RESTRICT"), nullable=False, index=True)
    content: Mapped[str] = mapped_column("Contenido", Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column("Fecha_Creacion", DateTime(timezone=True), nullable=False, server_default=func.now())
    # Storage key, MIME type and size of an optional image. All three are null for a text-only message.
    attachment_key: Mapped[str | None] = mapped_column("Adjunto_Clave", String(300), nullable=True)
    attachment_content_type: Mapped[str | None] = mapped_column("Adjunto_Tipo", String(40), nullable=True)
    attachment_size_bytes: Mapped[int | None] = mapped_column("Adjunto_Bytes", Integer, nullable=True)

    chat: Mapped[Chat] = relationship(back_populates="messages", foreign_keys=[chat_id])
    sender: Mapped[Usuario] = relationship(back_populates="messages", foreign_keys=[user_id])


class Cotizacion(Base):
    __tablename__ = "Cotizacion"
    __table_args__ = (
        CheckConstraint('"Moneda" = \'CLP\'', name="ck_quote_currency_clp"),
        CheckConstraint('"Valor" >= 0', name="ck_quote_amount_nonnegative"),
        CheckConstraint(
            "\"Estado\" IN ('pending', 'paid', 'rejected', 'expired', 'superseded')",
            name="ck_quote_status_allowed",
        ),
        CheckConstraint('"Fecha_Vencimiento" IS NULL OR "Fecha_Vencimiento" > "Fecha_Creacion"', name="ck_quote_expiry_after_creation"),
    )

    id: Mapped[UUID] = mapped_column("ID", Uuid(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    chat_id: Mapped[UUID] = mapped_column("ID_Chat", ForeignKey("Chat.ID", ondelete="RESTRICT"), nullable=False, index=True)
    status: Mapped[str] = mapped_column("Estado", String(40), nullable=False)
    amount: Mapped[Decimal] = mapped_column("Valor", Numeric(18, 4), nullable=False)
    origin: Mapped[str] = mapped_column("Origen", String(300), nullable=False)
    destination: Mapped[str] = mapped_column("Destino", String(300), nullable=False)
    service_at: Mapped[datetime | None] = mapped_column("Fecha", DateTime(timezone=True))
    description: Mapped[str | None] = mapped_column("Descripcion", Text)
    created_at: Mapped[datetime] = mapped_column("Fecha_Creacion", DateTime(timezone=True), nullable=False, server_default=func.now())
    service_type_id: Mapped[UUID] = mapped_column("Tipo_Servicio", ForeignKey("Tipos_Servicio.ID", ondelete="RESTRICT"), nullable=False, index=True)
    expires_at: Mapped[datetime | None] = mapped_column("Fecha_Vencimiento", DateTime(timezone=True))
    is_exclusive: Mapped[bool] = mapped_column("es_exclusivo", Boolean, nullable=False, server_default=text("false"))
    currency: Mapped[str] = mapped_column("Moneda", String(3), nullable=False)
    accepted_at: Mapped[datetime | None] = mapped_column("Fecha_Aceptacion", DateTime(timezone=True))
    agreed_terms: Mapped[dict[str, Any] | None] = mapped_column("Condiciones_Acordadas", JSONB)

    chat: Mapped[Chat] = relationship(back_populates="quotations")
    service_type: Mapped[TipoServicio] = relationship(back_populates="quotations")
    payments: Mapped[list[Pago]] = relationship(back_populates="quotation")
    accepted_service: Mapped[Servicio | None] = relationship(back_populates="accepted_quotation", foreign_keys="Servicio.accepted_quotation_id", uselist=False)


class Servicio(Base):
    __tablename__ = "Servicio"

    reserved_weight: Mapped[Decimal | None] = mapped_column("Peso_Reservado", Numeric(12, 2))
    reserved_volume: Mapped[Decimal | None] = mapped_column("Volumen_Reservado", Numeric(12, 3))
    __table_args__ = (
        UniqueConstraint("ID_Formulario", name="uq_service_form"),
        UniqueConstraint("ID", "ID_Cotizacion_Aceptada", name="uq_service_id_accepted_quote"),
        CheckConstraint('"Valor" IS NULL OR "Valor" >= 0', name="ck_service_amount_nonnegative"),
        CheckConstraint(
            '("ID_Viaje" IS NULL AND "ID_Vehiculo" IS NULL) OR ("ID_Viaje" IS NOT NULL AND "ID_Vehiculo" IS NOT NULL)',
            name="ck_service_trip_vehicle_pair",
        ),
        CheckConstraint(
            '("ID_Viaje" IS NULL AND "ID_Parada_Retiro" IS NULL AND "ID_Parada_Entrega" IS NULL) OR '
            '("ID_Viaje" IS NOT NULL AND "ID_Parada_Retiro" IS NOT NULL AND "ID_Parada_Entrega" IS NOT NULL)',
            name="ck_service_trip_stops_pair",
        ),
        CheckConstraint(
            "\"Estado\" IN ('confirmed', 'in_progress', 'completed', 'disputed', 'cancelled')",
            name="ck_service_status_allowed",
        ),
        ForeignKeyConstraint(
            ["ID_Viaje", "ID_Vehiculo"],
            ["Viaje_Vehiculo.ID_Viaje", "Viaje_Vehiculo.ID_Vehiculo"],
            name="fk_service_trip_vehicle_assignment",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["ID_Viaje", "ID_Parada_Retiro"],
            ["Parada_Viaje.ID_Viaje", "Parada_Viaje.ID"],
            name="fk_service_pickup_stop_same_trip",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["ID_Viaje", "ID_Parada_Entrega"],
            ["Parada_Viaje.ID_Viaje", "Parada_Viaje.ID"],
            name="fk_service_delivery_stop_same_trip",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[UUID] = mapped_column("ID", Uuid(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    profile_id: Mapped[UUID] = mapped_column("ID_Perfil", ForeignKey("Perfil.ID", ondelete="RESTRICT"), nullable=False, index=True)
    customer_id: Mapped[UUID] = mapped_column("ID_Cliente", ForeignKey("Usuario.ID", ondelete="RESTRICT"), nullable=False, index=True)
    status: Mapped[str] = mapped_column("Estado", String(40), nullable=False)
    is_exclusive: Mapped[bool] = mapped_column("es_exclusivo", Boolean, nullable=False, server_default=text("false"))
    is_published: Mapped[bool | None] = mapped_column("puclicado", Boolean)
    service_at: Mapped[datetime | None] = mapped_column("Fecha", DateTime(timezone=True))
    description: Mapped[str | None] = mapped_column("Descripcion", Text)
    created_at: Mapped[datetime] = mapped_column("Fecha_Creacion", DateTime(timezone=True), nullable=False, server_default=func.now())
    amount: Mapped[Decimal | None] = mapped_column("Valor", Numeric(18, 4))
    contracted_driver_id: Mapped[UUID | None] = mapped_column("ID_Conductor", ForeignKey("Conductor.ID", ondelete="SET NULL"), index=True)
    # Set when the service actually starts; started_by_user_id records who started it.
    starts_at: Mapped[datetime | None] = mapped_column("Fecha_Inicio", DateTime(timezone=True))
    started_by_user_id: Mapped[UUID | None] = mapped_column(
        "ID_Usuario_Inicio", ForeignKey("Usuario.ID", name="fk_service_started_by", ondelete="SET NULL")
    )
    vehicle_id: Mapped[UUID | None] = mapped_column("ID_Vehiculo", ForeignKey("Vehiculo.ID", ondelete="RESTRICT"))
    trip_id: Mapped[UUID | None] = mapped_column("ID_Viaje", ForeignKey("Viaje.ID", ondelete="RESTRICT"))
    pickup_stop_id: Mapped[UUID | None] = mapped_column("ID_Parada_Retiro", Uuid(as_uuid=True))
    delivery_stop_id: Mapped[UUID | None] = mapped_column("ID_Parada_Entrega", Uuid(as_uuid=True))
    form_id: Mapped[UUID] = mapped_column("ID_Formulario", ForeignKey("Formulario_servicio.ID", ondelete="RESTRICT"), nullable=False)
    accepted_quotation_id: Mapped[UUID] = mapped_column("ID_Cotizacion_Aceptada", ForeignKey("Cotizacion.ID", ondelete="RESTRICT"), nullable=False, unique=True)
    capacity_validated_at: Mapped[datetime | None] = mapped_column("Capacidad_Validada_En", DateTime(timezone=True))
    payment_confirmed_at: Mapped[datetime | None] = mapped_column("Fecha_Pago_Confirmado", DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column("Fecha_Finalizacion", DateTime(timezone=True))
    completion_notified_at: Mapped[datetime | None] = mapped_column("Fecha_Notificacion_Finalizacion", DateTime(timezone=True))
    customer_consent_at: Mapped[datetime | None] = mapped_column("Fecha_Conformidad_Cliente", DateTime(timezone=True))
    payout_deadline_at: Mapped[datetime | None] = mapped_column("Fecha_Limite_Liberacion", DateTime(timezone=True))
    delivery_evidence_key: Mapped[str | None] = mapped_column("Referencia_Entrega_Privada", String(512))
    # Customer's tax document for "mercaderia" services (private evidence key and upload time).
    merchandise_document_key: Mapped[str | None] = mapped_column("Documento_Mercaderia_Privado", String(512))
    merchandise_document_uploaded_at: Mapped[datetime | None] = mapped_column("Documento_Mercaderia_Subido_En", DateTime(timezone=True))

    cancelled_at: Mapped[datetime | None] = mapped_column("Fecha_Cancelacion", DateTime(timezone=True))
    cancellation_simulated: Mapped[bool | None] = mapped_column("Reembolso_Cancelacion_Simulado", Boolean)
    cancelled_by: Mapped[str | None] = mapped_column("Cancelado_Por", String(20))
    cancellation_refunded_amount: Mapped[Decimal | None] = mapped_column("Monto_Devuelto_Cancelacion", Numeric(18, 4))
    cancellation_retained_amount: Mapped[Decimal | None] = mapped_column("Monto_Retenido_Cancelacion", Numeric(18, 4))

    provider_profile: Mapped[Perfil] = relationship(back_populates="services", foreign_keys=[profile_id])
    customer: Mapped[Usuario] = relationship(foreign_keys=[customer_id])
    contracted_driver: Mapped[Conductor | None] = relationship(back_populates="contracted_services", foreign_keys=[contracted_driver_id])
    vehicle: Mapped[Vehiculo | None] = relationship(back_populates="services", foreign_keys=[vehicle_id])
    trip: Mapped[Viaje | None] = relationship(back_populates="services", foreign_keys=[trip_id])
    pickup_stop: Mapped[ParadaViaje | None] = relationship(foreign_keys=[trip_id, pickup_stop_id], viewonly=True)
    delivery_stop: Mapped[ParadaViaje | None] = relationship(foreign_keys=[trip_id, delivery_stop_id], viewonly=True)
    form: Mapped[FormularioServicio] = relationship(back_populates="service")
    accepted_quotation: Mapped[Cotizacion] = relationship(back_populates="accepted_service", foreign_keys=[accepted_quotation_id])
    rating: Mapped[Valoracion | None] = relationship(back_populates="service", uselist=False)
    claims: Mapped[list[Reclamo]] = relationship(back_populates="service")
    payouts: Mapped[list[Desembolso]] = relationship(back_populates="service")
    assignments: Mapped[list[ServicioAsignacion]] = relationship(back_populates="service", cascade="all, delete-orphan")


class ServiceWaybill(Base):
    """Frozen content and at most one signature per contract party."""

    __tablename__ = "Service_Waybill"

    service_id: Mapped[UUID] = mapped_column("ID_Servicio", ForeignKey("Servicio.ID", ondelete="CASCADE"), primary_key=True)
    snapshot: Mapped[dict[str, Any]] = mapped_column("Contenido", JSONB, nullable=False)
    customer_signature: Mapped[dict[str, Any] | None] = mapped_column("Firma_Cargador", JSONB(none_as_null=True))
    provider_signature: Mapped[dict[str, Any] | None] = mapped_column("Firma_Porteador", JSONB(none_as_null=True))
    # Unguessable public lookup key and SHA-256 of the frozen snapshot, both set when the carta is frozen.
    verification_token: Mapped[str | None] = mapped_column("Token_Verificacion", String(64), unique=True)
    content_hash: Mapped[str | None] = mapped_column("Hash_Contenido", String(64))


class ServicioAsignacion(Base):
    """One (driver, vehicle) pair assigned to a contracted service; a service may have several."""

    __tablename__ = "Servicio_Asignacion"
    __table_args__ = (
        UniqueConstraint("ID_Servicio", "ID_Conductor", name="uq_service_assignment_driver"),
        UniqueConstraint("ID_Servicio", "ID_Vehiculo", name="uq_service_assignment_vehicle"),
    )

    id: Mapped[UUID] = mapped_column("ID", Uuid(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    service_id: Mapped[UUID] = mapped_column("ID_Servicio", ForeignKey("Servicio.ID", ondelete="CASCADE"), nullable=False)
    driver_id: Mapped[UUID] = mapped_column("ID_Conductor", ForeignKey("Conductor.ID", ondelete="RESTRICT"), nullable=False, index=True)
    vehicle_id: Mapped[UUID] = mapped_column("ID_Vehiculo", ForeignKey("Vehiculo.ID", ondelete="RESTRICT"), nullable=False, index=True)
    assigned_at: Mapped[datetime] = mapped_column("Fecha_Asignacion", DateTime(timezone=True), nullable=False, server_default=func.now())
    assigned_by_user_id: Mapped[UUID] = mapped_column("ID_Usuario_Asigna", ForeignKey("Usuario.ID", ondelete="RESTRICT"), nullable=False)

    service: Mapped[Servicio] = relationship(back_populates="assignments")
    driver: Mapped[Conductor] = relationship()
    vehicle: Mapped[Vehiculo] = relationship()


class ServicioUbicacion(Base):
    """Current position of an in-progress service: at most one row, deleted when the service completes."""

    __tablename__ = "Servicio_Ubicacion"
    __table_args__ = (
        CheckConstraint('"Latitud" BETWEEN -90 AND 90', name="ck_service_location_latitude_range"),
        CheckConstraint('"Longitud" BETWEEN -180 AND 180', name="ck_service_location_longitude_range"),
        CheckConstraint(
            '"Precision_Metros" IS NULL OR "Precision_Metros" >= 0',
            name="ck_service_location_accuracy_nonnegative",
        ),
    )

    service_id: Mapped[UUID] = mapped_column(
        "ID_Servicio", Uuid(as_uuid=True), ForeignKey("Servicio.ID", ondelete="CASCADE"), primary_key=True
    )
    latitude: Mapped[Decimal] = mapped_column("Latitud", Numeric(9, 6), nullable=False)
    longitude: Mapped[Decimal] = mapped_column("Longitud", Numeric(9, 6), nullable=False)
    accuracy_meters: Mapped[Decimal | None] = mapped_column("Precision_Metros", Numeric(10, 2))
    updated_at: Mapped[datetime] = mapped_column(
        "Fecha_Actualizacion", DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Viaje(Base):
    __tablename__ = "Viaje"

    total_weight: Mapped[Decimal | None] = mapped_column("Peso_Total", Numeric(12, 2))
    total_volume: Mapped[Decimal | None] = mapped_column("Volumen_Total", Numeric(12, 3))

    id: Mapped[UUID] = mapped_column("ID", Uuid(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    profile_id: Mapped[UUID] = mapped_column("ID_Perfil", ForeignKey("Perfil.ID", ondelete="RESTRICT"), nullable=False, index=True)
    registered_at: Mapped[datetime] = mapped_column("Fecha_registro", DateTime(timezone=True), nullable=False, server_default=func.now())
    origin: Mapped[str] = mapped_column("Origen", String(300), nullable=False)
    destination: Mapped[str] = mapped_column("Destino", String(300), nullable=False)
    origin_commune_code: Mapped[str | None] = mapped_column("Codigo_Comuna_Origen", ForeignKey("Comunas.Codigo", ondelete="RESTRICT"), index=True)
    destination_commune_code: Mapped[str | None] = mapped_column("Codigo_Comuna_Destino", ForeignKey("Comunas.Codigo", ondelete="RESTRICT"), index=True)
    status: Mapped[str] = mapped_column("Estado", String(40), nullable=False)
    departure_at: Mapped[datetime | None] = mapped_column("Fecha_Salida", DateTime(timezone=True))
    is_published: Mapped[bool] = mapped_column("Publicado", Boolean, nullable=False, server_default=text("false"))
    accepts_requests: Mapped[bool] = mapped_column("Acepta_Solicitudes", Boolean, nullable=False, server_default=text("false"))

    profile: Mapped[Perfil] = relationship(back_populates="trips")
    form_requests: Mapped[list[FormularioServicio]] = relationship(back_populates="requested_trip")
    vehicle_assignments: Mapped[list[ViajeVehiculo]] = relationship(back_populates="trip", cascade="all, delete-orphan")
    stops: Mapped[list[ParadaViaje]] = relationship(back_populates="trip", cascade="all, delete-orphan", order_by="ParadaViaje.order")
    services: Mapped[list[Servicio]] = relationship(back_populates="trip", foreign_keys="Servicio.trip_id")


class ViajeVehiculo(Base):
    __tablename__ = "Viaje_Vehiculo"

    trip_id: Mapped[UUID] = mapped_column("ID_Viaje", ForeignKey("Viaje.ID", ondelete="CASCADE"), primary_key=True)
    vehicle_id: Mapped[UUID] = mapped_column("ID_Vehiculo", ForeignKey("Vehiculo.ID", ondelete="RESTRICT"), primary_key=True)
    driver_id: Mapped[UUID] = mapped_column("ID_Conductor", ForeignKey("Conductor.ID", ondelete="RESTRICT"), nullable=False, index=True)

    trip: Mapped[Viaje] = relationship(back_populates="vehicle_assignments")
    vehicle: Mapped[Vehiculo] = relationship(back_populates="trip_assignments")
    driver: Mapped[Conductor] = relationship(back_populates="trip_assignments")


class ParadaViaje(Base):
    __tablename__ = "Parada_Viaje"
    __table_args__ = (
        UniqueConstraint("ID_Viaje", "Orden", name="uq_trip_stop_order"),
        UniqueConstraint("ID_Viaje", "ID", name="uq_trip_stop_trip_id"),
        CheckConstraint('"Orden" > 0', name="ck_trip_stop_order_positive"),
    )

    id: Mapped[UUID] = mapped_column("ID", Uuid(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    trip_id: Mapped[UUID] = mapped_column("ID_Viaje", ForeignKey("Viaje.ID", ondelete="CASCADE"), nullable=False, index=True)
    order: Mapped[int] = mapped_column("Orden", Integer, nullable=False)
    address: Mapped[str] = mapped_column("Direccion", String(300), nullable=False)
    estimated_at: Mapped[datetime | None] = mapped_column("Fecha_Hora_Estimada", DateTime(timezone=True))
    status: Mapped[str | None] = mapped_column("Estado", String(40))

    trip: Mapped[Viaje] = relationship(back_populates="stops")


class Pago(Base):
    __tablename__ = "Pago"
    __table_args__ = (
        CheckConstraint('"Moneda" = \'CLP\'', name="ck_payment_currency_clp"),
        UniqueConstraint("ID", "ID_Cotizacion", name="uq_payment_id_quote"),
        UniqueConstraint("Proveedor", "ID_Pago_Proveedor", name="uq_payment_provider_external_id"),
        UniqueConstraint("Proveedor", "Clave_Idempotencia", name="uq_payment_provider_idempotency_key"),
        CheckConstraint('"Monto" >= 0', name="ck_payment_amount_nonnegative"),
    )

    id: Mapped[UUID] = mapped_column("ID", Uuid(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    quotation_id: Mapped[UUID] = mapped_column("ID_Cotizacion", ForeignKey("Cotizacion.ID", ondelete="RESTRICT"), nullable=False, index=True)
    provider: Mapped[str] = mapped_column("Proveedor", String(80), nullable=False)
    provider_payment_id: Mapped[str] = mapped_column("ID_Pago_Proveedor", String(200), nullable=False)
    idempotency_key: Mapped[str] = mapped_column("Clave_Idempotencia", String(200), nullable=False)
    amount: Mapped[Decimal] = mapped_column("Monto", Numeric(18, 4), nullable=False)
    currency: Mapped[str] = mapped_column("Moneda", String(3), nullable=False)
    status: Mapped[str] = mapped_column("Estado", String(40), nullable=False)
    created_at: Mapped[datetime] = mapped_column("Fecha_Creacion", DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column("Fecha_Actualizacion", DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())
    confirmed_at: Mapped[datetime | None] = mapped_column("Fecha_Confirmacion", DateTime(timezone=True))
    # Set once by the atomic consumption of the checkout token; a non-null value means the link was already used.
    checkout_used_at: Mapped[datetime | None] = mapped_column("Fecha_Token_Usado", DateTime(timezone=True))

    quotation: Mapped[Cotizacion] = relationship(back_populates="payments")
    refunds: Mapped[list[Reembolso]] = relationship(back_populates="payment")
    payouts: Mapped[list[Desembolso]] = relationship(back_populates="payment")


class PaymentProviderTransaction(Base):
    __tablename__ = "Pago_Transaccion_Proveedor"

    provider_transaction_id: Mapped[str] = mapped_column("ID_Transaccion", String(200), primary_key=True)
    payment_id: Mapped[UUID] = mapped_column("ID_Pago", ForeignKey("Pago.ID", ondelete="RESTRICT"), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column("Fecha_Creacion", DateTime(timezone=True), nullable=False)
    status: Mapped[str | None] = mapped_column("Estado_Verificado", String(20))
    amount: Mapped[Decimal | None] = mapped_column("Monto_Verificado", Numeric(18, 4))
    live_mode: Mapped[bool | None] = mapped_column("Modo_Produccion", Boolean)
    status_detail: Mapped[str | None] = mapped_column("Detalle_Estado", String(120))


class TermsAcceptance(Base):
    __tablename__ = "Aceptacion_Terminos"
    __table_args__ = (UniqueConstraint("ID_Usuario", "Version", name="uq_aceptacion_terminos_usuario_version"),)

    id: Mapped[UUID] = mapped_column("ID", Uuid(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    user_id: Mapped[UUID] = mapped_column(
        "ID_Usuario", Uuid(as_uuid=True), ForeignKey("Usuario.ID", ondelete="CASCADE"), nullable=False, index=True
    )
    version: Mapped[str] = mapped_column("Version", String(20), nullable=False)
    accepted_at: Mapped[datetime] = mapped_column("Fecha_Aceptacion", DateTime(timezone=True), nullable=False)
    ip: Mapped[str | None] = mapped_column("IP", String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column("User_Agent", String(512), nullable=True)


class Reembolso(Base):
    __tablename__ = "Reembolso"
    __table_args__ = (
        CheckConstraint('"Moneda" = \'CLP\'', name="ck_refund_currency_clp"),
        UniqueConstraint("Proveedor", "ID_Reembolso_Proveedor", name="uq_refund_provider_external_id"),
        UniqueConstraint("Proveedor", "Clave_Idempotencia", name="uq_refund_provider_idempotency_key"),
        CheckConstraint('"Monto" > 0', name="ck_refund_amount_positive"),
    )

    id: Mapped[UUID] = mapped_column("ID", Uuid(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    payment_id: Mapped[UUID] = mapped_column("ID_Pago", ForeignKey("Pago.ID", ondelete="RESTRICT"), nullable=False, index=True)
    claim_id: Mapped[UUID | None] = mapped_column("ID_Reclamo", ForeignKey("Reclamo.ID", ondelete="RESTRICT"), index=True)
    provider: Mapped[str] = mapped_column("Proveedor", String(80), nullable=False)
    captured_payment_id: Mapped[str | None] = mapped_column("ID_Pago_Capturado", String(200))
    failure_reason: Mapped[str | None] = mapped_column("Motivo_Fallo", String(80))
    provider_refund_id: Mapped[str] = mapped_column("ID_Reembolso_Proveedor", String(200), nullable=False)
    idempotency_key: Mapped[str] = mapped_column("Clave_Idempotencia", String(200), nullable=False)
    amount: Mapped[Decimal] = mapped_column("Monto", Numeric(18, 4), nullable=False)
    currency: Mapped[str] = mapped_column("Moneda", String(3), nullable=False)
    status: Mapped[str] = mapped_column("Estado", String(40), nullable=False)
    created_at: Mapped[datetime] = mapped_column("Fecha_Creacion", DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column("Fecha_Actualizacion", DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())
    confirmed_at: Mapped[datetime | None] = mapped_column("Fecha_Confirmacion", DateTime(timezone=True))

    payment: Mapped[Pago] = relationship(back_populates="refunds")
    claim: Mapped[Reclamo | None] = relationship(back_populates="refunds")


class Reclamo(Base):
    __tablename__ = "Reclamo"

    id: Mapped[UUID] = mapped_column("ID", Uuid(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    service_id: Mapped[UUID] = mapped_column("ID_Servicio", ForeignKey("Servicio.ID", ondelete="RESTRICT"), nullable=False, index=True)
    user_id: Mapped[UUID] = mapped_column("ID_Usuario", ForeignKey("Usuario.ID", ondelete="RESTRICT"), nullable=False, index=True)
    reason: Mapped[str] = mapped_column("Motivo", Text, nullable=False)
    status: Mapped[str] = mapped_column("Estado", String(40), nullable=False)
    created_at: Mapped[datetime] = mapped_column("Fecha_Creacion", DateTime(timezone=True), nullable=False, server_default=func.now())
    resolved_at: Mapped[datetime | None] = mapped_column("Fecha_Resolucion", DateTime(timezone=True))
    resolution: Mapped[str | None] = mapped_column("Resolucion", Text)
    resolved_by: Mapped[UUID | None] = mapped_column("ID_Resolutor_Admin", Uuid(as_uuid=True))
    resolution_reason: Mapped[str | None] = mapped_column("Motivo_Resolucion", String(500))
    private_evidence_key: Mapped[str | None] = mapped_column("Referencia_Evidencia_Privada", String(512))

    service: Mapped[Servicio] = relationship(back_populates="claims")
    customer: Mapped[Usuario] = relationship(back_populates="claims")
    refunds: Mapped[list[Reembolso]] = relationship(back_populates="claim")


class Valoracion(Base):
    __tablename__ = "Valoracion"
    __table_args__ = (
        UniqueConstraint("ID_Servicio", name="uq_rating_service"),
        CheckConstraint('"Rating" BETWEEN 1 AND 5', name="ck_rating_range"),
    )

    id: Mapped[UUID] = mapped_column("ID", Uuid(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    service_id: Mapped[UUID] = mapped_column("ID_Servicio", ForeignKey("Servicio.ID", ondelete="RESTRICT"), nullable=False, index=True)
    user_id: Mapped[UUID] = mapped_column("ID_Usuario", ForeignKey("Usuario.ID", ondelete="RESTRICT"), nullable=False, index=True)
    rating: Mapped[int] = mapped_column("Rating", SmallInteger, nullable=False)
    comment: Mapped[str | None] = mapped_column("Comentario", Text)
    hidden_at: Mapped[datetime | None] = mapped_column("Fecha_Ocultacion", DateTime(timezone=True))
    hidden_reason: Mapped[str | None] = mapped_column("Motivo_Ocultacion", String(500))
    created_at: Mapped[datetime] = mapped_column("Fecha_Registro", DateTime(timezone=True), nullable=False, server_default=func.now())

    service: Mapped[Servicio] = relationship(back_populates="rating")
    author: Mapped[Usuario] = relationship(back_populates="ratings", foreign_keys=[user_id])


class VerificacionIdentidad(Base):
    """A driver certificate checked by a CertificateVerifier (driver_certificates). One row per submission.

    provider_verification_id is the certificate's folio, so a folio can be used once per provider across all users.
    Status is verified, in_review (annotations; an administrator decides) or rejected. The CHECKs on status and
    document type live in migration 20261113_0001 as NOT VALID, so rows written before it are not rechecked.
    """

    __tablename__ = "Verificacion_Identidad"
    __table_args__ = (
        UniqueConstraint("Proveedor", "ID_Verificacion_Proveedor", name="uq_identity_provider_verification"),
        Index("ix_identity_verification_user_document", "ID_Usuario", "Tipo_Documento", "Fecha_Creacion"),
    )

    id: Mapped[UUID] = mapped_column("ID", Uuid(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    user_id: Mapped[UUID] = mapped_column("ID_Usuario", ForeignKey("Usuario.ID", ondelete="RESTRICT"), nullable=False, index=True)
    provider: Mapped[str] = mapped_column("Proveedor", String(80), nullable=False)
    provider_verification_id: Mapped[str] = mapped_column("ID_Verificacion_Proveedor", String(200), nullable=False)
    status: Mapped[str] = mapped_column("Estado", String(40), nullable=False)
    created_at: Mapped[datetime] = mapped_column("Fecha_Creacion", DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column("Fecha_Actualizacion", DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())
    verified_at: Mapped[datetime | None] = mapped_column("Fecha_Verificacion", DateTime(timezone=True))
    rejection_reason: Mapped[str | None] = mapped_column("Motivo_Rechazo", Text)
    # criminal_record (certificado de antecedentes) or driver_record (hoja de vida del conductor).
    document_type: Mapped[str | None] = mapped_column("Tipo_Documento", String(40))
    # The certificate's registers as [{"register", "fines"}], kept for the manual review.
    annotations: Mapped[list[dict[str, Any]] | None] = mapped_column("Anotaciones", JSONB)
    # Key of the official PDF in DRIVER_CERTIFICATES_BUCKET, when the verifier returned one.
    pdf_storage_key: Mapped[str | None] = mapped_column("Clave_PDF", String(512))
    # Set when an administrator approves or rejects a certificate that was in review.
    reviewed_at: Mapped[datetime | None] = mapped_column("Fecha_Revision", DateTime(timezone=True))
    reviewed_by: Mapped[UUID | None] = mapped_column("ID_Revisor_Admin", Uuid(as_uuid=True))

    user: Mapped[Usuario] = relationship(back_populates="identity_verifications")


class CuentaDesembolso(Base):
    __tablename__ = "Cuenta_Desembolso"
    __table_args__ = (
        UniqueConstraint("Proveedor", "ID_Cuenta_Proveedor", name="uq_payout_account_provider_reference"),
        Index("ix_payout_account_profile_status", "ID_Perfil", "Estado_Registro"),
    )

    id: Mapped[UUID] = mapped_column("ID", Uuid(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    profile_id: Mapped[UUID] = mapped_column("ID_Perfil", ForeignKey("Perfil.ID", ondelete="RESTRICT"), nullable=False, index=True)
    provider: Mapped[str] = mapped_column("Proveedor", String(80), nullable=False)
    provider_account_id: Mapped[str] = mapped_column("ID_Cuenta_Proveedor", String(200), nullable=False)
    registration_status: Mapped[str] = mapped_column("Estado_Registro", String(40), nullable=False)
    holder_rut: Mapped[str | None] = mapped_column("Rut_Titular", String(16))
    bank_name: Mapped[str | None] = mapped_column("Banco", String(100))
    account_type: Mapped[str | None] = mapped_column("Tipo_Cuenta", String(50))
    account_number: Mapped[str | None] = mapped_column("Numero_Cuenta", String(64))
    payouts_enabled: Mapped[bool] = mapped_column("Habilitada_Desembolsos", Boolean, nullable=False, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column("Fecha_Creacion", DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column("Fecha_Actualizacion", DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())

    profile: Mapped[Perfil] = relationship(back_populates="payout_accounts")
    payouts: Mapped[list[Desembolso]] = relationship(back_populates="payout_account")


class Desembolso(Base):
    __tablename__ = "Desembolso"
    __table_args__ = (
        CheckConstraint('"Moneda" = \'CLP\'', name="ck_payout_currency_clp"),
        UniqueConstraint("Proveedor", "ID_Desembolso_Proveedor", name="uq_payout_provider_external_id"),
        UniqueConstraint("Proveedor", "Clave_Idempotencia", name="uq_payout_provider_idempotency_key"),
        CheckConstraint('"Monto_Neto" >= 0', name="ck_payout_net_amount_nonnegative"),
    )

    id: Mapped[UUID] = mapped_column("ID", Uuid(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    payment_id: Mapped[UUID] = mapped_column("ID_Pago", ForeignKey("Pago.ID", ondelete="RESTRICT"), nullable=False, index=True)
    service_id: Mapped[UUID] = mapped_column("ID_Servicio", ForeignKey("Servicio.ID", ondelete="RESTRICT"), nullable=False, index=True)
    beneficiary_profile_id: Mapped[UUID] = mapped_column("ID_Perfil_Beneficiario", ForeignKey("Perfil.ID", ondelete="RESTRICT"), nullable=False, index=True)
    payout_account_id: Mapped[UUID] = mapped_column("ID_Cuenta_Desembolso", ForeignKey("Cuenta_Desembolso.ID", ondelete="RESTRICT"), nullable=False, index=True)
    provider: Mapped[str] = mapped_column("Proveedor", String(80), nullable=False)
    provider_payout_id: Mapped[str] = mapped_column("ID_Desembolso_Proveedor", String(200), nullable=False)
    idempotency_key: Mapped[str] = mapped_column("Clave_Idempotencia", String(200), nullable=False)
    net_amount: Mapped[Decimal] = mapped_column("Monto_Neto", Numeric(18, 4), nullable=False)
    currency: Mapped[str] = mapped_column("Moneda", String(3), nullable=False)
    status: Mapped[str] = mapped_column("Estado", String(40), nullable=False)
    created_at: Mapped[datetime] = mapped_column("Fecha_Creacion", DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column("Fecha_Actualizacion", DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())
    requested_at: Mapped[datetime | None] = mapped_column("Fecha_Solicitud", DateTime(timezone=True))
    confirmed_at: Mapped[datetime | None] = mapped_column("Fecha_Confirmacion", DateTime(timezone=True))

    payment: Mapped[Pago] = relationship(back_populates="payouts")
    service: Mapped[Servicio] = relationship(back_populates="payouts")
    beneficiary_profile: Mapped[Perfil] = relationship(back_populates="payouts")
    payout_account: Mapped[CuentaDesembolso] = relationship(back_populates="payouts")


class TaxDocument(Base):
    """A simulated tax document: the customer's boleta or Amira's commission invoice. Sandbox only, never sent to the SII.

    One document of each type per service, and one folio per type. Emisor_Rut is nullable because a carrier profile
    created before the company tax id was required has none; the document is still issued rather than blocking the payment.
    """

    __tablename__ = "Documento_Tributario"
    __table_args__ = (
        UniqueConstraint("ID_Servicio", "Tipo", name="uq_tax_document_service_type"),
        UniqueConstraint("Tipo", "Folio", name="uq_tax_document_type_folio"),
        CheckConstraint("\"Tipo\" IN ('boleta', 'factura_comision')", name="ck_tax_document_type_allowed"),
        CheckConstraint('"Folio" > 0', name="ck_tax_document_folio_positive"),
        CheckConstraint('"Neto" >= 0', name="ck_tax_document_net_nonnegative"),
        CheckConstraint('"IVA" >= 0', name="ck_tax_document_iva_nonnegative"),
        CheckConstraint('"Total" >= 0', name="ck_tax_document_total_nonnegative"),
        CheckConstraint("\"Moneda\" = 'CLP'", name="ck_tax_document_currency_clp"),
    )

    id: Mapped[UUID] = mapped_column("ID", Uuid(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    service_id: Mapped[UUID] = mapped_column("ID_Servicio", ForeignKey("Servicio.ID", ondelete="RESTRICT"), nullable=False, index=True)
    payment_id: Mapped[UUID | None] = mapped_column("ID_Pago", ForeignKey("Pago.ID", ondelete="RESTRICT"), nullable=True, index=True)
    payout_id: Mapped[UUID | None] = mapped_column(
        "ID_Desembolso", ForeignKey("Desembolso.ID", ondelete="RESTRICT"), nullable=True, index=True
    )
    type: Mapped[str] = mapped_column("Tipo", String(40), nullable=False)
    folio: Mapped[int] = mapped_column("Folio", Integer, nullable=False)
    issuer_name: Mapped[str] = mapped_column("Emisor_Nombre", String(160), nullable=False)
    issuer_tax_id: Mapped[str | None] = mapped_column("Emisor_Rut", String(16), nullable=True)
    recipient_name: Mapped[str] = mapped_column("Receptor_Nombre", String(160), nullable=False)
    recipient_tax_id: Mapped[str | None] = mapped_column("Receptor_Rut", String(16), nullable=True)
    net: Mapped[Decimal] = mapped_column("Neto", Numeric(18, 4), nullable=False)
    iva: Mapped[Decimal] = mapped_column("IVA", Numeric(18, 4), nullable=False)
    total: Mapped[Decimal] = mapped_column("Total", Numeric(18, 4), nullable=False)
    currency: Mapped[str] = mapped_column("Moneda", String(3), nullable=False)
    issued_at: Mapped[datetime] = mapped_column("Emitido_En", DateTime(timezone=True), nullable=False)
    simulated: Mapped[bool] = mapped_column("Simulado", Boolean, nullable=False, server_default=text("true"))


class AceptacionContrato(Base):
    """A provider owner's acceptance of one version of the mandate contract. Insert-only from the API."""

    __tablename__ = "Aceptacion_Contrato"
    __table_args__ = (UniqueConstraint("ID_Perfil", "Version_Contrato", name="uq_contract_acceptance_profile_version"),)

    id: Mapped[UUID] = mapped_column("ID", Uuid(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    profile_id: Mapped[UUID] = mapped_column("ID_Perfil", ForeignKey("Perfil.ID", ondelete="RESTRICT"), nullable=False, index=True)
    accepted_by_user_id: Mapped[UUID] = mapped_column("ID_Usuario", ForeignKey("Usuario.ID", ondelete="RESTRICT"), nullable=False)
    contract_version: Mapped[str] = mapped_column("Version_Contrato", String(40), nullable=False)
    accepted_at: Mapped[datetime] = mapped_column("Fecha_Aceptacion", DateTime(timezone=True), nullable=False, server_default=func.now())
    ip: Mapped[str | None] = mapped_column("Direccion_IP", String(64))
    user_agent: Mapped[str | None] = mapped_column("Navegador", String(512))


class PolizaSeguro(Base):
    """A provider's insurance policy. It counts toward publishing only when approved and inside its validity dates."""

    __tablename__ = "Poliza_Seguro"
    __table_args__ = (
        CheckConstraint("\"Tipo_Cobertura\" IN ('responsabilidad_civil', 'carga')", name="ck_insurance_policy_coverage"),
        CheckConstraint("\"Estado\" IN ('pending', 'approved', 'rejected')", name="ck_insurance_policy_status"),
        CheckConstraint("\"Monto_Asegurado\" > 0", name="ck_insurance_policy_amount_positive"),
        CheckConstraint("\"Vigencia_Hasta\" > \"Vigencia_Desde\"", name="ck_insurance_policy_dates"),
        Index("ix_insurance_policy_profile_status", "ID_Perfil", "Estado"),
    )

    id: Mapped[UUID] = mapped_column("ID", Uuid(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    profile_id: Mapped[UUID] = mapped_column("ID_Perfil", ForeignKey("Perfil.ID", ondelete="RESTRICT"), nullable=False)
    insurer: Mapped[str] = mapped_column("Aseguradora", String(120), nullable=False)
    policy_number: Mapped[str] = mapped_column("Numero_Poliza", String(60), nullable=False)
    coverage_type: Mapped[str] = mapped_column("Tipo_Cobertura", String(30), nullable=False)
    insured_amount: Mapped[int] = mapped_column("Monto_Asegurado", BigInteger, nullable=False)
    valid_from: Mapped[date] = mapped_column("Vigencia_Desde", Date, nullable=False)
    valid_to: Mapped[date] = mapped_column("Vigencia_Hasta", Date, nullable=False)
    pdf_storage_key: Mapped[str] = mapped_column("Clave_PDF", String(512), nullable=False)
    status: Mapped[str] = mapped_column("Estado", String(20), nullable=False, server_default=text("'pending'"))
    rejection_reason: Mapped[str | None] = mapped_column("Motivo_Rechazo", String(500))
    reviewed_at: Mapped[datetime | None] = mapped_column("Fecha_Revision", DateTime(timezone=True))
    reviewed_by: Mapped[UUID | None] = mapped_column("ID_Revisor_Admin", Uuid(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column("Fecha_Creacion", DateTime(timezone=True), nullable=False, server_default=func.now())
