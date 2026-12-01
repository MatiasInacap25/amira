"""Add the public verification token and content hash to frozen waybills."""

import json
from hashlib import sha256

import sqlalchemy as sa
from alembic import op

revision = "20261201_0003"
down_revision = "20261201_0002"
branch_labels = None
depends_on = None

# No new table: "Service_Waybill" already has RLS enabled and privileges revoked from anon/authenticated.
RLS_TABLES: tuple[str, ...] = ()


def snapshot_hash(snapshot: dict) -> str:
    """Same canonical form as amira_api.waybill.snapshot_hash: sorted keys, compact, crew excluded."""
    payload = json.dumps({**snapshot, "assignments": []}, sort_keys=True, separators=(",", ":"))
    return sha256(payload.encode()).hexdigest()


def upgrade() -> None:
    op.add_column("Service_Waybill", sa.Column("Token_Verificacion", sa.String(64), nullable=True))
    op.add_column("Service_Waybill", sa.Column("Hash_Contenido", sa.String(64), nullable=True))
    op.create_unique_constraint("uq_service_waybill_verification_token", "Service_Waybill", ["Token_Verificacion"])
    token_sql = "replace(gen_random_uuid()::text || gen_random_uuid()::text, '-', '')"
    if op.get_context().as_sql:
        # Offline SQL cannot read rows to hash them: only the token is backfilled; run online to backfill hashes.
        op.execute(f'UPDATE public."Service_Waybill" SET "Token_Verificacion" = {token_sql}')
        return
    connection = op.get_bind()
    table = sa.table(
        "Service_Waybill",
        sa.column("ID_Servicio", sa.Uuid()), sa.column("Contenido", sa.JSON()),
        sa.column("Token_Verificacion", sa.String()), sa.column("Hash_Contenido", sa.String()),
    )
    # Cartas frozen before this migration get a token (two random UUIDs, 244 bits) and the hash of their snapshot.
    for service_id, snapshot in connection.execute(sa.select(table.c.ID_Servicio, table.c.Contenido)).all():
        token = connection.execute(sa.text(f"SELECT {token_sql}")).scalar_one()
        connection.execute(
            table.update().where(table.c.ID_Servicio == service_id)
            .values(Token_Verificacion=token, Hash_Contenido=snapshot_hash(snapshot))
        )


def downgrade() -> None:
    op.drop_constraint("uq_service_waybill_verification_token", "Service_Waybill", type_="unique")
    op.drop_column("Service_Waybill", "Hash_Contenido")
    op.drop_column("Service_Waybill", "Token_Verificacion")
