# Landis+Gyr → SAP IS-U Meter Reading Sync — E2E Manual Test Guide

This guide walks through testing a complete **Hub-and-Spoke** integration in the **Soopa Integration Platform (IP)** strictly through the **Dashboard UI**, aligned with the **GOLD-Standard Data Plane Storage & Sync Architecture** (`apps/ip/docs/gold_standard_data_plane_storage_and_sync_architecture.md`):

1. **Sync Entity 1 (Source → Hub Typed L3 Table `public.mdm_meter_readings`)**
2. **Sync Entity 2 (Target → Hub Typed L3 Table + Target Webhook)**
3. **Reconcile Existing Data in GEM (`Identity Crosswalk`)**
4. **Create Mapping (`Stitch & Field Mapper` + `Test Preview`)**
5. **Enable Stitch & Verify Live End-to-End Flow (`L1 → L2 → L3 → L4 → L5`)**

> **Storage & Plane Model Recap:**
> - **Control Plane (`global_db`, schema `ip`)** stores configuration only (`connections`, `connection_entities`, `stitches`, `mapping_specs`).
> - **Tenant Data Plane (`ip_shard`, schema `public`)** stores 100% of tenant runtime and business data: `sync_runs`, `stream_sync_state`, `inbound_records` (L1), `replica_records` (L2), typed entity-specific canonical tables like `mdm_meter_readings` / `mdm_billing_readings` (L3 — there is **no** generic `public.normalized_records` table), `global_entity_map` (GEM), `outbound_records` (L5), and `ip_trace_events`.

---

## Prerequisites

1. Bootstrap / start the local IP infrastructure and database migrations:
   - Fresh database: `pnpm bootstrap:ip`
   - Existing database after schema updates: `pnpm db:migrate:ip`
2. Start the IP API, workers (`ip-dp-jobs-worker`, `ip-delivery-worker`, `ip-orchestrator-worker`, `ip-cp-jobs-worker`), and Dashboard UI:
   - `pnpm up:ip` (or `pnpm dev:ip`)
   - `pnpm ui`
3. Sign in to the Dashboard as a **Tenant Admin** (or Platform Admin) for a tenant subscribed to **Integration Platform**.

> **How both systems are simulated locally:** We use **Universal Schema Simulator** (`universal_simulator`) for **both** `Landis+Gyr Gridstream HES` (Entity 1) and `SAP IS-U Billing ERP` (Entity 2). The simulator supports both **Source Mode** (pull sync + scheduled sync + simulated push into our Hub) and **Destination Mode** (schema-validated L5 delivery returning a destination ID) — zero external accounts required.

---

## Step 1: Connect & Sync Entity 1 (Source → `public.mdm_meter_readings`)

1. Open **Integration Platform → Connections → Catalog**.
2. Click **Connect** on **Universal Schema Simulator** (`universal_simulator`).
3. Set **Connection Name** to `Landis+Gyr Gridstream HES` and click **Create Connection**.
4. Inside **Landis+Gyr Gridstream HES** (on the **Connection** tab), scroll to **Simulator Entities** and click **Create Entity**.
5. Use the searchable **Target Normalized Entity** dropdown at the top of the form:
   - Search for `meter` and select **`MDM Meter Readings (Landis+Gyr / AMI)`**.
   - Verify the form automatically populates:
     - Target table badge: **`Writes to: public.mdm_meter_readings`**
     - **Entity / Stream Name:** `meter_readings`
     - **Primary Key Field:** `reading_id`
     - **Sample JSON Blueprint:** pre-filled with a valid `MDM_METER_READING` payload (`reading_id`, `meter_serial_number`, `service_point_id`, `reading_timestamp`, `interval_minutes`, `kwh_delivered`, `kwh_received`, `voltage_avg`, `quality_flag`).
   - *(Optional)* To test deterministic GEM matching in Step 3 with 3 known meters, set `meter_serial_number` to `"LG-MTR-1001"` (or keep the preset blueprint as-is and click **Save Entity**).
   - Click **Save Entity**.
