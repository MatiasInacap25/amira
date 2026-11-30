"""Add provider contract acceptances and insurance policies (both private, additive)."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20261129_0001"
down_revision = "20261127_0001"
branch_labels = None
depends_on = None

TABLES = ("Aceptacion_Contrato", "Poliza_Seguro")
RLS_TABLES = TABLES


def upgrade() -> None:
    op.create_table(
        "Aceptacion_Contrato",
        sa.Column("ID", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("ID_Perfil", postgresql.UUID(as_uuid=True), sa.ForeignKey("Perfil.ID", ondelete="RESTRICT"), nullable=False),
        sa.Column("ID_Usuario", postgresql.UUID(as_uuid=True), sa.ForeignKey("Usuario.ID", ondelete="RESTRICT"), nullable=False),
        sa.Column("Version_Contrato", sa.String(40), nullable=False),
        sa.Column("Fecha_Aceptacion", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("Direccion_IP", sa.String(64), nullable=True),
        sa.Column("Navegador", sa.String(512), nullable=True),
        sa.UniqueConstraint("ID_Perfil", "Version_Contrato", name="uq_contract_acceptance_profile_version"),
    )
    op.create_index("ix_Aceptacion_Contrato_ID_Perfil", "Aceptacion_Contrato", ["ID_Perfil"])
    op.create_table(
        "Poliza_Seguro",
        sa.Column("ID", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("ID_Perfil", postgresql.UUID(as_uuid=True), sa.ForeignKey("Perfil.ID", ondelete="RESTRICT"), nullable=False),
        sa.Column("Aseguradora", sa.String(120), nullable=False),
        sa.Column("Numero_Poliza", sa.String(60), nullable=False),
        sa.Column("Tipo_Cobertura", sa.String(30), nullable=False),
        sa.Column("Monto_Asegurado", sa.BigInteger(), nullable=False),
        sa.Column("Vigencia_Desde", sa.Date(), nullable=False),
        sa.Column("Vigencia_Hasta", sa.Date(), nullable=False),
        sa.Column("Clave_PDF", sa.String(512), nullable=False),
        sa.Column("Estado", sa.String(20), nullable=False, server_default=sa.text("'pending'")),
        sa.Column("Motivo_Rechazo", sa.String(500), nullable=True),
        sa.Column("Fecha_Revision", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ID_Revisor_Admin", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("Fecha_Creacion", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("\"Tipo_Cobertura\" IN ('responsabilidad_civil', 'carga')", name="ck_insurance_policy_coverage"),
        sa.CheckConstraint("\"Estado\" IN ('pending', 'approved', 'rejected')", name="ck_insurance_policy_status"),
        sa.CheckConstraint("\"Monto_Asegurado\" > 0", name="ck_insurance_policy_amount_positive"),
        sa.CheckConstraint("\"Vigencia_Hasta\" > \"Vigencia_Desde\"", name="ck_insurance_policy_dates"),
    )
    op.create_index("ix_insurance_policy_profile_status", "Poliza_Seguro", ["ID_Perfil", "Estado"])
    for table in TABLES:
        op.execute(f"""
            DO $$
            BEGIN
                ALTER TABLE public."{table}" ENABLE ROW LEVEL SECURITY;
                REVOKE ALL PRIVILEGES ON TABLE public."{table}" FROM PUBLIC;
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
                    REVOKE ALL PRIVILEGES ON TABLE public."{table}" FROM anon;
                END IF;
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
                    REVOKE ALL PRIVILEGES ON TABLE public."{table}" FROM authenticated;
                END IF;
            END $$;
        """)


def downgrade() -> None:
    op.drop_table("Poliza_Seguro")
    op.drop_table("Aceptacion_Contrato")
