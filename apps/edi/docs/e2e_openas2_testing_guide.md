# End-to-End EDI & OpenAS2 Testing Guide

Step-by-step guide to configure a **Trading Partner**, **AS2 Connection**, **Accounts**, **Inbound Routes**, **Outbound Envelope**, and **Outbound Routes**, then test the complete bidirectional flow between **OpenAS2** and **Soopa EDI**.

---

## Flow Overview

```mermaid
flowchart LR
    subgraph OpenAS2["OpenAS2 Partner (:10080)"]
        Outbox["outbox/GREATLAKES_AS2/"]
        Inbox["GREATLAKES_AS2-OPEN_AS2/inbox/"]
    end

    subgraph Soopa["Soopa EDI"]
        AS2["edi-as2-server (:8001/inbox)"]
        API["unified-api (:3000)"]
        Workers["Compute · Orchestrator · Delivery"]
    end

    subgraph TMS["TMS Test Harness"]
        Webhook["Webhook Receiver (:9999/edi/inbound)"]
        Curl["Outbound curl (POST /api/v1/edi_json)"]
    end

    Outbox -->|"1. Signed + 3DES AS2 (X12 204)"| AS2
    AS2 -->|"Signed Sync MDN (200 OK)"| Outbox
    AS2 --> Workers
    Workers -->|"2. JSON + metadata.account_id"| Webhook
    Curl -->|"3. POST account_id + JSON 990"| API
    API --> Workers
    Workers -->|"4. Signed + 3DES AS2 (X12 990)"| Inbox
```

---

## Step 1 — Start Local Services & Webhook Receiver

Verify OpenAS2 is running:

```bash
docker ps --filter name=openas2_testing_partner
```

Open three terminals in the repository root:

### Terminal 1 — EDI Backend Services
```bash
pnpm dev:edi
```

### Terminal 2 — Dashboard UI (`http://localhost:5173`)
```bash
pnpm ui
```

### Terminal 3 — Local Webhook Receiver (`http://localhost:9999/edi/inbound`)
```bash
python3 -c '
from http.server import HTTPServer, BaseHTTPRequestHandler
import json

class WebhookHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length).decode("utf-8")
        print(f"\n=== WEBHOOK RECEIVED: {self.path} ===")
        try:
            print(json.dumps(json.loads(body), indent=2))
        except Exception:
            print(body)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b"{\"status\":\"ok\"}")

print("Listening on http://0.0.0.0:9999 ...")
HTTPServer(("0.0.0.0", 9999), WebhookHandler).serve_forever()
'
```

---

## Step 2 — Create Webhook & API Key (`http://localhost:5173`)

Log in to the Dashboard as **Greatlakes**:

1. Go to **Webhooks** → **Create Webhook**:
   - **Name**: `Greatlakes TMS Webhook`
   - **URL**: `http://localhost:9999/edi/inbound`
   - **Active**: `ON`
2. Go to **Settings → API Keys** → **Create API Key** and export the Bearer token (`<client_id>_<client_secret>`):
   ```bash
   export SOOPA_API_TOKEN="<paste-your-client_id_client_secret-here>"
   ```

---

## Step 3 — Configure Trading Partner & AS2 Connection

Open **EDI → Trading Partners** and either open your existing **`Open AS2`** partner or click **+ Add Trading Partner**:

1. **Trading Partner**:
   - **Name**: `Open AS2`
   - **Status**: `Active`
2. **Connections tab** → verify (or add) the **AS2 Connection**:
   - **Name**: `OpenAS2`
   - **Local AS2 Profile**: `GREATLAKES_AS2` (`PROD`)
   - **Remote AS2 ID**: `OPEN_AS2`
   - **Remote URL**: `http://localhost:10080/`
   - **Encryption Algorithm**: `3DES`
   - **Signature Algorithm**: `SHA-256`
   - **MDN Mode**: `SYNC` (Signed `SHA-256`)
   - **Partner Certificate**: `openas2b_public.pem` (already configured on your `Open AS2` partner)
   - **Active**: `ON`

---

## Step 4 — Create Accounts

Under **`Open AS2` → Accounts tab** → **+ Add Account**:

| # | Account Name | Account ID | Status |
| --- | --- | --- | --- |
| 1 | `Blue Buffalo` | `bluebuffalo` | `Active` |
| 2 | `Morgan Foods` | `morganfoods` | `Active` |

---

## Step 5 — Configure Inbound Routes

Under **`Open AS2` → Inbound tab** → **+ Add Inbound Route**:

### Route 1 — Blue Buffalo Inbound 204
- **Route Name**: `OpenAS2 - Blue Buffalo 204`
- **Account**: `Blue Buffalo (bluebuffalo)`
- **Document Type**: `204`
- **Inbound EDI Headers**:
  - `ISA Sender ID`: `OPENAS2EDI` | `ISA Receiver ID`: `GLTP`
  - `GS Sender ID`: `OPENAS2EDI` | `GS Receiver ID`: `GLTP`
