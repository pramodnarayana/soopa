import pytest

from edi.adapters.outbound.transformer.bots_transformer_adapter import BotsTransformerAdapter
from edi.adapters.outbound.transformer.domain.parsed_payload import ParsedEdiPayload, TransactionSet
from edi.adapters.outbound.transformer.infrastructure.adapters.bots_adapter import BotsEDIAdapter
from edi.domain.routing.edi_envelope import EdiEnvelopeHeaders
from edi.domain.transaction.enums import EdiStandard, EdiTransactionType
from edi.domain.types import AstNode, JsonDict, JsonValue

pytestmark = pytest.mark.asyncio


class FakeBotsEDIAdapter(BotsEDIAdapter):
    async def transform(
        self,
        raw_edi: bytes,
        editype: str = EdiStandard.X12,
        messagetype: str = EdiTransactionType.ENVELOPE,
    ) -> ParsedEdiPayload:
        _ = (raw_edi, editype, messagetype)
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
        ast_dict: JsonDict | list[JsonDict],
        standard: str = EdiStandard.X12,
        *,
        segment_terminator: str | None = None,
        element_separator: str | None = None,
        subelement_separator: str | None = None,
    ) -> tuple[str, list[str]]:
        _ = (ast_dict, standard, segment_terminator, element_separator, subelement_separator)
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


def _sort_jsonb_value(value: JsonValue) -> JsonValue:
    """Reorders all dict keys by (len(key), key) to match PostgreSQL JSONB storage semantics."""
    if isinstance(value, list):
        return [_sort_jsonb_value(item) for item in value]
    if isinstance(value, dict):
        return {
            key: _sort_jsonb_value(value[key])
            for key in sorted(value.keys(), key=lambda name: (len(name), name))
        }
    return value


def _simulate_postgres_jsonb_key_order(transactions: list[AstNode]) -> list[AstNode]:
    return [
        {
            key: _sort_jsonb_value(txn[key])
            for key in sorted(txn.keys(), key=lambda name: (len(name), name))
        }
        for txn in transactions
    ]


async def test_bots_transformer_canonicalizes_x12_204_after_jsonb_key_reordering() -> None:
    adapter = BotsTransformerAdapter()
    payload = _simulate_postgres_jsonb_key_order(
        [
            {
                "B2": {"B202": "TYLV", "B204": "20415391", "B206": "PP"},
                "B2A": {"B2A01": "00", "B2A02": "LT"},
                "L11": [{"L1101": "MORG01", "L1102": "CUS"}],
                "G62": {"G6201": "37", "G6202": "20251021", "G6203": "EP", "G6204": "080000"},
                "NTE": [{"NTE02": "STOP SHIPMENT"}],
                "loop_N1": [
                    {
                        "N1": {"N101": "BT", "N102": "MORGAN FOODS"},
                        "N3": [{"N301": "PO BOX 23000"}],
                        "N4": {"N401": "HICKORY", "N402": "NC", "N403": "28603"},
                    }
                ],
                "loop_S5": [
                    {
                        "S5": {"S501": "1", "S502": "LD"},
                        "L11": [{"L1101": "0000442275", "L1102": "CO"}],
                        "G62": [{"G6201": "37", "G6202": "20251021"}],
                        "PLD": {"PLD01": "6"},
                        "loop_N1": {
                            "N1": {"N101": "SF", "N102": "BUSKE WAREHOUSE"},
                            "N3": [{"N301": "300 HILTON DRIVE"}],
                            "N4": {"N401": "JEFFERSONVILLE", "N402": "IN", "N403": "47130"},
                            "G61": [{"G6101": "IC", "G6102": "NONE"}],
                        },
                        "loop_L5": [
                            {
                                "L5": {"L501": "1", "L502": "CASE ITEM", "L505": "CAS"},
                                "AT8": {"AT801": "G", "AT802": "L", "AT803": "19801.6"},
                            }
                        ],
                    }
                ],
                "L3": {"L301": "41405", "L302": "G", "L311": "2221"},
            }
        ]
    )
    headers = EdiEnvelopeHeaders(
        standard="X12",
        version="004010",
        transaction_type="204",
        interchange_sender_id="MORG01",
        interchange_receiver_id="TYLV",
    )

    raw_edi = await adapter.transform_json_to_edi(payload, "X12", "204", headers)
    segments = [line.strip() for line in raw_edi.decode("utf-8").splitlines() if line.strip()]
    tags = [seg.split("*")[0] for seg in segments]

    assert tags == [
        "ISA",
        "GS",
        "ST",
        "B2",
        "B2A",
        "L11",
        "G62",
        "NTE",
        "N1",
        "N3",
        "N4",
        "S5",
        "L11",
        "G62",
        "PLD",
        "N1",
        "N3",
        "N4",
        "G61",
        "L5",
        "AT8",
        "L3",
        "SE",
        "GE",
        "IEA",
    ]


async def test_bots_transformer_canonicalizes_edifact_after_jsonb_key_reordering() -> None:
    adapter = BotsTransformerAdapter()
    payload = _simulate_postgres_jsonb_key_order(
        [
            {
                "DTM": [{"C507.2005": "137", "C507.2380": "20260101", "C507.2379": "102"}],
                "BGM": {"C002.1001": "23", "1004": "ACK001"},
            }
        ]
    )
    headers = EdiEnvelopeHeaders(
        standard="EDIFACT",
        version="D96A",
        transaction_type="APERAK",
        interchange_sender_id="SENDER",
        interchange_receiver_id="RECEIVER",
        syntax_identifier="UNOC:3",
    )

    raw_edi = await adapter.transform_json_to_edi(payload, "EDIFACT", "APERAK", headers)
    text = raw_edi.decode("utf-8")

    assert "UNH+" in text
    assert text.index("BGM+") < text.index("DTM+") < text.index("UNT+")
