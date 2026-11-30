"""Bind refund retries to a captured payment and retain a bounded failure reason."""
from alembic import op
import sqlalchemy as sa

revision = "20261130_0002"
down_revision = "20261130_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("Servicio", sa.Column("Reembolso_Cancelacion_Simulado", sa.Boolean()))
    op.add_column("Reembolso", sa.Column("ID_Pago_Capturado", sa.String(200)))
    op.add_column("Reembolso", sa.Column("Motivo_Fallo", sa.String(80)))


def downgrade() -> None:
    op.drop_column("Servicio", "Reembolso_Cancelacion_Simulado")
    op.drop_column("Reembolso", "Motivo_Fallo")
    op.drop_column("Reembolso", "ID_Pago_Capturado")
