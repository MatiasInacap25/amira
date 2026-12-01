"""Add the private merchandise tax document reference to the service."""

import sqlalchemy as sa
from alembic import op

revision = "20261201_0001"
down_revision = "20261130_0005"
branch_labels = None
depends_on = None

# No new table: the columns live on "Servicio", which already has RLS enabled and privileges revoked from anon/authenticated.
RLS_TABLES: tuple[str, ...] = ()


def upgrade() -> None:
    op.add_column("Servicio", sa.Column("Documento_Mercaderia_Privado", sa.String(512), nullable=True))
    op.add_column("Servicio", sa.Column("Documento_Mercaderia_Subido_En", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("Servicio", "Documento_Mercaderia_Subido_En")
    op.drop_column("Servicio", "Documento_Mercaderia_Privado")
