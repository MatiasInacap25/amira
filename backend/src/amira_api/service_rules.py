"""Per service type switches. Keeping them here lets a rule be changed in one place."""

TOW_SLUG = "grua"

# Service types without a carta de porte. Whether a towed vehicle counts as third-party cargo is not settled
# legally, so tow services are exempt for now. Remove "grua" here to require the waybill again.
WAYBILL_EXEMPT_SLUGS = frozenset({TOW_SLUG})
