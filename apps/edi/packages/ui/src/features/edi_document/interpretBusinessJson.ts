import { EDI_DOC_TYPE_LABELS } from './constants';
import { groupValidationErrors } from './ediErrors';
import { asTrimmed, isRecord, type JsonRecord } from './jsonHelpers';
import { makeInfoField } from './partyExtractor';
import type {
  DocumentGroupNode,
  DocumentNode,
  DocumentSegmentNode,
  DocumentSummaryHighlight,
  EdiDocumentMetadataHint,
  EdiDocumentStandard,
  InterpretedDocumentModel,
  InterpretedField,
  PartyContactInfo,
  PartySummary,
  TransactionDocumentSummary,
  TransactionOverview,
} from './types';

function asRecordArray(value: unknown): JsonRecord[] {
  if (!Array.isArray(value)) return [];
  return value.filter(isRecord);
}

function asStringArray(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value.map((item) => asTrimmed(item)).filter((item): item is string => item !== null);
}

function isSingleBusinessJson(value: unknown): value is JsonRecord {
  if (!isRecord(value)) return false;
  if (typeof value.document_type !== 'string' || !value.document_type.trim()) {
    return false;
  }
  return (
    typeof value.schema_version === 'string' ||
    typeof value.shipment_id === 'string' ||
    Array.isArray(value.stops)
  );
}

/** Detects whether parsed JSON is a Canonical Business JSON object or batch. */
export function isBusinessJsonDocument(data: unknown): boolean {
  if (isSingleBusinessJson(data)) return true;
  if (Array.isArray(data) && data.length > 0 && data.every(isSingleBusinessJson)) {
    return true;
  }
  return false;
}

function makeBizSegment(
  id: string,
  title: string,
  fields: readonly InterpretedField[],
): DocumentSegmentNode {
  return {
    kind: 'segment',
    id,
    tag: '',
    title,
    rawPreview: '',
    isEnvelope: false,
    fields,
    pairedFields: fields,
    segmentErrors: [],
    totalErrorCount: 0,
  };
}

function fieldEntry(key: string, label: string, value: unknown): InterpretedField | null {
  if (value === null || value === undefined) return null;
  if (typeof value === 'number') {
    return makeInfoField(key, label, String(value));
  }
  const str = asTrimmed(value);
  return str ? makeInfoField(key, label, str) : null;
}

function compactFields(entries: readonly (InterpretedField | null)[]): InterpretedField[] {
  return entries.filter((item): item is InterpretedField => item !== null);
}

function formatWeight(weight: unknown): string | null {
  if (!isRecord(weight)) return null;
  const val = weight.value;
  if (typeof val !== 'number' && typeof val !== 'string') return null;
  const unit = asTrimmed(weight.unit) ?? 'Pounds';
  const kind = asTrimmed(weight.type);
  return kind ? `${val} ${unit} (${kind})` : `${val} ${unit}`;
}

function formatVolume(volume: unknown): string | null {
  if (!isRecord(volume)) return null;
  const val = volume.value;
  if (typeof val !== 'number' && typeof val !== 'string') return null;
  const unit = asTrimmed(volume.unit);
  return unit ? `${val} ${unit}` : String(val);
}

function formatDateEventValue(item: JsonRecord): string {
  const parts = [
    asTrimmed(item.date),
    asTrimmed(item.time),
    asTrimmed(item.timezone),
    asTrimmed(item.time_type),
  ].filter((part): part is string => Boolean(part));
  return parts.join(' ') || '—';
}

