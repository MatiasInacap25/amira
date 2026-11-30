"""Add vehicle volume and snapshot shared-trip capacities and reservations."""

from alembic import op
import sqlalchemy as sa

revision = "20261130_0001"
down_revision = "20261129_0001"
branch_labels = None
depends_on = None

COLUMNS = (
    ("Vehiculo", "Volumen_maximo", 3),
    ("Viaje", "Peso_Total", 2),
    ("Viaje", "Volumen_Total", 3),
    ("Servicio", "Peso_Reservado", 2),
    ("Servicio", "Volumen_Reservado", 3),
)


def upgrade() -> None:
    # These tables already have RLS enabled and privileges revoked.
    for table, column, scale in COLUMNS:
        op.add_column(table, sa.Column(column, sa.Numeric(12, scale), nullable=True))
    op.create_check_constraint("ck_vehiculo_max_volume_positive", "Vehiculo", '"Volumen_maximo" IS NULL OR "Volumen_maximo" > 0')


def downgrade() -> None:
    op.drop_constraint("ck_vehiculo_max_volume_positive", "Vehiculo", type_="check")
    for table, column, _ in reversed(COLUMNS):
        op.drop_column(table, column)
