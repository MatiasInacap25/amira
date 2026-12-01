"""Add optional package counts and private, signed service waybills."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from alembic import op

revision = "20261130_0005"
down_revision = "20261130_0004"
branch_labels = None
depends_on = None

RLS_TABLES = ("Service_Waybill",)


def upgrade() -> None:
    op.add_column("Formulario_servicio", sa.Column("Cantidad_Bultos", sa.Integer(), nullable=True))
    op.create_check_constraint("ck_form_package_count_positive", "Formulario_servicio", '"Cantidad_Bultos" >= 1')
    op.create_table(
        "Service_Waybill",
        sa.Column("ID_Servicio", sa.Uuid(), sa.ForeignKey("Servicio.ID", ondelete="CASCADE"), primary_key=True),
        sa.Column("Contenido", JSONB(), nullable=False),
        sa.Column("Firma_Cargador", JSONB()),
        sa.Column("Firma_Porteador", JSONB()),
    )
    for table in RLS_TABLES:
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
    op.drop_table("Service_Waybill")
    op.drop_constraint("ck_form_package_count_positive", "Formulario_servicio", type_="check")
    op.drop_column("Formulario_servicio", "Cantidad_Bultos")
