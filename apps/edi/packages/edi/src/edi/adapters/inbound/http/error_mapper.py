"""HTTP boundary error mapper for EDI first-class domain/application errors."""

from __future__ import annotations

from typing import NoReturn

from fastapi import HTTPException, status

from edi.domain.exceptions import EdiError, EdiErrorCode

_NOT_FOUND_CODES: frozenset[EdiErrorCode] = frozenset(
    {
        EdiErrorCode.ROUTE_NOT_FOUND,
        EdiErrorCode.ENVELOPE_NOT_FOUND,
        EdiErrorCode.ACCOUNT_NOT_FOUND,
        EdiErrorCode.LOCAL_AS2_PROFILE_NOT_FOUND,
        EdiErrorCode.TRADING_PARTNER_NOT_FOUND,
        EdiErrorCode.AS2_CONNECTION_NOT_FOUND,
        EdiErrorCode.SFTP_CONNECTION_NOT_FOUND,
        EdiErrorCode.PARTNER_NOT_FOUND,
        EdiErrorCode.TRACE_NOT_FOUND,
    }
)

_CONFLICT_CODES: frozenset[EdiErrorCode] = frozenset(
    {
        EdiErrorCode.ENVELOPE_ALREADY_EXISTS,
        EdiErrorCode.ENVELOPE_IN_USE,
        EdiErrorCode.ACCOUNT_ALREADY_EXISTS,
        EdiErrorCode.ACCOUNT_IN_USE,
        EdiErrorCode.OUTBOUND_ROUTE_ALREADY_EXISTS,
        EdiErrorCode.LOCAL_AS2_PROFILE_ALREADY_EXISTS,
        EdiErrorCode.LOCAL_AS2_PROFILE_IN_USE,
        EdiErrorCode.TRADING_PARTNER_ALREADY_EXISTS,
        EdiErrorCode.TRADING_PARTNER_IN_USE,
        EdiErrorCode.AS2_CONNECTION_ALREADY_EXISTS,
        EdiErrorCode.AS2_CONNECTION_IN_USE,
        EdiErrorCode.SFTP_CONNECTION_IN_USE,
        EdiErrorCode.PARTNER_ALREADY_EXISTS,
        EdiErrorCode.PARTNER_IN_USE,
    }
)

_UNPROCESSABLE_CODES: frozenset[EdiErrorCode] = frozenset(
    {
        EdiErrorCode.INVALID_CONTENT_MATCH_RULE,
        EdiErrorCode.CANONICAL_SCHEMA_INVALID,
    }
)


def raise_http_for_edi_error(error: EdiError, *, not_found_status: int | None = None) -> NoReturn:
    """Translates a typed `EdiError` value object into a FastAPI `HTTPException`."""
    if error.code in _NOT_FOUND_CODES:
        status_code = (
            not_found_status if not_found_status is not None else status.HTTP_404_NOT_FOUND
        )
    elif error.code in _CONFLICT_CODES:
        status_code = status.HTTP_409_CONFLICT
    elif error.code in _UNPROCESSABLE_CODES:
        status_code = status.HTTP_422_UNPROCESSABLE_ENTITY
    elif error.code == EdiErrorCode.INTERNAL_ERROR:
        status_code = status.HTTP_500_INTERNAL_SERVER_ERROR
    else:
        status_code = status.HTTP_400_BAD_REQUEST

    raise HTTPException(status_code=status_code, detail=error.message)
