import datetime
import uuid
from typing import cast

from edi.adapters.outbound.transformer.domain.ast_utils import ASTUtils
from edi.adapters.outbound.transformer.domain.envelope.base import BaseEnvelopeBuilder
from edi.domain.exceptions import InvalidMessageFormatError
from edi.domain.routing.edi_envelope import EdiEnvelopeHeaders
from edi.domain.types import AstNode, JsonDict, JsonValue


def _split_syntax_identifier(syntax_identifier: str | None) -> tuple[str, str]:
    raw = (syntax_identifier or "UNOA:3").strip().upper()
    if ":" in raw:
        syntax_id, syntax_ver = raw.split(":", 1)
        return (syntax_id or "UNOA"), (syntax_ver or "3")
    return raw or "UNOA", "3"


def _split_edifact_release(version: str | None) -> tuple[str, str]:
    raw = (version or "D96A").strip().upper()
    if len(raw) >= 2 and raw[0].isalpha():
        return raw[0], raw[1:]
    return "D", "96A"


class EdifactEnvelopeBuilder(BaseEnvelopeBuilder):
    @classmethod
    def _build_unb_segment(
        cls, edi_headers: EdiEnvelopeHeaders, now: datetime.datetime, unb05: str
    ) -> AstNode:
        unb_sender_id = (edi_headers.interchange_sender_id or "").strip()
        unb_receiver_id = (edi_headers.interchange_receiver_id or "").strip()
        if not unb_sender_id or not unb_receiver_id:
            raise InvalidMessageFormatError(
                "Route config missing required UNB sender or receiver ID"
            )
        syntax_id, syntax_version = _split_syntax_identifier(edi_headers.syntax_identifier)
        is_test = edi_headers.usage_indicator == "T"

        unb: JsonDict = {
            "S001.01": syntax_id,
            "S001.02": syntax_version,
            "S002.01": unb_sender_id,
            "S002.02": edi_headers.interchange_sender_qualifier or "14",
            "S003.01": unb_receiver_id,
            "S003.02": edi_headers.interchange_receiver_qualifier or "14",
            "S004.01": now.strftime("%y%m%d"),
            "S004.02": now.strftime("%H%M"),
            "0020": unb05,
        }
        if is_test:
            unb["0035"] = "1"

        return unb

    @classmethod
    def _wrap_transactions(
        cls, transactions: list[AstNode], transaction_type: str, version: str | None
    ) -> list[AstNode]:
        release_version, release_number = _split_edifact_release(version)
        processed_transactions = []
        for i, txn in enumerate(transactions, start=1):
            new_txn: JsonDict = {}
            if "UNH" not in txn:
                new_txn["UNH"] = {
                    "UNH01": f"{i:04d}",
                    "UNH02": {
                        "UNH02.01": transaction_type,
                        "UNH02.02": release_version,
                        "UNH02.03": release_number,
                        "UNH02.04": "UN",
                    },
                }

            for k, v in txn.items():
                if k not in new_txn:
                    new_txn[k] = v

            if "UNT" not in new_txn:
                segment_count = ASTUtils.count_segments(new_txn) + 1
                unh = new_txn.get("UNH")
                unt02 = unh.get("UNH01", f"{i:04d}") if isinstance(unh, dict) else f"{i:04d}"
                new_txn["UNT"] = {
                    "UNT01": str(segment_count),
                    "UNT02": unt02,
                }

            processed_transactions.append(new_txn)
        return processed_transactions

    @classmethod
    def build(cls, edi_headers: EdiEnvelopeHeaders, payload: AstNode | list[AstNode]) -> AstNode:
        now = datetime.datetime.now(datetime.UTC)
        transactions = payload if isinstance(payload, list) else [payload]
        transaction_type = edi_headers.transaction_type or "UNKNOWN"

        unb05 = str(uuid.uuid4().int % 1000000000).zfill(9)

        unb_segment = cls._build_unb_segment(edi_headers, now, unb05)
        processed_transactions = cls._wrap_transactions(
            transactions, transaction_type, edi_headers.version
        )

        unz_segment: JsonDict = {
            "UNZ01": str(len(processed_transactions)),
            "UNZ02": unb05,
        }

        return {
            "interchange_UNB": [
                {
                    "UNB": unb_segment,
                    "transaction_UNH": cast(list[JsonValue], processed_transactions),
                    "UNZ": unz_segment,
                }
            ]
        }