6. Switch to the **Entities** tab and configure Pull Sync:
   - Click **Discover Entities** to open the centered multi-select modal, check `meter_readings`, and click **Add Selected (1)**.
   - Verify the entity row displays the Tier A canonical badge **`Canonical: MDM_METER_READING`**.
   - Set **Sync From** = `All`.
   - Set **Schedule** = **`Every 30 seconds`** (fast cadence for local testing; `Every 1 minute` is also available).
   - Click **Sync** on `meter_readings`.
7. Verify live **Entity Detail Page (Data, Schema, Sync Runs, Settings)** & **Zero-404 Trace**:
   - Click **Refresh** on the **Entities** tab at any time to check latest sync status and record counts, or use the row **Pause** / **Resume** and **Stop** buttons directly.
   - Click **`meter_readings`** (or the **Records** count) to open the dedicated **Entity Detail Page** (`/tenant/ip/connections/<id>/entities/meter_readings`, with `← Back to Landis+Gyr Gridstream HES` and 4 full-width tabs: **Data**, **Schema**, **Sync Runs**, **Settings & Watermark**).
   - Open the **Sync Runs** tab inside the Entity Detail Page to watch the live execution log (polls automatically every 2 seconds while `PENDING` or `RUNNING`) and click a sync run row (even while `PENDING`) to verify zero-404 traceability (`SYNC_RUN_REQUESTED` → `SYNC_RUN_STARTED` → `SYNC_RUN_COMPLETED`).
   - Switch to the **Data** tab to verify the normalized `MDM_METER_READING` rows read directly from **`public.mdm_meter_readings`**.
   - Wait **30 seconds** to verify `ip-dp-jobs-worker` automatically schedules and completes the next `INCREMENTAL` sync run.
8. *(Optional — Push Mode)* Return to the **Connection** tab and click **Simulate Push** on `meter_readings` to generate additional real-time records (e.g., for `LG-MTR-1001`, `LG-MTR-1002`, `LG-MTR-1003`).

---

## Step 2: Connect & Sync Entity 2 (Target → Hub Normalized + Target Webhook)

1. Return to **Connections → Catalog**, click **Connect** on **Universal Schema Simulator**, and create a second connection named `SAP IS-U Billing ERP`.
2. Inside **SAP IS-U Billing ERP**, scroll to **Simulator Entities** and click **Create Entity**:
   - Open **Target Normalized Entity** and select **`MDM Meter Readings (Landis+Gyr / AMI)`** (`meter_readings` → `public.mdm_meter_readings`).
   - Update the blueprint's `reading_id` prefix (e.g., `"SAP-DOC-1001"`) and keep `meter_serial_number` matching your Landis+Gyr source meter(s) (e.g., `"MTR-LG-9001"` or `"LG-MTR-1001"` / `"LG-MTR-1002"`, intentionally omitting `"LG-MTR-1003"` so you can test both **Auto-Match** and manual **Confirm** in GEM).
   - Click **Save Entity**.

   > **Note on `MDM Billing Readings (SAP IS-U Target)` preset:** Selecting `MDM Billing Readings` (`billing_readings`) normalizes into the separate typed table **`public.mdm_billing_readings`** (`MDM_BILLING_READING`). Use that preset when testing standalone SAP billing determinant ingestion; use **`MDM Meter Readings`** on both connections here so Step 3's **GEM Crosswalk** reconciles both connections within the same Hub canonical entity (`MDM_METER_READING`, partitioned by `source_connection_id`).

3. Switch to the **Entities** tab, click **Discover Entities**, check `meter_readings` in the modal and click **Add Selected (1)**, set **Schedule** = **`Manual`** (one-time initial sync), and click **Sync**.
4. Confirm the run reaches **`SUCCEEDED`** in the **Sync Runs** tab and click **`meter_readings`** (or its **Records** count) to open the Entity Detail Page and verify SAP IS-U's normalized records in `public.mdm_meter_readings`.
5. **Target Webhook (Real-Time Return Sync):** On **Connections → Active Connections**, click **Copy Webhook** on `SAP IS-U Billing ERP` to see its ingress webhook URL (`/api/v1/webhooks/<tenant>/universal_simulator/<connection_id>`). In production, SAP calls this URL whenever a record changes so IP keeps the Hub current (`causation_depth` echo-loop protection prevents infinite loops).

