"""Pure unit tests for EDI Tool AST metadata extraction, Postman API payloads, and version overrides."""

from __future__ import annotations

from seedwork.domain.types import JsonValue

from edi.domain.transaction.edi_tool_payload import (
    DEFAULT_TOOL_ACCOUNT_PLACEHOLDER,
    NormalizedBusinessJsonInput,
    NormalizedTransactionsInput,
    apply_version_to_ast,
    detect_edi_standard_from_raw,
    extract_edi_tool_metadata,
    normalize_json_to_edi_input,
    resolve_default_version,
)
from edi.domain.transaction.enums import EdiStandard


def test_detect_edi_standard_from_raw_identifies_edifact_headers() -> None:
    assert (
        detect_edi_standard_from_raw(b"UNA:+.? 'UNB+UNOC:3+A+B+260101:1200+1'")
        == EdiStandard.EDIFACT
    )
    assert detect_edi_standard_from_raw(b"UNB+UNOC:3+A+B+260101:1200+1'") == EdiStandard.EDIFACT
    assert detect_edi_standard_from_raw(b"ISA*00*          *00*          *") == EdiStandard.X12


def test_extract_edi_tool_metadata_parses_x12_version_strips_st_se() -> None:
    ast_dict = {
        "interchange_ISA": [
            {
                "ISA": {"ISA12": "00304"},
                "group_GS": [
                    {
                        "GS": {"GS08": "003040"},
                        "transaction_ST": [
                            {
                                "ST": {"ST01": "204", "ST02": "0001"},
                                "B2": {"B202": "TOHL"},
                                "B2A": {"B2A01": "00", "B2A02": "LT"},
                                "SE": {"SE01": "4", "SE02": "0001"},
                            }
                        ],
                    }
                ],
            }
        ]
    }

    extracted = extract_edi_tool_metadata(ast_dict)

    assert extracted.standard == EdiStandard.X12
    assert extracted.version == "003040"
    assert extracted.transaction_type == "204"
    assert extracted.api_payload == {
        "account_id": DEFAULT_TOOL_ACCOUNT_PLACEHOLDER,
        "transaction_type": "204",
        "payload": [
            {
                "B2": {"B202": "TOHL"},
                "B2A": {"B2A01": "00", "B2A02": "LT"},
            }
        ],
    }


def test_extract_edi_tool_metadata_parses_bots_edifact_transaction_unh() -> None:
    ast_dict = {
        "interchange_UNB": [
            {
                "UNB": {"S001.0001": "UNOC", "S001.0002": "3"},
                "transaction_UNH": [
                    {
                        "UNH": {
                            "0062": "1",
                            "S009.0065": "ORDERS",
                            "S009.0052": "D",
                            "S009.0054": "96A",
                            "S009.0051": "UN",
                        },
                        "BGM": {"C002.1001": "220"},
                        "UNT": {"0074": "3", "0062": "1"},
                    }
                ],
            }
        ]
    }

    extracted = extract_edi_tool_metadata(ast_dict)

    assert extracted.standard == EdiStandard.EDIFACT
    assert extracted.version == "D96A"
    assert extracted.transaction_type == "ORDERS"
    assert extracted.api_payload == {
        "account_id": DEFAULT_TOOL_ACCOUNT_PLACEHOLDER,
        "transaction_type": "ORDERS",
        "payload": [{"BGM": {"C002.1001": "220"}}],
    }


def test_extract_edi_tool_metadata_ignores_boolean_field_values() -> None:
    ast_dict = {
        "interchange_ISA": [
            {
                "ISA": {"ISA12": True},
                "group_GS": [
                    {
                        "GS": {"GS08": False},
                        "transaction_ST": [{"ST": {"ST01": True}}],
                    }
                ],
            }
        ]
    }

    extracted = extract_edi_tool_metadata(ast_dict)

    assert extracted.version is None
    assert extracted.transaction_type is None
    assert extracted.api_payload is None


def test_extract_edi_tool_metadata_omits_api_payload_for_heterogeneous_interchange() -> None:
    ast_dict = {
        "interchange_ISA": [
            {
                "ISA": {"ISA12": "00401"},
                "group_GS": [
                    {
                        "GS": {"GS08": "004010"},
                        "transaction_ST": [
                            {"ST": {"ST01": "204", "ST02": "0001"}, "B2": {"B202": "A"}},
                            {"ST": {"ST01": "214", "ST02": "0002"}, "B10": {"B1001": "B"}},
                        ],
                    }
                ],
            }
        ]
    }

    extracted = extract_edi_tool_metadata(ast_dict)

    assert extracted.transaction_type == "204"
    assert extracted.api_payload is None


def test_normalize_json_to_edi_input_unwraps_postman_api_payload() -> None:
    postman_json = {
        "account_id": "LOGIFLOW",
        "transaction_type": "204",
        "payload": [{"B2": {"B202": "TOHL"}, "B2A": {"B2A01": "00", "B2A02": "LT"}}],
    }

    normalized = normalize_json_to_edi_input(postman_json)

    assert normalized is not None
    assert isinstance(normalized, NormalizedTransactionsInput)
    assert normalized.standard == EdiStandard.X12
    assert normalized.transaction_type == "204"
    assert normalized.transactions == [
        {"B2": {"B202": "TOHL"}, "B2A": {"B2A01": "00", "B2A02": "LT"}}
    ]