function formatPartySummary(id: string, party: JsonRecord): PartySummary {
  const roleLabel = asTrimmed(party.role) ?? 'Party';
  const name = asTrimmed(party.name);
  let identification: string | null = null;
  if (isRecord(party.identification)) {
    const idType = asTrimmed(party.identification.type);
    const idVal = asTrimmed(party.identification.value);
    if (idVal) identification = idType ? `${idType}: ${idVal}` : idVal;
  }

  const addr = isRecord(party.address) ? party.address : null;
  const addressLines = addr ? asStringArray(addr.lines) : [];
  const city = addr ? asTrimmed(addr.city) : null;
  const state = addr ? asTrimmed(addr.state) : null;
  const zip = addr ? asTrimmed(addr.postal_code) : null;
  const stateZip = [state, zip].filter(Boolean).join(' ');
  const cityStateZip = [city, stateZip].filter(Boolean).join(', ') || null;
  const country = addr ? asTrimmed(addr.country) : null;

  const contacts: PartyContactInfo[] = [];
  for (const contact of asRecordArray(party.contacts)) {
    const cName = asTrimmed(contact.name);
    const cRole = asTrimmed(contact.role) ?? 'Contact';
    const cChan = asTrimmed(contact.channel);
    const cVal = asTrimmed(contact.value);
    if (cName && cName.toUpperCase() !== 'NONE') {
      contacts.push({ label: cRole, value: cName });
    }
    if (cVal) {
      contacts.push({ label: cChan ?? cRole, value: cVal });
    }
  }

  return {
    id,
    roleCode: '',
    roleLabel,
    name,
    identification,
    addressLines,
    cityStateZip,
    country,
    contacts,
    extraSegments: [],
  };
}

function buildDatesSegment(
  id: string,
  title: string,
  datesRaw: unknown,
  fallbackLabel: string,
): DocumentSegmentNode | null {
  const dates = asRecordArray(datesRaw);
  if (dates.length === 0) return null;
  return makeBizSegment(
    id,
    title,
    dates.map((d, idx) =>
      makeInfoField(`date_${idx}`, asTrimmed(d.event) ?? fallbackLabel, formatDateEventValue(d)),
    ),
  );
}

function buildReferencesSegment(id: string, refsRaw: unknown): DocumentSegmentNode | null {
  const refs = asRecordArray(refsRaw);
  if (refs.length === 0) return null;
  return makeBizSegment(
    id,
    'References',
    refs.map((r, idx) =>
      makeInfoField(
        `ref_${idx}`,
        asTrimmed(r.type) ?? 'Reference',
        [asTrimmed(r.value), asTrimmed(r.description)].filter(Boolean).join(' · '),
      ),
    ),
  );
}

function buildNotesSegment(id: string, notesRaw: unknown): DocumentSegmentNode | null {
  const notes = asRecordArray(notesRaw);
  if (notes.length === 0) return null;
  return makeBizSegment(
    id,
    'Notes',
    notes.map((n, idx) =>
      makeInfoField(`note_${idx}`, asTrimmed(n.type) ?? 'Note', asTrimmed(n.text) ?? ''),
    ),
  );
}

function buildHandlingUnitsSegment(
  id: string,
  units: readonly JsonRecord[],
): DocumentSegmentNode | null {
  if (units.length === 0) return null;
  const fields: InterpretedField[] = [];
  units.forEach((hu, idx) => {
    const descParts = [
      asTrimmed(hu.quantity) ?? (typeof hu.quantity === 'number' ? String(hu.quantity) : null),
      asTrimmed(hu.packaging),
      asTrimmed(hu.description),
      formatWeight(hu.weight),
    ].filter(Boolean);
    const pids = asRecordArray(hu.product_ids)
      .map((pid) => {
        const t = asTrimmed(pid.type);
        const v = asTrimmed(pid.value);
        return t && v ? `${t}: ${v}` : v;
      })
      .filter(Boolean);
    const value = [descParts.join(' · '), pids.length > 0 ? `(${pids.join(', ')})` : null]
      .filter(Boolean)
      .join(' ');
    if (value) {
      fields.push(makeInfoField(`hu_${idx}`, `Unit #${idx + 1}`, value));
    }
  });
  return fields.length > 0 ? makeBizSegment(id, 'Handling Units', fields) : null;
}