---

## Step 3: Reconcile Existing Data in GEM (`Identity Crosswalk`)

1. Open **Integration Platform → Data Explorer → Identity Crosswalk (GEM)** tab.
2. Click **Reconcile Crosswalk** and fill in:
   - **Entity Domain:** `MDM_METER_READING`
   - **Source Connection:** `Landis+Gyr Gridstream HES`
   - **Target Connection:** `SAP IS-U Billing ERP`
   - **Natural Key Field:** `meter_serial_number`
3. Click **Run Reconciliation**.
4. Inspect the crosswalk table:
   - Records sharing the same `meter_serial_number` appear as **`AUTO_MATCHED`** with `source_entity_id ↔ canonical_id ↔ dest_entity_id` bound.
   - Any Landis+Gyr-only meter (e.g., `LG-MTR-1003`) appears as **`UNMATCHED`**. Click **Confirm**, enter a destination ID (e.g., `SAP-DOC-1003`), and click **Save** to bind it as **`CONFIRMED`**.

---

## Step 4: Create Mapping (`Stitch & Field Mapper`)

1. Open **Integration Platform → Stitches → Stitch & Field Mapper**.
2. Configure the pipeline header:
   - **Stitch Pipeline Name:** `Landis+Gyr to SAP IS-U Meter Reading Sync`
   - **Source Connection:** `Landis+Gyr Gridstream HES` → **Entity:** `meter_readings`
   - **Destination Connection:** `SAP IS-U Billing ERP` → **Destination Entity:** `meter_readings`
3. Configure the field mapping rules (click **Auto-Map** first, then refine):
   - `reading_id` ← **`GEM_LOOKUP`** from source field `meter_serial_number`, GEM Entity Domain `MDM_METER_READING`
   - `meter_serial_number` ← **`DIRECT`** from `meter_serial_number`
   - `service_point_id` ← **`DIRECT`** from `service_point_id`
   - `reading_timestamp` ← **`DIRECT`** from `reading_timestamp`
   - `kwh_delivered` ← **`DIRECT`** from `kwh_delivered`
   - `kwh_received` ← **`DIRECT`** from `kwh_received`
   - `quality_flag` ← **`CONSTANT`** value `VALIDATED` (or **`DIRECT`** from `quality_flag`)
4. Click **Test Preview** and verify:
   - The **Live Wire Output** panel displays the projected SAP IS-U JSON payload with `reading_id` resolved from GEM.
   - Zero unresolved required fields remain.

---

## Step 5: Enable Stitch & Verify Live End-to-End Flow

1. In **Stitch & Field Mapper**, click **Deploy & Activate Stitch**.
2. *(Optional routing filter)* Open **Stitches**, click **Edit Pipeline** on your new stitch, add a Routing Condition Rule (`kwh_delivered` `>` `0`), and click **Save Changes**.
3. Trigger live Source data from `Landis+Gyr Gridstream HES`:
   - Either wait for the **30-second** scheduled sync on `Entities`, click **Sync**, or click **Simulate Push** on `meter_readings`.
4. Wait 2–3 seconds and verify the full end-to-end flow:
   - **Data Explorer:** Expand a new Landis+Gyr record and step through all 5 stages:
     - **Inbound (L1):** Raw Landis+Gyr wire payload (`public.inbound_records`)
     - **Replica (L2):** Deduplicated source mirror (`public.replica_records`)
     - **Entity (L3):** Normalized `MDM_METER_READING` from `public.mdm_meter_readings`
     - **Routing (L4):** Stitch status **`MATCHED`** with **Open Run** link
     - **Outbound (L5):** Status **`200`** delivered to `SAP IS-U Billing ERP` with the mapped payload and returned destination ID (`public.outbound_records`)
   - **Stitches → Execution Runs:** Confirm the run shows status **`SUCCEEDED`**.
   - **Data Explorer → Identity Crosswalk (GEM):** Verify newly synced records reflect their bound destination IDs.

