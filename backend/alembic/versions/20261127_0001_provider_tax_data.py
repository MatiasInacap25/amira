"""Add private provider tax data without backfilling existing profiles."""

from alembic import op
import sqlalchemy as sa

revision = "20261127_0001"
down_revision = "20261125_0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("Perfil", sa.Column("Razon_Social", sa.String(160), nullable=True))
    op.add_column("Perfil", sa.Column("Giro_Codigo", sa.String(6), nullable=True))
    op.add_column("Perfil", sa.Column("Giro_Descripcion", sa.String(200), nullable=True))
    op.add_column("Perfil", sa.Column("Direccion_Tributaria", sa.String(200), nullable=True))
    op.add_column("Perfil", sa.Column("Codigo_Comuna_Tributaria", sa.String(5), nullable=True))
    op.add_column("Perfil", sa.Column("Fecha_Inicio_Actividades", sa.Date(), nullable=True))
    op.add_column("Perfil", sa.Column("Estado_Tributario", sa.String(20), nullable=True))
    op.add_column("Perfil", sa.Column("Motivo_Rechazo_Tributario", sa.String(500), nullable=True))
    op.add_column("Perfil", sa.Column("Fecha_Revision_Tributaria", sa.DateTime(timezone=True), nullable=True))
    op.create_foreign_key(
        "fk_perfil_tax_commune", "Perfil", "Comunas", ["Codigo_Comuna_Tributaria"], ["Codigo"], ondelete="RESTRICT",
    )
    op.create_check_constraint(
        "ck_perfil_tax_status", "Perfil", "\"Estado_Tributario\" IN ('pending', 'verified', 'rejected')",
    )
    op.create_check_constraint(
        "ck_perfil_tax_legal_name_company", "Perfil", "\"Razon_Social\" IS NULL OR kind = 'company'",
    )
    op.execute("""
        DO $$
        BEGIN
            ALTER TABLE public."Perfil" ENABLE ROW LEVEL SECURITY;
            REVOKE ALL PRIVILEGES ON TABLE public."Perfil" FROM PUBLIC;
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
                REVOKE ALL PRIVILEGES ON TABLE public."Perfil" FROM anon;
            END IF;
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
                REVOKE ALL PRIVILEGES ON TABLE public."Perfil" FROM authenticated;
            END IF;
        END $$;
    """)


def downgrade() -> None:
    op.drop_constraint("ck_perfil_tax_legal_name_company", "Perfil", type_="check")
    op.drop_constraint("ck_perfil_tax_status", "Perfil", type_="check")
    op.drop_constraint("fk_perfil_tax_commune", "Perfil", type_="foreignkey")
    for name in (
        "Fecha_Revision_Tributaria", "Motivo_Rechazo_Tributario", "Estado_Tributario", "Fecha_Inicio_Actividades",
        "Codigo_Comuna_Tributaria", "Direccion_Tributaria", "Giro_Descripcion", "Giro_Codigo", "Razon_Social",
    ):
        op.drop_column("Perfil", name)
