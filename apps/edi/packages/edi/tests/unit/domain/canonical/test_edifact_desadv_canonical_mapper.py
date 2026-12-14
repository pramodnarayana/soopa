"""Pure domain unit tests for EDIFACT DESADV (AdvanceShipNotice) canonical mapper."""

from __future__ import annotations

from seedwork.domain.types import JsonDict, JsonValue

from edi.domain.canonical import CanonicalMappedDocument, build_default_canonical_registry
from edi.domain.transaction.enums import EdiStandard

_FORBIDDEN_KEYS = frozenset({"extensions", "CPS_extra", "LIN_extra", "level_code"})


def _collect_keys(node: JsonValue) -> set[str]:
    found: set[str] = set()
    if isinstance(node, dict):
        for k, v in node.items():
            found.add(k)
            found.update(_collect_keys(v))
    elif isinstance(node, list):
        for item in node:
            found.update(_collect_keys(item))
    return found


def _sample_bots_desadv_d01b_ast() -> JsonDict:
    return {
        "BGM": {"C002.1001": "351", "C106.1004": "DES-2026-99", "1225": "9"},
        "DTM": [{"C507.2005": "11", "C507.2380": "20261214", "C507.2379": "102"}],
        "loop_RFF": [{"RFF": {"C506.1153": "BM", "C506.1154": "BOL-99"}}],
        "loop_NAD": [
            {"NAD": {"3035": "ST", "C082.3039": "DC-09", "C080.3036#1": "Euro Hub"}},
        ],
        "loop_TDT": [
            {"TDT": {"8051": "20", "C220.8067": "3", "C040.3127": "DHLF"}},
        ],
        "loop_CPS": [
            {
                "CPS": {"7164": "1"},
                "loop_PAC": [
                    {
                        "PAC": {"7224": "2", "C202.7065": "201"},
                        "loop_PCI": [
                            {
                                "PCI": {"4233": "33E"},
                                "loop_GIN": [
                                    {"GIN": {"7405": "BJ", "C208#1.7402#1": "340123450000000112"}}
                                ],
                            }
                        ],
                    }
                ],
                "loop_LIN": [
                    {
                        "LIN": {"1082": "1", "C212.7140": "4006381333931", "C212.7143": "EN"},
                        "PIA": [{"4347": "1", "C212#1.7140": "ITEM-100", "C212#1.7143": "SA"}],
                        "IMD": [{"7077": "F", "C273.7008#1": "ORG WAFFLES"}],
                        "QTY": [{"C186.6063": "12", "C186.6060": "60", "C186.6411": "PCE"}],
                    }
                ],
            }
        ],
        "CNT": [{"C270.6069": "2", "C270.6066": "1"}],
    }


def test_edifact_desadv_d01b_projects_business_json() -> None:
    registry = build_default_canonical_registry()
    fwd_res = registry.map_to_business_json(
        EdiStandard.EDIFACT,
        "DESADV",
        _sample_bots_desadv_d01b_ast(),
        standard_version="D01B",
    )
    assert fwd_res.is_ok
    mapped = fwd_res.unwrap()
    assert isinstance(mapped, CanonicalMappedDocument)
    assert mapped.document_type == "advance_ship_notice"
    assert mapped.transaction_type == "DESADV"
    assert mapped.standard == EdiStandard.EDIFACT
    assert mapped.payload["asn_id"] == "DES-2026-99"
    assert mapped.payload["hierarchy_nodes"][0]["marks"] == ["340123450000000112"]
    assert mapped.payload["hierarchy_nodes"][1]["description"] == "ORG WAFFLES"
    assert (_collect_keys(mapped.payload) & _FORBIDDEN_KEYS) == set()


def test_edifact_desadv_d01b_round_trips_to_bots_ast() -> None:
    registry = build_default_canonical_registry()
    fwd_res = registry.map_to_business_json(
        EdiStandard.EDIFACT,
        "DESADV",
        _sample_bots_desadv_d01b_ast(),
        standard_version="D01B",
    )
    assert fwd_res.is_ok
    mapped = fwd_res.unwrap()
    assert isinstance(mapped, CanonicalMappedDocument)

    ast_res = registry.to_bots_ast(mapped.payload)
    assert ast_res.is_ok
    rebuilt = ast_res.unwrap()
    assert rebuilt["BGM"]["C106.1004"] == "DES-2026-99"
    assert (
        rebuilt["loop_CPS"][0]["loop_PAC"][0]["loop_PCI"][0]["loop_GIN"][0]["GIN"]["C208#1.7402#1"]
        == "340123450000000112"
    )
    assert rebuilt["loop_CPS"][0]["loop_LIN"][0]["LIN"]["C212.7140"] == "4006381333931"
