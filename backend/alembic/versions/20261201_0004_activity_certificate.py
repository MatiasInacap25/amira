"""Store private activity-start certificate references without changing legacy tax data."""

from alembic import op
import sqlalchemy as sa

revision = "20261201_0004"
down_revision = "20261201_0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("Perfil", sa.Column("Clave_Certificado_Inicio_Actividades", sa.String(512), nullable=True))
    op.add_column("Perfil", sa.Column("Fecha_Carga_Certificado_Inicio_Actividades", sa.DateTime(timezone=True), nullable=True))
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
    op.drop_column("Perfil", "Fecha_Carga_Certificado_Inicio_Actividades")
    op.drop_column("Perfil", "Clave_Certificado_Inicio_Actividades")
