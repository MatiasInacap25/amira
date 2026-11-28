"""Tax identity shared by the provider settings and simulated tax documents."""

from amira_api.models import Perfil


def provider_tax_identity(profile: Perfil) -> tuple[str | None, str | None]:
    if profile.kind == "company":
        return profile.legal_name, profile.company_tax_id
    owner = profile.owner
    return f"{owner.first_name} {owner.last_name}", owner.national_id