---

## Optional Verification Checks & Troubleshooting

- **Stop Stuck Sync Run:** If workers are stopped while a run is `PENDING`, click **Stop** directly on the entity row (or inside the Entity Detail Page header / **Sync Runs** tab) to cancel the active run, stop scheduled polling, record `SYNC_RUN_CANCELLED` in Data Plane traces, and immediately unlock the stream for a fresh sync.
- **Tier B (Replica-Only) Entity Test:** Create a Simulator Entity leaving **Target Normalized Entity** on **`Custom / Replica-Only Entity (Tier B)`** (e.g., `custom_notes`). On **Entities**, verify it displays **`Replica Only (1-to-1)`**, sync it, and click **`custom_notes`** (or its **Records** count) to confirm the Entity Detail Page **Data** tab serves records cleanly from `public.replica_records` without creating a generic normalized table.
- **Filtered Record:** Open **Stitches → Test Event Dispatch**, send an `MDM_METER_READING` with `"kwh_delivered": 0`, and confirm Routing records **`FILTERED`** with zero outbound delivery.
- **Schema Validation & Replay:** Edit a required field mapping to produce an invalid payload (or dispatch an event missing `kwh_delivered`), confirm the failure appears in **Data Explorer → Failed or rejected events**, and use **Inspect & Replay** to recover.
- **Data Plane SQL Verification (`ip_shard`):**
  ```sql
  -- Confirm sync runs & watermarks live exclusively in Tenant Data Plane (ip_shard)
  SELECT id, stream, kind, status, records_synced, trace_id, created_at
  FROM public.sync_runs ORDER BY created_at DESC LIMIT 10;

  SELECT stream_name, cursor_value, records_synced_count, last_synced_at
  FROM public.stream_sync_state;

  -- Confirm L3 normalized data lives in typed domain table (no public.normalized_records table)
  SELECT id, source_connection_id, meter_serial_number, reading_timestamp, kwh_delivered, quality_flag
  FROM public.mdm_meter_readings ORDER BY reading_timestamp DESC LIMIT 10;
  ```
- **External HTTP Inspector (Optional):** To watch raw outbound HTTP requests in an external browser tab, create a `Generic HTTP` (`http`) connection pointing to `https://webhook.site/<id>` instead of the target simulator in Step 2 (note: `webhook.site` only receives outbound writes and does not serve an initial pull sync).

---

## Sign-Off Checklist

- [ ] **Step 1:** `Landis+Gyr Gridstream HES` created via **`MDM Meter Readings`** preset, synced on **`Every 30 seconds`** schedule, live Execution Log transitioned `PENDING → SUCCEEDED`, zero-404 **Trace** opened, and the **Entity Detail Page → Data** tab showed `public.mdm_meter_readings` rows
- [ ] **Step 2:** `SAP IS-U Billing ERP` (`meter_readings`) one-time synced (`Manual`) into `public.mdm_meter_readings` (+ target webhook URL verified)
- [ ] **Step 3:** **GEM Crosswalk** reconciled (`AUTO_MATCHED` verified + `UNMATCHED` row manually `CONFIRMED`)
- [ ] **Step 4:** **Stitch & Field Mapper** configured with `DIRECT`, `CONSTANT`, and `GEM_LOOKUP` rules + **Test Preview** verified
- [ ] **Step 5:** Stitch activated; new Landis+Gyr data flowed end-to-end (`L1 → L2 → L3 mdm_meter_readings → L4 MATCHED → L5 200`)
- [ ] **Optional:** **Stop** on a `PENDING` run unlocks stream; **Tier B** custom entity shows `Replica Only (1-to-1)` & previews from `public.replica_records`