- **Content Match Rule** *(expand optional section)*:
  - Type: `Segment / Qualifier` → **`L11` Reference** preset
  - Segment: `L11` | Qualifier Element: `L1102` | Qualifier Value: `CR`
  - Value Element: `L1101` | Equals: `BLUEBUFFALO`
- **Processing Mode**: `TRANSFORM`
- **Destination**: `Greatlakes TMS Webhook`
- **Active**: `ON`

### Route 2 — Morgan Foods Inbound 204
- **Route Name**: `OpenAS2 - Morgan Foods 204`
- **Account**: `Morgan Foods (morganfoods)`
- **Document Type**: `204`
- **Inbound EDI Headers**:
  - `ISA Sender ID`: `OPENAS2EDI` | `ISA Receiver ID`: `GLTP`
  - `GS Sender ID`: `OPENAS2EDI` | `GS Receiver ID`: `GLTP`
- **Content Match Rule**:
  - Segment: `L11` | Qualifier Element: `L1102` | Qualifier Value: `CR`
  - Value Element: `L1101` | Equals: `MORGANFOODS`
- **Processing Mode**: `TRANSFORM`
- **Destination**: `Greatlakes TMS Webhook`
- **Active**: `ON`

---

## Step 6 — Create Outbound Envelope & Outbound Route

Under **`Open AS2` → Outbound tab**:

1. **Outbound EDI Envelopes** → **+ Add Outbound Envelope**:
   - **Name**: `OpenAS2 Outbound X12`
   - **Standard**: `X12` | **Version**: `004010` | **Usage**: `P` (Production)
   - **ISA Sender Qualifier / ID**: `ZZ` / `GLTP`
   - **ISA Receiver Qualifier / ID**: `ZZ` / `OPENAS2EDI`
   - **GS Sender ID**: `GLTP` | **GS Receiver ID**: `OPENAS2EDI`
2. **Outbound Routes** → **+ Add Outbound Route**:
   - **Route Name**: `OpenAS2 - Outbound Default`
   - **Account**: `All accounts (shared)` *(or create per-account routes reusing the same `OpenAS2 Outbound X12` envelope)*
   - **Document Type**: `All (*)` *(or `990`)*
   - **Connection**: `AS2 · OpenAS2 (PROD · OPEN_AS2)`
   - **Outbound Envelope**: `OpenAS2 Outbound X12`
   - **Active**: `ON`

*(Wait ~2 seconds for `config-sync-worker` to replicate the configuration to the Data Plane.)*

---

## Step 7 — Test Inbound Flow (OpenAS2 → Soopa → Webhook)

### 7.1 Blue Buffalo X12 `204`
```bash
cat <<'EOF' > tools/openas2/data/outbox/GREATLAKES_AS2/test_204_bluebuffalo.edi
ISA*00*          *00*          *ZZ*OPENAS2EDI     *ZZ*GLTP           *261129*1200*U*00401*000000101*0*P*>~
GS*SM*OPENAS2EDI*GLTP*20261129*1200*101*X*004010~
ST*204*0001~
B2**GLSC**LOAD-BB-1001**PP~
B2A*00~
L11*BLUEBUFFALO*CR~
S5*1*LD~
SE*6*0001~
GE*1*101~
IEA*1*000000101~
EOF
```

**Verify**:
- `docker logs --tail 40 openas2_testing_partner` → HTTP `200` and signed Sync MDN `processed` from `http://greatlakes.as2.localhost:8001/inbox`.
- **Terminal 3 (Webhook Receiver)** → JSON includes `metadata.account_id: "bluebuffalo"`, `metadata.account_name: "Blue Buffalo"`, `metadata.envelope.isa_sender_id: "OPENAS2EDI"`, and pure `transactions[0]` (`LOAD-BB-1001`) with no synthetic `account_id` inside `transactions[]`.
- **Dashboard → EDI Explorer** → `204` trace marked `COMPLETED` with **Blue Buffalo (`bluebuffalo`)** badge.

### 7.2 Morgan Foods X12 `204`
```bash
cat <<'EOF' > tools/openas2/data/outbox/GREATLAKES_AS2/test_204_morganfoods.edi
ISA*00*          *00*          *ZZ*OPENAS2EDI     *ZZ*GLTP           *261129*1205*U*00401*000000102*0*P*>~
GS*SM*OPENAS2EDI*GLTP*20261129*1205*102*X*004010~
ST*204*0001~
B2**GLSC**LOAD-MF-2002**PP~
B2A*00~
L11*MORGANFOODS*CR~
S5*1*LD~
SE*6*0001~
GE*1*102~
IEA*1*000000102~
EOF
```

**Verify**:
- Webhook receives `metadata.account_id: "morganfoods"` and `metadata.account_name: "Morgan Foods"` for `LOAD-MF-2002`.

