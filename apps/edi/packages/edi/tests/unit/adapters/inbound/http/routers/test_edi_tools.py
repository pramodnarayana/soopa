import json
from collections.abc import Awaitable, Callable

import pytest
from fastapi import FastAPI, Request, Response
from fastapi.testclient import TestClient
from identity.domain.authorization import Capability
from identity.domain.identity_context import IdentityContext
from identity.testing.authz_fakes import StandaloneIdentityAuthzFallback

from edi.adapters.inbound.http.dependencies.services import get_edi_ast_codec
from edi.adapters.outbound.transformer.infrastructure.adapters.bots_adapter import BotsEDIAdapter
from edi.module import EdiApiModule


def _build_edi_tools_app() -> FastAPI:
    app = FastAPI()
    EdiApiModule().register_routes(app)
    app.state.authz_fallback_strategy = StandaloneIdentityAuthzFallback()
    app.dependency_overrides[get_edi_ast_codec] = lambda: BotsEDIAdapter()
    return app


@pytest.fixture
def client() -> TestClient:
    app = _build_edi_tools_app()
    identity = IdentityContext(
        subject="usr_edi_tools",
        tenant_id="ten_tools",
        organization_id=None,
        authorized_tenants={"ten_tools"},
        roles=("Viewer",),
        permissions=(),
        claims={},
        capabilities={Capability.EDI_TRANSACTIONS_READ.value},
    )

    @app.middleware("http")
    async def _attach_identity(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request.state.identity = identity
        return await call_next(request)

    return TestClient(app)


def test_transform_rejects_unauthenticated_request() -> None:
    app = _build_edi_tools_app()
    unauth_client = TestClient(app)
    response = unauth_client.post(
        "/api/v1/edi-tools/transform",
        json={"action": "EDI_TO_JSON", "payload": SAMPLE_X12.decode("utf-8")},
    )
    assert response.status_code == 401


SAMPLE_X12 = b"""ISA*00*          *00*          *ZZ*SENDER         *ZZ*RECEIVER       *210101*1200*U*00401*000000001*0*P*>~
GS*FA*SENDER*RECEIVER*20210101*1200*1*X*004010~
ST*997*0001~
AK1*PO*1~
AK9*A*1*1*1~
SE*4*0001~
GE*1*1~
IEA*1*000000001~"""


def test_transform_edi_to_json_valid(client: TestClient):
    response = client.post(
        "/api/v1/edi-tools/transform",
        json={"action": "EDI_TO_JSON", "payload": SAMPLE_X12.decode("utf-8")},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["valid"] is True
    assert "interchange_ISA" in data["result"]
    assert data["detected_standard"] == "X12"
    assert data["detected_version"] == "004010"
    assert data["detected_transaction_type"] == "997"
    api_payload = json.loads(data["api_payload"])
    assert api_payload["transaction_type"] == "997"
    assert "ST" not in api_payload["payload"][0]
    assert "SE" not in api_payload["payload"][0]
    assert "AK1" in api_payload["payload"][0]


def test_transform_edi_to_json_invalid_edi(client: TestClient):
    response = client.post(
        "/api/v1/edi-tools/transform", json={"action": "EDI_TO_JSON", "payload": "GARBAGE_PAYLOAD"}
    )
    assert response.status_code == 200
    data = response.json()
    assert data["valid"] is False
    assert "GARBAGE" in data["error"]


def test_transform_json_to_edi_valid(client: TestClient):
    # First get valid JSON
    res = client.post(
        "/api/v1/edi-tools/transform",
        json={"action": "EDI_TO_JSON", "payload": SAMPLE_X12.decode("utf-8")},
    )

    ast_envelope = json.loads(res.json()["result"])
    ast_json = json.dumps(ast_envelope["data"])

    # Then transform back
    response = client.post(
        "/api/v1/edi-tools/transform", json={"action": "JSON_TO_EDI", "payload": ast_json}
    )
    assert response.status_code == 200
    data = response.json()

    assert data["valid"] is True
    assert "ISA*00*" in data["result"]


def test_transform_json_to_edi_invalid_json_format(client: TestClient):
    response = client.post(
        "/api/v1/edi-tools/transform", json={"action": "JSON_TO_EDI", "payload": "{invalid json}"}
    )
    assert response.status_code == 200
    data = response.json()
    assert data["valid"] is False
    assert data["error"] is not None


def test_transform_invalid_action(client: TestClient):
    response = client.post(
        "/api/v1/edi-tools/transform", json={"action": "INVALID_ACTION", "payload": "data"}
    )
    assert response.status_code in (422, 400)


LEGACY_204_API_PAYLOAD = json.dumps(
    {
        "account_id": "LOGIFLOW",
        "transaction_type": "204",
        "payload": [
            {
                "B2": {"B202": "TOHL", "B206": "30773883", "B208": "DF"},
                "B2A": {"B2A01": "00", "B2A02": "LT"},
                "N9": [{"N901": "F9", "N902": "030773883"}],
                "R3": [{"R301": "TOHL", "R302": "B", "R304": "J"}],
                "H3": [{"H301": "MR"}],
                "H6": [{"H601": "H1"}],
                "K1": [{"K101": "Load has draught"}],
                "loop_S5": [{"S5": {"S501": "1", "S502": "CL"}}],
                "loop_LX": [{"LX": {"LX01": "1"}, "N9": [{"N901": "QN", "N902": "02"}]}],
                "L3": {"L301": "41524", "L302": "E"},
            }
        ],
    }
)


def test_transform_json_to_edi_rejects_legacy_204_under_004010(client: TestClient) -> None:
    response = client.post(
        "/api/v1/edi-tools/transform",
        json={"action": "JSON_TO_EDI", "payload": LEGACY_204_API_PAYLOAD, "version": "004010"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["valid"] is False
    assert data["detected_version"] == "004010"
    assert "Unknown record" in data["error"]


def test_transform_json_to_edi_succeeds_legacy_204_under_003040(client: TestClient) -> None:
    response = client.post(
        "/api/v1/edi-tools/transform",
        json={"action": "JSON_TO_EDI", "payload": LEGACY_204_API_PAYLOAD, "version": "003040"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["valid"] is True
    assert data["detected_standard"] == "X12"
    assert data["detected_version"] == "003040"
    assert data["detected_transaction_type"] == "204"
    assert "003040~" in data["result"]
    assert "H3*MR~" in data["result"]
    assert "LX*1~" in data["result"]


def test_transform_json_to_edi_requires_transaction_type_for_bare_payload(
    client: TestClient,
) -> None:
    bare_payload = json.dumps([{"B2": {"B202": "TOHL"}}])
    response = client.post(
        "/api/v1/edi-tools/transform",
        json={"action": "JSON_TO_EDI", "payload": bare_payload, "version": "005010"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["valid"] is False
    assert "Missing transaction_type" in data["error"]


SAMPLE_EDIFACT_APERAK = (
    "UNA:+.? '"
    "UNB+UNOC:3+SENDER:14+RECEIVER:14+260101:1200+1'"
    "UNH+1+APERAK:D:96A:UN'"
    "BGM+23+ACK001+9'"
    "DTM+137:20260101:102'"
    "UNT+4+1'"
    "UNZ+1+1'"
)


def test_transform_edifact_round_trip_produces_valid_interchange(client: TestClient) -> None:
    to_json = client.post(
        "/api/v1/edi-tools/transform",
        json={"action": "EDI_TO_JSON", "payload": SAMPLE_EDIFACT_APERAK},
    )
    assert to_json.status_code == 200
    json_data = to_json.json()
    assert json_data["valid"] is True, json_data["error"]
    assert json_data["detected_standard"] == "EDIFACT"
    assert json_data["detected_version"] == "D96A"
    assert json_data["detected_transaction_type"] == "APERAK"
    api_payload = json.loads(json_data["api_payload"])
    assert api_payload["transaction_type"] == "APERAK"
    assert "UNH" not in api_payload["payload"][0]
    assert "UNT" not in api_payload["payload"][0]
    assert "BGM" in api_payload["payload"][0]

    to_edi = client.post(
        "/api/v1/edi-tools/transform",
        json={
            "action": "JSON_TO_EDI",
            "standard": "edifact",
            "version": "D96A",
            "payload": json_data["api_payload"],
        },
    )
    assert to_edi.status_code == 200
    edi_data = to_edi.json()
    assert edi_data["valid"] is True, edi_data["error"]
    assert edi_data["detected_standard"] == "EDIFACT"
    assert edi_data["detected_version"] == "D96A"
    assert edi_data["detected_transaction_type"] == "APERAK"
    assert "UNB+UNOA:3+" in edi_data["result"]
    assert "UNH+0001+APERAK:D:96A:UN'" in edi_data["result"]
    assert "UNT+" in edi_data["result"]
    assert "UNZ+1+" in edi_data["result"]


def test_transform_json_to_edi_unwraps_meta_data_envelope(client: TestClient) -> None:
    res = client.post(
        "/api/v1/edi-tools/transform",
        json={"action": "EDI_TO_JSON", "payload": SAMPLE_X12.decode("utf-8")},
    )
    wrapped_ast_json = res.json()["result"]

    response = client.post(
        "/api/v1/edi-tools/transform",
        json={"action": "JSON_TO_EDI", "payload": wrapped_ast_json},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["valid"] is True
    assert "ISA*00*" in data["result"]


def test_transform_json_to_edi_resolves_transaction_type_from_st_segment(
    client: TestClient,
) -> None:
    payload_with_st = json.dumps(
        {
            "account_id": "PARTNER_A",
            "payload": [
                {
                    "ST": {"ST01": "997", "ST02": "0001"},
                    "AK1": {"AK101": "PO", "AK102": "1"},
                    "AK9": {"AK901": "A", "AK902": "1", "AK903": "1", "AK904": "1"},
                }
            ],
        }
    )
    response = client.post(
        "/api/v1/edi-tools/transform",
        json={"action": "JSON_TO_EDI", "payload": payload_with_st, "version": "004010"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["valid"] is True, data["error"]
    assert data["detected_transaction_type"] == "997"


def test_transform_rejects_whitespace_payload(client: TestClient) -> None:
    response = client.post(
        "/api/v1/edi-tools/transform",
        json={"action": "EDI_TO_JSON", "payload": "   \n\t  "},
    )
    assert response.status_code == 422


def test_transform_json_to_edi_returns_structured_invalid_json_error(
    client: TestClient,
) -> None:
    response = client.post(
        "/api/v1/edi-tools/transform",
        json={"action": "JSON_TO_EDI", "payload": "{invalid"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["valid"] is False
    parsed_error = json.loads(data["error"])
    assert parsed_error["status"] == "invalid_json"
    assert "Expecting property name" in parsed_error["message"]


def test_transform_json_to_edi_rejects_non_object_structure_with_400(
    client: TestClient,
) -> None:
    primitive_res = client.post(
        "/api/v1/edi-tools/transform",
        json={"action": "JSON_TO_EDI", "payload": json.dumps("plain-string")},
    )
    assert primitive_res.status_code == 400

    bad_list_res = client.post(
        "/api/v1/edi-tools/transform",
        json={"action": "JSON_TO_EDI", "payload": json.dumps([123])},
    )
    assert bad_list_res.status_code == 400


_SAMPLE_CANONICAL_204 = {
    "schema_version": "1.0",
    "document_type": "load_tender",
    "transaction_type": "204",
    "standard": "x12",
    "shipment_id": "20415391",
    "carrier_scac": "TYLV",
    "purpose": "Original",
    "application_type": "Load Tender",
    "payment_method": "Prepaid (by Seller)",
    "references": [{"type": "Customer Number", "value": "MORG01"}],
    "parties": [
        {
            "role": "Bill-To Party",
            "name": "MORGAN FOODS",
            "address": {
                "lines": ["PO BOX 23000"],
                "city": "HICKORY",
                "state": "NC",
                "postal_code": "28603",
            },
        }
    ],
    "stops": [
        {
            "sequence": 1,
            "stop_type": "Load",
            "location": {
                "role": "Ship From",
                "name": "BUSKE WAREHOUSE",
                "address": {
                    "lines": ["300 HILTON DRIVE"],
                    "city": "JEFFERSONVILLE",
                    "state": "IN",
                    "postal_code": "47130",
                },
            },
            "commodities": [
                {
                    "line_number": "1",
                    "description": "CASE ITEM",
                    "packaging": "Cases",
                    "weight": {"value": 19801.6, "unit": "Pounds", "type": "Gross Weight"},
                }
            ],
        }
    ],
    "totals": {
        "weight": {"value": 41405.0, "unit": "Pounds", "type": "Gross Weight"},
        "lading_quantity": 2221,
    },
}


def test_transform_business_json_204_round_trips_via_edi(client: TestClient) -> None:
    to_edi = client.post(
        "/api/v1/edi-tools/transform",
        json={
            "action": "JSON_TO_EDI",
            "payload": json.dumps(_SAMPLE_CANONICAL_204),
            "version": "004010",
        },
    )
    assert to_edi.status_code == 200
    edi_data = to_edi.json()
    assert edi_data["valid"] is True, edi_data["error"]
    assert edi_data["detected_standard"] == "X12"
    assert edi_data["detected_transaction_type"] == "204"
    assert "ST*204*" in edi_data["result"]
    assert edi_data["normalized_edi_json"] is not None
    norm_ast = json.loads(edi_data["normalized_edi_json"])
    assert "interchange_ISA" in norm_ast["data"]

    to_json = client.post(
        "/api/v1/edi-tools/transform",
        json={"action": "EDI_TO_JSON", "payload": edi_data["result"]},
    )
    assert to_json.status_code == 200
    json_data = to_json.json()
    assert json_data["valid"] is True, json_data["error"]
    assert json_data["business_json"] is not None
    biz_out = json.loads(json_data["business_json"])
    assert biz_out["document_type"] == "load_tender"
    assert biz_out["shipment_id"] == "20415391"
    biz_api = json.loads(json_data["business_api_payload"])
    assert biz_api["transaction_type"] == "204"
    assert biz_api["payload"]["document_type"] == "load_tender"


def test_transform_invalid_business_json_returns_structured_validation_error(
    client: TestClient,
) -> None:
    invalid_biz = {
        "schema_version": "1.0",
        "document_type": "load_tender",
        "standard": "x12",
    }
    response = client.post(
        "/api/v1/edi-tools/transform",
        json={"action": "JSON_TO_EDI", "payload": json.dumps(invalid_biz)},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["valid"] is False
    parsed_err = json.loads(data["error"])
    assert parsed_err["status"] == "fatal_validation_failed"
    assert parsed_err["errors"]