function buildCommoditiesGroup(
  id: string,
  commodities: readonly JsonRecord[],
): DocumentGroupNode | null {
  if (commodities.length === 0) return null;
  const children: DocumentNode[] = commodities.map((comm, idx) => {
    const lineNum = asTrimmed(comm.line_number) ?? String(idx + 1);
    const desc = asTrimmed(comm.description);
    const fields = compactFields([
      fieldEntry('line_number', 'Line #', lineNum),
      fieldEntry('description', 'Description', desc),
      fieldEntry('packaging', 'Packaging', comm.packaging),
      fieldEntry('quantity', 'Quantity', comm.quantity),
      fieldEntry('weight', 'Weight', formatWeight(comm.weight)),
      fieldEntry('volume', 'Volume', formatVolume(comm.volume)),
      fieldEntry('commodity_code', 'Commodity Code', comm.commodity_code),
      fieldEntry('marks_and_numbers', 'Marks & Numbers', comm.marks_and_numbers),
    ]);
    return makeBizSegment(
      `${id}.${idx}`,
      desc ? `Item #${lineNum} — ${desc}` : `Item #${lineNum}`,
      fields,
    );
  });
  return {
    kind: 'group',
    id,
    rawKey: '',
    groupType: 'loop',
    title: `Commodities (${commodities.length})`,
    subtitle: null,
    badge: null,
    isEnvelope: false,
    summary: null,
    nestedParties: [],
    children,
    totalErrorCount: 0,
  };
}

function buildOrderGroup(id: string, order: JsonRecord, index: number): DocumentGroupNode {
  const po = asTrimmed(order.purchase_order_number);
  const oid = asTrimmed(order.order_id);
  const label = po
    ? `Order #${index + 1} — PO ${po}`
    : oid
      ? `Order #${index + 1} — ${oid}`
      : `Order #${index + 1}`;
  const children: DocumentNode[] = [];

  const summaryFields = compactFields([
    fieldEntry('order_id', 'Order ID', order.order_id),
    fieldEntry('purchase_order_number', 'Purchase Order', order.purchase_order_number),
    fieldEntry('reference_id', 'Reference', order.reference_id),
    fieldEntry('packaging', 'Packaging', order.packaging),
    fieldEntry('quantity', 'Quantity', order.quantity),
    fieldEntry('weight', 'Weight', formatWeight(order.weight)),
    fieldEntry('volume', 'Volume', formatVolume(order.volume)),
  ]);
  if (summaryFields.length > 0) {
    children.push(makeBizSegment(`${id}.info`, 'Order Details', summaryFields));
  }

  const datesSeg = buildDatesSegment(`${id}.dates`, 'Order Dates', order.dates, 'Date');
  if (datesSeg) children.push(datesSeg);

  const huSeg = buildHandlingUnitsSegment(`${id}.hu`, asRecordArray(order.handling_units));
  if (huSeg) children.push(huSeg);

  const commGroup = buildCommoditiesGroup(`${id}.comms`, asRecordArray(order.commodities));
  if (commGroup) children.push(commGroup);

  return {
    kind: 'group',
    id,
    rawKey: '',
    groupType: 'loop',
    title: label,
    subtitle: null,
    badge: null,
    isEnvelope: false,
    summary: null,
    nestedParties: [],
    children,
    totalErrorCount: 0,
  };
}

function buildStopGroup(id: string, stop: JsonRecord, idx: number): DocumentGroupNode {
  const seq =
    asTrimmed(stop.sequence) ??
    (typeof stop.sequence === 'number' ? String(stop.sequence) : String(idx + 1));
  const stopType = asTrimmed(stop.stop_type);
  const title = stopType ? `Stop #${seq} — ${stopType}` : `Stop #${seq}`;
  const children: DocumentNode[] = [];

  const nestedParties: PartySummary[] = [];
  if (isRecord(stop.location)) {
    nestedParties.push(formatPartySummary(`${id}.location`, stop.location));
  }

  const stopDetails = compactFields([
    fieldEntry('description', 'Description', stop.description),
    fieldEntry('weight', 'Weight', formatWeight(stop.weight)),
    fieldEntry('quantity', 'Quantity', stop.quantity),
    fieldEntry('quantity_unit', 'Quantity Unit', stop.quantity_unit),
    fieldEntry('volume', 'Volume', formatVolume(stop.volume)),
    isRecord(stop.pallets)
      ? fieldEntry(
          'pallets',
          'Pallets',
          [
            typeof stop.pallets.quantity === 'number' ? `${stop.pallets.quantity} pallets` : null,
            asTrimmed(stop.pallets.exchange),
            formatWeight(stop.pallets.weight),
          ]
            .filter(Boolean)
            .join(' · '),
        )
      : null,
  ]);
  if (stopDetails.length > 0) {
    children.push(makeBizSegment(`${id}.details`, 'Stop Details', stopDetails));
  }

  const apptsSeg = buildDatesSegment(
    `${id}.appointments`,
    'Appointments',
    stop.appointments,
    'Appointment',
  );
  if (apptsSeg) children.push(apptsSeg);

  const refsSeg = buildReferencesSegment(`${id}.references`, stop.references);
  if (refsSeg) children.push(refsSeg);

  const notesSeg = buildNotesSegment(`${id}.notes`, stop.notes);
  if (notesSeg) children.push(notesSeg);

  const huSeg = buildHandlingUnitsSegment(`${id}.hu`, asRecordArray(stop.handling_units));
  if (huSeg) children.push(huSeg);

  const commGroup = buildCommoditiesGroup(`${id}.comms`, asRecordArray(stop.commodities));
  if (commGroup) children.push(commGroup);

  asRecordArray(stop.orders).forEach((ord, oIdx) => {
    children.push(buildOrderGroup(`${id}.orders[${oIdx}]`, ord, oIdx));
  });

  return {
    kind: 'group',
    id,
    rawKey: '',
    groupType: 'loop',
    title,
    subtitle: null,
    badge: null,
    isEnvelope: false,
    summary: null,
    nestedParties,
    children,
    totalErrorCount: 0,
  };
}

