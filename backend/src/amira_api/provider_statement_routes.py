"""Owner-only account statement of the provider profile, as JSON and as CSV."""

from datetime import date, timezone
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response

from amira_api.admin.csv_export import EXPORT_LIMIT, export_csv
from amira_api.provider_service_routes import MAX_OFFSET, MAX_PAGE_SIZE, CurrentUser, Database, _provider_viewer
from amira_api.provider_statement import SANTIAGO, statement_rows, statement_totals
from amira_api.provider_statement_schemas import StatementPage, StatementRow

router = APIRouter(prefix="/api/provider/statement", tags=["provider-statement"])
STATE_LABELS = {
    "pagado": "Pagado", "por_liberar": "Por liberar", "retenido": "Retenido por reclamo", "reembolsado": "Reembolsado",
}
CSV_HEADERS = (
    "Fecha de pago", "Servicio", "Fecha del servicio", "Tipo de servicio", "Origen", "Destino", "Cobrado (CLP)",
    "Comisión (CLP)", "Transferido (CLP)", "Reembolsado (CLP)", "Estado", "Fecha de transferencia", "Valores estimados",
)
DateFrom = Annotated[date | None, Query(alias="from")]
DateTo = Annotated[date | None, Query(alias="to")]


def _owner_rows(current_user, session, date_from: date | None, date_to: date | None) -> list[StatementRow]:
    viewer = _provider_viewer(session, current_user)
    if not viewer.is_owner:
        raise HTTPException(status_code=403, detail="Only the profile owner can read the account statement.")
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=422, detail="The start date must not be after the end date.")
    return statement_rows(session, viewer.owned_profile_id, date_from, date_to)


@router.get("", response_model=StatementPage)
def get_statement(
    current_user: CurrentUser,
    session: Database,
    date_from: DateFrom = None,
    date_to: DateTo = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 20,
    offset: Annotated[int, Query(ge=0, le=MAX_OFFSET)] = 0,
) -> StatementPage:
    rows = _owner_rows(current_user, session, date_from, date_to)
    return StatementPage(
        items=rows[offset:offset + limit], total=len(rows), limit=limit, offset=offset, totals=statement_totals(rows)
    )


def _date(value) -> str:
    if not value:
        return ""
    # Stored values may come back naive (UTC); the period filter selects by Santiago day, so print that day.
    aware = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    return aware.astimezone(SANTIAGO).date().isoformat()


@router.get("/export.csv")
def export_statement(
    current_user: CurrentUser, session: Database, date_from: DateFrom = None, date_to: DateTo = None
) -> Response:
    rows = _owner_rows(current_user, session, date_from, date_to)[:EXPORT_LIMIT]
    return export_csv(
        "estado-de-cuenta",
        CSV_HEADERS,
        (
            (_date(row.paid_at), str(row.service_id), _date(row.service_at), row.service_type_name,
             row.origin_commune or "", row.destination_commune or "", row.collected, row.commission, row.transferred,
             row.refunded, STATE_LABELS[row.state], _date(row.payout_date), "sí" if row.estimated else "no")
            for row in rows
        ),
    )
