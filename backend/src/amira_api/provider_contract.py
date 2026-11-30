"""The mandate contract a provider owner accepts before publishing, and the check that the current version is accepted.

The current contract lives in code, so a new ``version`` makes every earlier acceptance stale: the owner must accept
again to publish. The text is a demo draft, not reviewed by a lawyer, and says so in ``notice``.
"""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from amira_api.models import AceptacionContrato

CONTRACT_NOTICE = "Borrador para la demo, no revisado por un abogado."


@dataclass(frozen=True)
class Contract:
    version: str
    title: str
    body: str
    notice: str


CURRENT_CONTRACT = Contract(
    version="2026-11-29",
    title="Contrato de mandato de cobro con Amira",
    notice=CONTRACT_NOTICE,
    body="""1. Mandato de cobro. El transportista, que es quien presta el servicio de flete y emite la boleta al cliente, encarga a Amira cobrar en su nombre y por su cuenta el precio de cada servicio contratado por la plataforma. Amira actúa como mandataria de cobro y no presta el servicio de transporte.

2. Comisión. Amira cobra una comisión de 10 % del precio del servicio, con IVA incluido. Amira factura esa comisión al transportista.

3. Liberación del pago. Amira libera el pago una vez completado el servicio y vencido el plazo de reclamo del cliente, o cuando el cliente da su conformidad antes. El pago se abona a la cuenta bancaria registrada por el transportista, que debe pertenecer al mismo RUT del perfil.

4. Responsabilidad sobre la carga. El transportista responde por la carga desde que la recibe hasta que la entrega, por su póliza de seguro vigente, por sus vehículos y por sus conductores.

5. Reclamos. Si el cliente presenta un reclamo dentro del plazo, Amira retiene el pago hasta que el reclamo se resuelva, y lo libera o lo devuelve al cliente según la resolución.

6. Vigencia y cambios. Si Amira publica una nueva versión de este contrato, el transportista debe aceptarla para publicar su perfil.""",
)


def current_contract() -> Contract:
    return CURRENT_CONTRACT


def accepted_acceptance(session: Session, profile_id: UUID) -> AceptacionContrato | None:
    """The acceptance of the current contract version for this profile, when there is one."""
    return session.execute(
        select(AceptacionContrato).where(
            AceptacionContrato.profile_id == profile_id,
            AceptacionContrato.contract_version == current_contract().version,
        )
    ).scalar_one_or_none()
