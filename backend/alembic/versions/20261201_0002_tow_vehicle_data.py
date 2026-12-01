"""Add the towed vehicle data of tow requests."""

import sqlalchemy as sa
from alembic import op

revision = "20261201_0002"
down_revision = "20261201_0001"
branch_labels = None
depends_on = None

# No new table: the columns live on "Formulario_servicio", which already has RLS enabled and privileges revoked.
RLS_TABLES: tuple[str, ...] = ()


def upgrade() -> None:
    op.add_column("Formulario_servicio", sa.Column("Vehiculo_Remolcado_Marca", sa.String(60), nullable=True))
    op.add_column("Formulario_servicio", sa.Column("Vehiculo_Remolcado_Modelo", sa.String(60), nullable=True))
    op.add_column("Formulario_servicio", sa.Column("Vehiculo_Remolcado_Patente", sa.String(10), nullable=True))


def downgrade() -> None:
    op.drop_column("Formulario_servicio", "Vehiculo_Remolcado_Patente")
    op.drop_column("Formulario_servicio", "Vehiculo_Remolcado_Modelo")
    op.drop_column("Formulario_servicio", "Vehiculo_Remolcado_Marca")