### 7.3 Negative Test — Unmatched `L11` Fails Closed
```bash
cat <<'EOF' > tools/openas2/data/outbox/GREATLAKES_AS2/test_204_unknown.edi
ISA*00*          *00*          *ZZ*OPENAS2EDI     *ZZ*GLTP           *261129*1210*U*00401*000000103*0*P*>~
GS*SM*OPENAS2EDI*GLTP*20261129*1210*103*X*004010~
ST*204*0001~
B2**GLSC**LOAD-UNK-9999**PP~
B2A*00~
L11*UNKNOWNSHIPPER*CR~
S5*1*LD~
SE*6*0001~
GE*1*103~
IEA*1*000000103~
EOF
```

**Verify**:
- No webhook is delivered; EDI Explorer shows the trace failed cleanly with `RouteNotFoundError`.

---

## Step 8 — Test Outbound Flow (TMS JSON → Soopa → OpenAS2)

### 8.1 Blue Buffalo Outbound X12 `990`
```bash
curl -i -X POST http://localhost:3000/api/v1/edi_json \
  -H "Authorization: Bearer ${SOOPA_API_TOKEN}" \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: e2e-990-bluebuffalo-001" \
  -d '{
    "account_id": "bluebuffalo",
    "transaction_type": "990",
    "payload": {
      "B1": {
        "B101": "GLSC",
        "B102": "LOAD-BB-1001",
        "B103": "20261129",
        "B104": "A"
      }
    }
  }'
```

**Verify**:
- Response is `202 Accepted` with `trace_id`.
- Inspect OpenAS2's inbox:
  ```bash
  ls -lt tools/openas2/data/GREATLAKES_AS2-OPEN_AS2/inbox/
  cat "$(ls -t tools/openas2/data/GREATLAKES_AS2-OPEN_AS2/inbox/* | head -n 1)"
  ```
  File contains the decrypted X12 `990` with `ISA` (`GLTP` → `OPENAS2EDI`), `GS*GF*GLTP*OPENAS2EDI*...*004010~`, and `B1*GLSC*LOAD-BB-1001*20261129*A~`.
- **Dashboard → EDI Explorer** → Outbound `990` trace tagged with **Blue Buffalo (`bluebuffalo`)** and status `COMPLETED`.

### 8.2 Morgan Foods Outbound X12 `990` (Reusing the Same Envelope)
```bash
curl -i -X POST http://localhost:3000/api/v1/edi_json \
  -H "Authorization: Bearer ${SOOPA_API_TOKEN}" \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: e2e-990-morganfoods-001" \
  -d '{
    "account_id": "morganfoods",
    "transaction_type": "990",
    "payload": {
      "B1": {
        "B101": "GLSC",
        "B102": "LOAD-MF-2002",
        "B103": "20261129",
        "B104": "A"
      }
    }
  }'
```

**Verify**:
- `202 Accepted` and a second decrypted X12 `990` (`LOAD-MF-2002`) lands in `tools/openas2/data/GREATLAKES_AS2-OPEN_AS2/inbox/`.

### 8.3 Negative Tests — Unknown or Missing `account_id`
```bash
# Unknown account_id -> 404 ACCOUNT_NOT_FOUND
curl -i -X POST http://localhost:3000/api/v1/edi_json \
  -H "Authorization: Bearer ${SOOPA_API_TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{"account_id": "unknown_shipper", "transaction_type": "990", "payload": {"B1": {"B102": "X"}}}'

# Missing account_id -> 422 Unprocessable Entity
curl -i -X POST http://localhost:3000/api/v1/edi_json \
  -H "Authorization: Bearer ${SOOPA_API_TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{"trading_partner_id": "tp_123", "transaction_type": "990", "payload": {"B1": {"B102": "X"}}}'
```

---

## Quick Troubleshooting

| Symptom | Likely Cause | Fix |
| --- | --- | --- |
| OpenAS2 logs `Connection refused` to `greatlakes.as2.localhost:8001` | `edi-as2-server` is not running | Start `pnpm dev:edi` and confirm port `8001` is listening |
| OpenAS2 moves file to `outbox/error/GREATLAKES_AS2/` | AS2 cert mismatch or partner connection paused | Verify `OpenAS2` connection is **Active** and cert matches `openas2b_public.pem` |
| Inbound `204` fails with `RouteNotFoundError` | Route is paused, headers/L11 value differ, or config sync hasn't settled | Confirm Inbound Route is **Active** and check `config-sync-worker` logs |
| Outbound returns `404 ACCOUNT_NOT_FOUND` | Account not yet synced or `account_id` mismatch | Confirm Account is **Active** with exact lowercase `account_id` (`bluebuffalo` / `morganfoods`) |
| Webhook receiver shows no POST | Listener stopped or Inbound Route destination misconfigured | Confirm Terminal 3 is listening on `:9999` and route points to `Greatlakes TMS Webhook` |
