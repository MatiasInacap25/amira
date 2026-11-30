"""Record private provider declarations for electronic boletas."""

from alembic import op
import sqlalchemy as sa

revision = "20261130_0003"
down_revision = "20261130_0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("Perfil", sa.Column("Declara_Habilitacion_Boleta", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("Perfil", sa.Column("Fecha_Declaracion_Habilitacion_Boleta", sa.DateTime(timezone=True), nullable=True))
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
    op.drop_column("Perfil", "Fecha_Declaracion_Habilitacion_Boleta")
    op.drop_column("Perfil", "Declara_Habilitacion_Boleta")
