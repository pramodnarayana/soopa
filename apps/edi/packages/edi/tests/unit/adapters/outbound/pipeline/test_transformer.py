import pytest

from edi.adapters.outbound.transformer.bots_transformer_adapter import BotsTransformerAdapter
from edi.adapters.outbound.transformer.domain.parsed_payload import ParsedEdiPayload, TransactionSet
from edi.domain.routing.edi_envelope import EdiEnvelopeHeaders

pytestmark = pytest.mark.asyncio


class FakeBotsEDIAdapter:
    async def transform(
        self, payload: bytes, editype: str | None = None, messagetype: str | None = None
    ) -> ParsedEdiPayload:
        return ParsedEdiPayload(
            sender_id="A",
            receiver_id="B",
            interchange_control_number="1",
            transactions=[
                TransactionSet(
                    transaction_type="850",
                    control_number="1",
                    gs_sender_id="GS_SENDER",
                    gs_receiver_id="GS_RECEIVER",
                    data={"foo": "bar"},
                )
            ],
        )

    def serialize_to_edi(
        self,
        ast: dict,
        standard: str,
        *,
        segment_terminator: str | None = None,
        element_separator: str | None = None,
        subelement_separator: str | None = None,
    ) -> tuple[str, list[str]]:
        _ = (ast, standard, segment_terminator, element_separator, subelement_separator)
        return "ISA*...~", []


async def test_bots_transformer_edi_to_json() -> None:
    fake_adapter = FakeBotsEDIAdapter()
    adapter = BotsTransformerAdapter(adapter=fake_adapter)

    result = await adapter.transform_edi_to_json(b"ISA*00*", "X12", "850")

    assert result is not None
    assert len(result) == 1
    txn = result[0]
    assert txn.transaction_type == "850"
    assert txn.isa_sender_id == "A"
    assert txn.isa_receiver_id == "B"
    assert txn.gs_sender_id == "GS_SENDER"
    assert txn.gs_receiver_id == "GS_RECEIVER"
    assert txn.control_number == "1"
    assert txn.payload == {"foo": "bar"}


async def test_bots_transformer_json_to_edi_success() -> None:
    fake_adapter = FakeBotsEDIAdapter()
    adapter = BotsTransformerAdapter(adapter=fake_adapter)

    headers = EdiEnvelopeHeaders(
        standard="X12",
        version="005010",
        transaction_type="850",
        usage_indicator="T",
        interchange_sender_qualifier="ZZ",
        interchange_sender_id="SENDER",
        interchange_receiver_qualifier="ZZ",
        interchange_receiver_id="RECEIVER",
        gs_sender_id="GS_SENDER",
        gs_receiver_id="GS_RECEIVER",
    )
    result = await adapter.transform_json_to_edi({"foo": "bar"}, "X12", "850", headers)
    assert result == b"ISA*...~"


async def test_bots_transformer_edifact_json_to_edi_success() -> None:
    fake_adapter = FakeBotsEDIAdapter()
    adapter = BotsTransformerAdapter(adapter=fake_adapter)

    headers = EdiEnvelopeHeaders(
        standard="EDIFACT",
        version="D96A",
        transaction_type="ORDERS",
        usage_indicator="P",
        interchange_sender_qualifier="14",
        interchange_sender_id="5012345678900",
        interchange_receiver_qualifier="14",
        interchange_receiver_id="5098765432100",
        syntax_identifier="UNOC:3",
    )
    result = await adapter.transform_json_to_edi({"foo": "bar"}, "EDIFACT", "ORDERS", headers)
    assert result == b"ISA*...~"


async def test_bots_transformer_parses_real_x12_204_when_transaction_type_is_specified() -> None:
    adapter = BotsTransformerAdapter()
    raw_204 = (
        b"ISA*00*          *00*          *ZZ*OPENAS2EDI     *ZZ*GLTP           "
        b"*261129*1200*U*00401*000000101*0*P*>~\n"
        b"GS*SM*OPENAS2EDI*GLTP*20261129*1200*101*X*004010~\n"
        b"ST*204*0001~\n"
        b"B2**GLSC**LOAD-BB-1001**PP~\n"
        b"B2A*00~\n"
        b"L11*BLUEBUFFALO*CR~\n"
        b"S5*1*LD~\n"
        b"SE*6*0001~\n"
        b"GE*1*101~\n"
        b"IEA*1*000000101~"
    )

    result = await adapter.transform_edi_to_json(raw_204, "X12", "204")

    assert len(result) == 1
    assert result[0].transaction_type == "204"
    assert result[0].isa_sender_id == "OPENAS2EDI"
    assert result[0].isa_receiver_id == "GLTP"
    assert result[0].gs_sender_id == "OPENAS2EDI"
    assert result[0].gs_receiver_id == "GLTP"
    assert result[0].payload["L11"] == [{"L1101": "BLUEBUFFALO", "L1102": "CR"}]