function interpretSingleBusinessJson(
  doc: JsonRecord,
  docIndex: number,
  hint?: EdiDocumentMetadataHint,
): TransactionOverview {
  const pathPrefix = `biz[${docIndex}]`;
  const rawStandard = asTrimmed(doc.standard) ?? hint?.standard ?? 'X12';
  const standard: EdiDocumentStandard = rawStandard.toUpperCase() === 'EDIFACT' ? 'EDIFACT' : 'X12';
  const version = asTrimmed(doc.standard_version) ?? hint?.version ?? null;
  const transactionType = asTrimmed(doc.transaction_type) ?? hint?.transactionType ?? '204';
  const docTitle =
    EDI_DOC_TYPE_LABELS[transactionType.toUpperCase()] ??
    (transactionType ? `${standard} ${transactionType}` : 'Business Document');

  const stops = asRecordArray(doc.stops);
  const totals = isRecord(doc.totals) ? doc.totals : null;
  const highlights: DocumentSummaryHighlight[] = [];
  const shipmentId = asTrimmed(doc.shipment_id);
  if (shipmentId) highlights.push({ label: 'Shipment ID', value: shipmentId });
  const purpose = asTrimmed(doc.purpose);
  if (purpose) highlights.push({ label: 'Purpose', value: purpose });
  const carrier = asTrimmed(doc.carrier_scac);
  if (carrier) highlights.push({ label: 'Carrier', value: carrier });
  if (stops.length > 0) highlights.push({ label: 'Stops', value: String(stops.length) });
  const totalWeight = totals ? formatWeight(totals.weight) : null;
  if (totalWeight) highlights.push({ label: 'Weight', value: totalWeight });

  const summary: TransactionDocumentSummary = {
    id: `${pathPrefix}`,
    standard,
    version,
    transactionType,
    controlNumber: shipmentId,
    documentTitle: docTitle,
    highlights,
  };

  const children: DocumentNode[] = [];
  const loadFields = compactFields([
    fieldEntry('shipment_id', 'Shipment ID', doc.shipment_id),
    fieldEntry('carrier_scac', 'Carrier SCAC', doc.carrier_scac),
    fieldEntry('purpose', 'Purpose', doc.purpose),
    fieldEntry('application_type', 'Application Type', doc.application_type),
    fieldEntry('payment_method', 'Payment Method', doc.payment_method),
  ]);
  if (loadFields.length > 0) {
    children.push(makeBizSegment(`${pathPrefix}.load`, 'Load Details', loadFields));
  }

  const refsSeg = buildReferencesSegment(`${pathPrefix}.references`, doc.references);
  if (refsSeg) children.push(refsSeg);

  const datesSeg = buildDatesSegment(`${pathPrefix}.dates`, 'Dates', doc.dates, 'Date');
  if (datesSeg) children.push(datesSeg);

  const notesSeg = buildNotesSegment(`${pathPrefix}.notes`, doc.notes);
  if (notesSeg) children.push(notesSeg);

  const instructions = asStringArray(doc.handling_instructions);
  if (instructions.length > 0) {
    children.push(
      makeBizSegment(
        `${pathPrefix}.handling`,
        'Handling Instructions',
        instructions.map((text, idx) =>
          makeInfoField(`instr_${idx}`, `Instruction ${idx + 1}`, text),
        ),
      ),
    );
  }

  const equipment = asRecordArray(doc.equipment);
  if (equipment.length > 0) {
    children.push(
      makeBizSegment(
        `${pathPrefix}.equipment`,
        'Equipment',
        equipment.map((eq, idx) =>
          makeInfoField(
            `eq_${idx}`,
            asTrimmed(eq.equipment_type) ?? 'Equipment',
            [
              [asTrimmed(eq.initial), asTrimmed(eq.number)].filter(Boolean).join(' '),
              typeof eq.length === 'number' ? `${eq.length} ft` : null,
              asStringArray(eq.seal_numbers).length > 0
                ? `Seals: ${asStringArray(eq.seal_numbers).join(', ')}`
                : null,
            ]
              .filter(Boolean)
              .join(' · '),
          ),
        ),
      ),
    );
  }

  if (totals) {
    const totalFields = compactFields([
      fieldEntry('weight', 'Total Weight', formatWeight(totals.weight)),
      fieldEntry('lading_quantity', 'Lading Quantity', totals.lading_quantity),
      fieldEntry('charge', 'Charge', totals.charge),
      fieldEntry('freight_rate', 'Freight Rate', totals.freight_rate),
      fieldEntry('volume', 'Total Volume', formatVolume(totals.volume)),
    ]);
    if (totalFields.length > 0) {
      children.push(makeBizSegment(`${pathPrefix}.totals`, 'Totals', totalFields));
    }
  }

  const huSeg = buildHandlingUnitsSegment(`${pathPrefix}.hu`, asRecordArray(doc.handling_units));
  if (huSeg) children.push(huSeg);

  const rootComms = buildCommoditiesGroup(`${pathPrefix}.comms`, asRecordArray(doc.commodities));
  if (rootComms) children.push(rootComms);

  const partySummaries = asRecordArray(doc.parties).map((p, pIdx) =>
    formatPartySummary(`${pathPrefix}.parties[${pIdx}]`, p),
  );
  const stopLoops = stops.map((stop, sIdx) =>
    buildStopGroup(`${pathPrefix}.stops[${sIdx}]`, stop, sIdx),
  );

  return {
    id: summary.id,
    controlNumber: summary.controlNumber ?? '',
    transactionType: summary.transactionType ?? '',
    documentTitle: summary.documentTitle,
    summary,
    groupNode: null,
    headerSegments: children.filter((c): c is DocumentSegmentNode => c.kind === 'segment'),
    parties: partySummaries,
    loops: [...children.filter((c): c is DocumentGroupNode => c.kind === 'group'), ...stopLoops],
    totalErrorCount: 0,
  };
}

/** Converts Canonical Business JSON (single doc or array) into InterpretedDocumentModel. */
export function interpretBusinessJsonToModel(
  data: unknown,
  validationErrors: readonly string[],
  hint?: EdiDocumentMetadataHint,
): InterpretedDocumentModel {
  const docs = Array.isArray(data) ? data.filter(isRecord) : isRecord(data) ? [data] : [];
  const { parsedErrors } = groupValidationErrors(validationErrors);
  const transactions = docs.map((doc, idx) => interpretSingleBusinessJson(doc, idx, hint));
  const summaries = transactions.map((tx) => tx.summary);
  const first = summaries[0];
  const nodes: DocumentNode[] = transactions.flatMap((tx) => [...tx.headerSegments, ...tx.loops]);

  return {
    standard: first?.standard ?? (hint?.standard?.toUpperCase() === 'EDIFACT' ? 'EDIFACT' : 'X12'),
    version: first?.version ?? hint?.version ?? null,
    hasEdiCodes: false,
    parsedErrors,
    summaries,
    interchanges: [],
    transactions,
    nodes,
    totalErrorCount: parsedErrors.length,
  };
}