def test_normalize_json_to_edi_input_rejects_empty_dict() -> None:
    assert normalize_json_to_edi_input({}) is None


def test_apply_version_to_ast_updates_x12_isa_gs_versions() -> None:
    ast_dict = {
        "interchange_ISA": [
            {
                "ISA": {"ISA12": "00401"},
                "group_GS": [{"GS": {"GS08": "004010"}, "transaction_ST": []}],
            }
        ]
    }

    updated = apply_version_to_ast(ast_dict, standard=EdiStandard.X12, version="003040")

    interchanges = updated["interchange_ISA"]
    assert isinstance(interchanges, list)
    isa = interchanges[0]["ISA"]
    gs = interchanges[0]["group_GS"][0]["GS"]
    assert isa["ISA12"] == "00304"
    assert gs["GS08"] == "003040"


def test_apply_version_to_ast_updates_edifact_unh_version_release() -> None:
    ast_dict = {
        "interchange_UNB": [
            {
                "UNB": {"S001.0001": "UNOC"},
                "transaction_UNH": [
                    {
                        "UNH": {
                            "0062": "1",
                            "S009.0065": "ORDERS",
                            "S009.0052": "D",
                            "S009.0054": "96A",
                        }
                    }
                ],
                "group_UNG": [
                    {
                        "UNG": {"0038": "ORDERS"},
                        "transaction_UNH": [
                            {
                                "UNH": {
                                    "0062": "2",
                                    "S009.0065": "ORDERS",
                                    "S009.0052": "D",
                                    "S009.0054": "96A",
                                }
                            }
                        ],
                    }
                ],
            }
        ]
    }

    updated = apply_version_to_ast(ast_dict, standard=EdiStandard.EDIFACT, version="D01B")

    ic = updated["interchange_UNB"][0]
    direct_unh = ic["transaction_UNH"][0]["UNH"]
    grouped_unh = ic["group_UNG"][0]["transaction_UNH"][0]["UNH"]
    assert direct_unh["S009.0052"] == "D"
    assert direct_unh["S009.0054"] == "01B"
    assert grouped_unh["S009.0052"] == "D"
    assert grouped_unh["S009.0054"] == "01B"


def test_resolve_default_version_falls_back_by_standard() -> None:
    assert resolve_default_version(EdiStandard.X12, None) == "005010"
    assert resolve_default_version(EdiStandard.EDIFACT, None) == "D96A"
    assert resolve_default_version(EdiStandard.X12, " 003040 ") == "003040"


def test_normalize_json_to_edi_input_keeps_x12_with_dtm_segment() -> None:
    x12_with_dtm: JsonValue = {
        "payload": [{"ST": {"ST01": "850"}, "DTM": [{"DTM01": "002", "DTM02": "20260101"}]}]
    }
    normalized = normalize_json_to_edi_input(x12_with_dtm)
    assert normalized is not None
    assert normalized.standard == EdiStandard.X12


def test_normalize_json_to_edi_input_detects_bare_business_json() -> None:
    biz: JsonValue = {
        "schema_version": "1.0",
        "document_type": "load_tender",
        "transaction_type": "204",
        "standard": "x12",
        "shipment_id": "30773883",
    }
    normalized = normalize_json_to_edi_input(biz)
    assert isinstance(normalized, NormalizedBusinessJsonInput)
    assert normalized.standard == EdiStandard.X12
    assert normalized.transaction_type == "204"
    assert len(normalized.documents) == 1


def test_normalize_json_to_edi_input_detects_wrapped_business_json_api_payload() -> None:
    wrapped: JsonValue = {
        "account_id": "<PARTNER_ACCOUNT_ID>",
        "transaction_type": "204",
        "payload": {
            "schema_version": "1.0",
            "document_type": "load_tender",
            "shipment_id": "30773883",
        },
    }
    normalized = normalize_json_to_edi_input(wrapped)
    assert isinstance(normalized, NormalizedBusinessJsonInput)
    assert normalized.standard == EdiStandard.X12
    assert normalized.transaction_type == "204"
    assert normalized.documents[0]["shipment_id"] == "30773883"


def test_normalize_json_to_edi_input_infers_edifact_standard_from_business_json() -> None:
    edifact_biz: JsonValue = {
        "schema_version": "1.0",
        "document_type": "purchase_order",
        "standard": "edifact",
        "transaction_type": "ORDERS",
    }
    normalized = normalize_json_to_edi_input(edifact_biz, explicit_standard=EdiStandard.X12)
    assert isinstance(normalized, NormalizedBusinessJsonInput)
    assert normalized.standard == EdiStandard.EDIFACT
    assert normalized.transaction_type == "ORDERS"
