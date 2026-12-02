"""Unit tests for EDI Envelope Segment Terminators & Bots Serializer Delimiter Preservation."""

from __future__ import annotations

import pytest
from seedwork.utils import generate_id

from edi.adapters.outbound.transformer.bots_transformer_adapter import (
    BotsTransformerAdapter,
)
from edi.domain.constants import EdiIdPrefix
from edi.domain.routing.edi_envelope import (
    EdiEnvelope,
    normalize_segment_terminator,
    resolve_segment_terminator_syntax,
)
from edi.domain.routing.enums import (
    EdiEnvelopeStandard,
    EdifactSegmentTerminator,
    X12SegmentTerminator,
)
from edi.domain.transaction.enums import EdiStandard


def test_normalize_segment_terminator_preserves_control_characters() -> None:
    assert normalize_segment_terminator("~") == "~"
    assert normalize_segment_terminator("\n") == "\n"
    assert normalize_segment_terminator("\\n") == "\n"
    assert normalize_segment_terminator("~\n") == "~\n"
    assert normalize_segment_terminator("~\\n") == "~\n"
    assert normalize_segment_terminator("'\n") == "'\n"
    assert normalize_segment_terminator(None) is None


def test_resolve_segment_terminator_syntax_maps_all_x12_modes() -> None:
    tilde = resolve_segment_terminator_syntax(
        X12SegmentTerminator.TILDE.value, EdiEnvelopeStandard.X12
    )
    assert tilde.record_sep == "~"
    assert tilde.add_crlfafterrecord_sep == ""

    lf = resolve_segment_terminator_syntax(
        X12SegmentTerminator.NEWLINE.value, EdiEnvelopeStandard.X12
    )
    assert lf.record_sep == "\n"
    assert lf.add_crlfafterrecord_sep == ""

    tilde_lf = resolve_segment_terminator_syntax(
        X12SegmentTerminator.TILDE_NEWLINE.value, EdiEnvelopeStandard.X12
    )
    assert tilde_lf.record_sep == "~"
    assert tilde_lf.add_crlfafterrecord_sep == "\n"


def test_edi_envelope_create_preserves_newline_terminator() -> None:
    tenant_id = generate_id(EdiIdPrefix.TENANT)
    partner_id = generate_id(EdiIdPrefix.EDI_TRADING_PARTNER)

    lf_res = EdiEnvelope.create(
        tenant_id=tenant_id,
        trading_partner_id=partner_id,
        name="LF X12",
        standard="X12",
        interchange_sender_id="SOOPA",
        interchange_receiver_id="PARTNER",
        gs_sender_id="SOOPA",
        gs_receiver_id="PARTNER",
        segment_terminator="\n",
    )
    assert lf_res.is_ok
    assert lf_res.unwrap().segment_terminator == "\n"


def test_edi_envelope_create_preserves_tilde_newline_terminator() -> None:
    tenant_id = generate_id(EdiIdPrefix.TENANT)
    partner_id = generate_id(EdiIdPrefix.EDI_TRADING_PARTNER)

    tilde_lf_res = EdiEnvelope.create(
        tenant_id=tenant_id,
        trading_partner_id=partner_id,
        name="Tilde+LF X12",
        standard="X12",
        interchange_sender_id="SOOPA",
        interchange_receiver_id="PARTNER",
        gs_sender_id="SOOPA",
        gs_receiver_id="PARTNER",
        segment_terminator="~\n",
    )
    assert tilde_lf_res.is_ok
    assert tilde_lf_res.unwrap().segment_terminator == "~\n"


def test_edi_envelope_rejects_colliding_delimiters() -> None:
    res = EdiEnvelope.create(
        tenant_id=generate_id(EdiIdPrefix.TENANT),
        trading_partner_id=generate_id(EdiIdPrefix.EDI_TRADING_PARTNER),
        name="Invalid",
        standard="X12",
        interchange_sender_id="SOOPA",
        interchange_receiver_id="PARTNER",
        segment_terminator="~\n",
        element_separator="~",
    )
    assert res.is_err


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("terminator", "expected_contains", "forbidden_substring"),
    [
        ("~", "*>~GS*", "~\n"),
        ("\n", "*>\nGS*", "~"),
        ("~\n", "*>~\nGS*", "~GS*"),
    ],
)
async def test_bots_transformer_roundtrip_honors_x12_segment_terminator(
    terminator: str,
    expected_contains: str,
    forbidden_substring: str,
) -> None:
    env_res = EdiEnvelope.create(
        tenant_id=generate_id(EdiIdPrefix.TENANT),
        trading_partner_id=generate_id(EdiIdPrefix.EDI_TRADING_PARTNER),
        name="Carrier 990",
        standard="X12",
        version="004010",
        interchange_sender_id="SOOPA456",
        interchange_receiver_id="PARTNER123",
        gs_sender_id="SOOPA456",
        gs_receiver_id="PARTNER123",
        segment_terminator=terminator,
        element_separator="*",
        subelement_separator=">",
    )
    assert env_res.is_ok
    headers = env_res.unwrap().to_envelope_headers("990")

    transformer = BotsTransformerAdapter()
    payload_990 = {
        "B1": {
            "B101": "SCAC",
            "B102": "SHIP1001",
            "B103": "20261201",
            "B104": "A",
        }
    }
    edi_bytes = await transformer.transform_json_to_edi(
        payload_990,
        edi_headers=headers,
        standard=EdiStandard.X12.value,
        transaction_type="990",
    )
    edi_str = edi_bytes.decode("utf-8")

    assert expected_contains in edi_str
    assert forbidden_substring not in edi_str
    assert edi_str.endswith(terminator)


def test_edifact_terminator_enum_values() -> None:
    assert EdifactSegmentTerminator.APOSTROPHE.value == "'"
    assert EdifactSegmentTerminator.APOSTROPHE_NEWLINE.value == "'\n"
