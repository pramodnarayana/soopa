"""Trading Partner, Account & Connection Domain Enumerations."""

from enum import StrEnum

__all__ = [
    "PartnerAccountStatus",
    "PartnerEnvironment",
    "TradingPartnerStatus",
]


class PartnerEnvironment(StrEnum):
    """Deployment/runtime environment for a Local AS2 Profile or Partner Connection."""

    PROD = "PROD"
    TEST = "TEST"


class TradingPartnerStatus(StrEnum):
    """Business lifecycle status of a protocol-agnostic TradingPartner."""

    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"


class PartnerAccountStatus(StrEnum):
    """Business lifecycle status of a PartnerAccount under a TradingPartner."""

    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"
