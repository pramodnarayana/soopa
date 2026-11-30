"""Routing Domain Constants."""

from typing import Final

# Used in InboundRoute.transaction_type and OutboundRoute.transaction_type
# to mean "match any transaction type".
WILDCARD_TRANSACTION_TYPE: Final[str] = "*"
