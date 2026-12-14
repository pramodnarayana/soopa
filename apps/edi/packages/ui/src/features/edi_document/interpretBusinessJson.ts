import { EDI_DOC_TYPE_LABELS } from './constants';
import { groupValidationErrors, type ParsedEdiError } from './ediErrors';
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
  segmentErrors: readonly ParsedEdiError[] = [],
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
    segmentErrors,
    totalErrorCount: segmentErrors.length,
  };
}

function fieldEntry(key: string, label: string, value: unknown): InterpretedField | null {
  if (typeof value === 'number') {
    return makeInfoField(key, label, String(value));
  }
  if (typeof value === 'boolean') {
    return makeInfoField(key, label, value ? 'Yes' : 'No');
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
  const unit = asTrimmed(weight.unit);
  const kind = asTrimmed(weight.type);
  const base = unit ? `${val} ${unit}` : String(val);
  return kind ? `${base} (${kind})` : base;
}

function formatVolume(volume: unknown): string | null {
  if (!isRecord(volume)) return null;
  const val = volume.value;
  if (typeof val !== 'number' && typeof val !== 'string') return null;
  const unit = asTrimmed(volume.unit);
  return unit ? `${val} ${unit}` : String(val);
}

function formatMoneyAmount(money: unknown): string | null {
  if (!isRecord(money)) return null;
  const amount =
    asTrimmed(money.amount) ?? (typeof money.amount === 'number' ? String(money.amount) : null);
  if (!amount) return null;
  const currency = asTrimmed(money.currency);
  return currency ? `${amount} ${currency}` : amount;
}

function formatEquipmentSummary(eq: JsonRecord): string {
  const seals = asStringArray(eq.seal_numbers);
  return [
    [asTrimmed(eq.initial), asTrimmed(eq.number)].filter(Boolean).join(' '),
    asTrimmed(eq.equipment_type),
    typeof eq.length === 'number' ? `${eq.length} ft` : null,
    formatWeight(eq.weight),
    formatVolume(eq.volume),
    seals.length > 0 ? `Seals: ${seals.join(', ')}` : null,
  ]
    .filter(Boolean)
    .join(' · ');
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

interface ResolvedHeaderMeta {
  readonly standard: EdiDocumentStandard;
  readonly version: string | null;
  readonly transactionType: string;
  readonly documentTitle: string;
  readonly headerErrors: readonly ParsedEdiError[];
}

function makeBizValidationError(
  code: string,
  segment: string,
  element: string | null,
  message: string,
): ParsedEdiError {
  return {
    code,
    segment,
    element,
    globalMessage: message,
    localMessage: message,
    raw: `[${code}] ${message}`,
  };
}

function resolveDocumentHeader(
  doc: JsonRecord,
  defaultTransactionType: string,
  defaultTitle: string,
  hint?: EdiDocumentMetadataHint,
): ResolvedHeaderMeta {
  const headerErrors: ParsedEdiError[] = [];
  const rawStandard = asTrimmed(doc.standard) ?? asTrimmed(hint?.standard);
  const upperStd = rawStandard ? rawStandard.toUpperCase() : null;
  if (!rawStandard) {
    headerErrors.push(
      makeBizValidationError(
        'MISSING_REQUIRED_FIELD',
        'envelope',
        'standard',
        "Missing required 'standard' field ('x12' or 'edifact').",
      ),
    );
  } else if (upperStd !== 'X12' && upperStd !== 'EDIFACT') {
    headerErrors.push(
      makeBizValidationError(
        'UNSUPPORTED_STANDARD',
        'envelope',
        'standard',
        `Unsupported EDI standard '${rawStandard}'.`,
      ),
    );
  }
  const standard: EdiDocumentStandard = upperStd === 'EDIFACT' ? 'EDIFACT' : 'X12';
  const version = asTrimmed(doc.standard_version) ?? asTrimmed(hint?.version) ?? null;
  const transactionType =
    asTrimmed(doc.transaction_type) ?? asTrimmed(hint?.transactionType) ?? defaultTransactionType;
  const documentTitle =
    (transactionType ? EDI_DOC_TYPE_LABELS[transactionType.toUpperCase()] : undefined) ??
    defaultTitle;
  return { standard, version, transactionType, documentTitle, headerErrors };
}

interface BusinessJsonInterpretationResult {
  readonly overview: TransactionOverview;
  readonly errors: readonly ParsedEdiError[];
}

type BusinessJsonDocumentInterpreter = (
  doc: JsonRecord,
  docIndex: number,
  hint?: EdiDocumentMetadataHint,
) => BusinessJsonInterpretationResult;

function buildOverviewResult(
  pathPrefix: string,
  header: ResolvedHeaderMeta,
  controlNumber: string | null,
  highlights: readonly DocumentSummaryHighlight[],
  children: readonly DocumentNode[],
  parties: readonly PartySummary[],
  errors: readonly ParsedEdiError[],
): BusinessJsonInterpretationResult {
  const allErrors = [...header.headerErrors, ...errors];
  const summary: TransactionDocumentSummary = {
    id: pathPrefix,
    standard: header.standard,
    version: header.version,
    transactionType: header.transactionType,
    controlNumber,
    documentTitle: header.documentTitle,
    highlights,
  };
  return {
    overview: {
      id: summary.id,
      controlNumber: summary.controlNumber ?? '',
      transactionType: summary.transactionType ?? '',
      documentTitle: summary.documentTitle,
      summary,
      groupNode: null,
      headerSegments: children.filter((c): c is DocumentSegmentNode => c.kind === 'segment'),
      parties,
      loops: children.filter((c): c is DocumentGroupNode => c.kind === 'group'),
      totalErrorCount: allErrors.length,
    },
    errors: allErrors,
  };
}

function interpretLoadTender(
  doc: JsonRecord,
  docIndex: number,
  hint?: EdiDocumentMetadataHint,
): BusinessJsonInterpretationResult {
  const pathPrefix = `biz[${docIndex}]`;
  const header = resolveDocumentHeader(doc, '204', 'Load Tender', hint);
  const errors: ParsedEdiError[] = [];

  const shipmentId = asTrimmed(doc.shipment_id);
  if (!shipmentId) {
    errors.push(
      makeBizValidationError(
        'MISSING_REQUIRED_FIELD',
        'load_tender',
        'shipment_id',
        "Missing required field 'shipment_id'.",
      ),
    );
  }
  const stops = asRecordArray(doc.stops);
  if (stops.length === 0) {
    errors.push(
      makeBizValidationError(
        'MISSING_REQUIRED_FIELD',
        'load_tender',
        'stops',
        "Load tender must include at least one stop in 'stops'.",
      ),
    );
  }

  const totals = isRecord(doc.totals) ? doc.totals : null;
  const highlights: DocumentSummaryHighlight[] = [];
  if (shipmentId) highlights.push({ label: 'Shipment ID', value: shipmentId });
  const purpose = asTrimmed(doc.purpose);
  if (purpose) highlights.push({ label: 'Purpose', value: purpose });
  const carrier = asTrimmed(doc.carrier_scac);
  if (carrier) highlights.push({ label: 'Carrier', value: carrier });
  if (stops.length > 0) highlights.push({ label: 'Stops', value: String(stops.length) });
  const totalWeight = totals ? formatWeight(totals.weight) : null;
  if (totalWeight) highlights.push({ label: 'Weight', value: totalWeight });

  const children: DocumentNode[] = [];
  const loadFields = compactFields([
    fieldEntry('shipment_id', 'Shipment ID', doc.shipment_id),
    fieldEntry('carrier_scac', 'Carrier SCAC', doc.carrier_scac),
    fieldEntry('purpose', 'Purpose', doc.purpose),
    fieldEntry('application_type', 'Application Type', doc.application_type),
    fieldEntry('payment_method', 'Payment Method', doc.payment_method),
  ]);
  if (loadFields.length > 0 || errors.length > 0) {
    children.push(makeBizSegment(`${pathPrefix}.load`, 'Load Details', loadFields, errors));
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
            formatEquipmentSummary(eq),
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
  stops.forEach((stop, sIdx) => {
    children.push(buildStopGroup(`${pathPrefix}.stops[${sIdx}]`, stop, sIdx));
  });

  return buildOverviewResult(
    pathPrefix,
    header,
    shipmentId,
    highlights,
    children,
    partySummaries,
    errors,
  );
}

function interpretLoadTenderResponse(
  doc: JsonRecord,
  docIndex: number,
  hint?: EdiDocumentMetadataHint,
): BusinessJsonInterpretationResult {
  const pathPrefix = `biz[${docIndex}]`;
  const header = resolveDocumentHeader(doc, '990', 'Response to Load Tender', hint);
  const errors: ParsedEdiError[] = [];

  const shipmentId = asTrimmed(doc.shipment_id);
  const carrierScac = asTrimmed(doc.carrier_scac);
  const action = asTrimmed(doc.action);
  if (!shipmentId) {
    errors.push(
      makeBizValidationError(
        'MISSING_REQUIRED_FIELD',
        'load_tender_response',
        'shipment_id',
        "Missing required field 'shipment_id'.",
      ),
    );
  }
  if (!carrierScac) {
    errors.push(
      makeBizValidationError(
        'MISSING_REQUIRED_FIELD',
        'load_tender_response',
        'carrier_scac',
        "Missing required field 'carrier_scac'.",
      ),
    );
  }
  if (!action) {
    errors.push(
      makeBizValidationError(
        'MISSING_REQUIRED_FIELD',
        'load_tender_response',
        'action',
        "Missing required field 'action'.",
      ),
    );
  }

  const charges = asRecordArray(doc.charges);
  const highlights: DocumentSummaryHighlight[] = [];
  if (shipmentId) highlights.push({ label: 'Shipment ID', value: shipmentId });
  if (action) highlights.push({ label: 'Decision', value: action });
  if (carrierScac) highlights.push({ label: 'Carrier', value: carrierScac });
  const responseDate = asTrimmed(doc.response_date);
  if (responseDate) highlights.push({ label: 'Response Date', value: responseDate });
  if (charges.length > 0) highlights.push({ label: 'Charges', value: String(charges.length) });

  const children: DocumentNode[] = [];
  const headerFields = compactFields([
    fieldEntry('shipment_id', 'Shipment ID', doc.shipment_id),
    fieldEntry('carrier_scac', 'Carrier SCAC', doc.carrier_scac),
    fieldEntry('action', 'Decision', doc.action),
    fieldEntry('response_date', 'Response Date', doc.response_date),
  ]);
  if (headerFields.length > 0 || errors.length > 0) {
    children.push(
      makeBizSegment(`${pathPrefix}.response`, 'Tender Response Details', headerFields, errors),
    );
  }

  const refsSeg = buildReferencesSegment(`${pathPrefix}.references`, doc.references);
  if (refsSeg) children.push(refsSeg);

  const datesSeg = buildDatesSegment(`${pathPrefix}.dates`, 'Dates', doc.dates, 'Date');
  if (datesSeg) children.push(datesSeg);

  if (isRecord(doc.equipment)) {
    const summaryText = formatEquipmentSummary(doc.equipment);
    if (summaryText) {
      children.push(
        makeBizSegment(`${pathPrefix}.equipment`, 'Equipment', [
          makeInfoField(
            'equipment',
            asTrimmed(doc.equipment.equipment_type) ?? 'Equipment',
            summaryText,
          ),
        ]),
      );
    }
  }

  if (charges.length > 0) {
    children.push(
      makeBizSegment(
        `${pathPrefix}.charges`,
        'Accessorial & Special Charges',
        charges.map((ch, idx) =>
          makeInfoField(
            `charge_${idx}`,
            asTrimmed(ch.charge_type) ?? `Charge #${idx + 1}`,
            formatMoneyAmount(ch.amount) ?? '—',
          ),
        ),
      ),
    );
  }

  const events = asRecordArray(doc.events);
  if (events.length > 0) {
    children.push(
      makeBizSegment(
        `${pathPrefix}.events`,
        'Response Events & Reasons',
        events.map((ev, idx) =>
          makeInfoField(
            `event_${idx}`,
            asTrimmed(ev.reason) ?? `Event #${idx + 1}`,
            [
              asTrimmed(ev.description),
              asTrimmed(ev.date),
              asTrimmed(ev.time),
              [asTrimmed(ev.city), asTrimmed(ev.state)].filter(Boolean).join(', ') || null,
              asTrimmed(ev.scac),
            ]
              .filter(Boolean)
              .join(' · ') || '—',
          ),
        ),
      ),
    );
  }

  const notesSeg = buildNotesSegment(`${pathPrefix}.notes`, doc.notes);
  if (notesSeg) children.push(notesSeg);

  asRecordArray(doc.stop_responses).forEach((sr, sIdx) => {
    const seq =
      asTrimmed(sr.sequence) ??
      (typeof sr.sequence === 'number' ? String(sr.sequence) : String(sIdx + 1));
    const stopType = asTrimmed(sr.stop_type);
    const stopChildren: DocumentNode[] = [];
    const srRefs = buildReferencesSegment(
      `${pathPrefix}.stop_responses[${sIdx}].refs`,
      sr.references,
    );
    if (srRefs) stopChildren.push(srRefs);
    const srDates = buildDatesSegment(
      `${pathPrefix}.stop_responses[${sIdx}].dates`,
      'Dates',
      sr.dates,
      'Date',
    );
    if (srDates) stopChildren.push(srDates);
    const srNotes = buildNotesSegment(`${pathPrefix}.stop_responses[${sIdx}].notes`, sr.notes);
    if (srNotes) stopChildren.push(srNotes);

    children.push({
      kind: 'group',
      id: `${pathPrefix}.stop_responses[${sIdx}]`,
      rawKey: '',
      groupType: 'loop',
      title: stopType ? `Stop #${seq} — ${stopType}` : `Stop #${seq}`,
      subtitle: null,
      badge: null,
      isEnvelope: false,
      summary: null,
      nestedParties: [],
      children: stopChildren,
      totalErrorCount: 0,
    });
  });

  return buildOverviewResult(pathPrefix, header, shipmentId, highlights, children, [], errors);
}

function requireStringField(
  doc: JsonRecord,
  key: string,
  segment: string,
  errors: ParsedEdiError[],
  label = key,
): string | null {
  const val = asTrimmed(doc[key]);
  if (!val) {
    errors.push(
      makeBizValidationError(
        'MISSING_REQUIRED_FIELD',
        segment,
        key,
        `Missing required field '${label}' on '${segment}'.`,
      ),
    );
  }
  return val;
}

function buildPartiesList(prefix: string, rawParties: unknown): PartySummary[] {
  return asRecordArray(rawParties).map((party, idx) =>
    formatPartySummary(`${prefix}.parties[${idx}]`, party),
  );
}

function buildEquipmentSegment(id: string, rawEquipment: unknown): DocumentSegmentNode | null {
  const rows = asRecordArray(rawEquipment);
  if (rows.length === 0) return null;
  const fields = rows.map((eq, idx) =>
    makeInfoField(
      `eq_${idx}`,
      asTrimmed(eq.role) ?? `Equipment #${idx + 1}`,
      formatEquipmentSummary(eq) || 'Equipment',
    ),
  );
  return makeBizSegment(id, 'Equipment', fields);
}

function formatTransportLegSummary(leg: JsonRecord): string {
  return [
    asTrimmed(leg.carrier_scac),
    asTrimmed(leg.carrier_name),
    asTrimmed(leg.routing_method) ?? asTrimmed(leg.transport_mode),
    asTrimmed(leg.voyage_flight) ? `Voyage ${asTrimmed(leg.voyage_flight)}` : null,
    asTrimmed(leg.vessel_name),
    [asTrimmed(leg.city), asTrimmed(leg.state), asTrimmed(leg.country)]
      .filter(Boolean)
      .join(', ') || null,
    asTrimmed(leg.origin_location) && asTrimmed(leg.destination_location)
      ? `${asTrimmed(leg.origin_location)} -> ${asTrimmed(leg.destination_location)}`
      : (asTrimmed(leg.origin_location) ?? asTrimmed(leg.destination_location)),
  ]
    .filter(Boolean)
    .join(' · ');
}

function buildTransportLegsSegment(id: string, rawLegs: unknown): DocumentSegmentNode | null {
  const legs = asRecordArray(rawLegs);
  if (legs.length === 0) return null;
  return makeBizSegment(
    id,
    'Routing & Transport Legs',
    legs.map((leg, idx) =>
      makeInfoField(
        `leg_${idx}`,
        asTrimmed(leg.stage) ?? `Leg #${asTrimmed(leg.sequence) ?? idx + 1}`,
        formatTransportLegSummary(leg) || '—',
      ),
    ),
  );
}

function appendCommonMetadataSegments(
  prefix: string,
  doc: JsonRecord,
  children: DocumentNode[],
): void {
  const datesSeg = buildDatesSegment(`${prefix}.dates`, 'Dates', doc.dates, 'Date');
  if (datesSeg) children.push(datesSeg);
  const refsSeg = buildReferencesSegment(`${prefix}.references`, doc.references);
  if (refsSeg) children.push(refsSeg);
  const legsSeg = buildTransportLegsSegment(`${prefix}.transport_legs`, doc.transport_legs);
  if (legsSeg) children.push(legsSeg);
  const eqSeg = buildEquipmentSegment(`${prefix}.equipment`, doc.equipment);
  if (eqSeg) children.push(eqSeg);
  const notesSeg = buildNotesSegment(`${prefix}.notes`, doc.notes);
  if (notesSeg) children.push(notesSeg);
}

function buildVesselSegment(id: string, rawVessel: unknown): DocumentSegmentNode | null {
  if (!isRecord(rawVessel)) return null;
  const fields = compactFields([
    fieldEntry('vessel_name', 'Vessel Name', rawVessel.vessel_name),
    fieldEntry('vessel_code', 'Vessel Code', rawVessel.vessel_code),
    fieldEntry('voyage_number', 'Voyage #', rawVessel.voyage_number),
    fieldEntry('carrier_scac', 'Carrier SCAC', rawVessel.carrier_scac),
    fieldEntry('country', 'Flag / Country', rawVessel.country),
  ]);
  return fields.length > 0 ? makeBizSegment(id, 'Vessel & Voyage', fields) : null;
}

function buildPortGroup(id: string, port: JsonRecord, index: number): DocumentGroupNode {
  const fn = asTrimmed(port.port_function) ?? `Port #${index + 1}`;
  const codeOrName = asTrimmed(port.port_name) ?? asTrimmed(port.port_code);
  const title = codeOrName ? `${fn} — ${codeOrName}` : fn;
  const children: DocumentNode[] = [];
  const infoFields = compactFields([
    fieldEntry('port_function', 'Function', port.port_function),
    fieldEntry('port_code', 'Port Code', port.port_code),
    fieldEntry('location_qualifier', 'Qualifier', port.location_qualifier),
    fieldEntry('port_name', 'Port Name', port.port_name),
    fieldEntry('terminal_name', 'Terminal', port.terminal_name),
    fieldEntry('state', 'State', port.state),
    fieldEntry('country', 'Country', port.country),
  ]);
  if (infoFields.length > 0) {
    children.push(makeBizSegment(`${id}.info`, 'Port Details', infoFields));
  }
  const datesSeg = buildDatesSegment(`${id}.dates`, 'Port Dates', port.dates, 'Date');
  if (datesSeg) children.push(datesSeg);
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
    nestedParties: [],
    children,
    totalErrorCount: 0,
  };
}

function interpretShipmentStatus(
  doc: JsonRecord,
  docIndex: number,
  hint?: EdiDocumentMetadataHint,
): BusinessJsonInterpretationResult {
  const pathPrefix = `biz[${docIndex}]`;
  const header = resolveDocumentHeader(doc, '214', 'Shipment Status', hint);
  const errors: ParsedEdiError[] = [];

  const shipmentId = requireStringField(doc, 'shipment_id', 'shipment_status', errors);
  const rawEvents = asRecordArray(doc.events);
  if (rawEvents.length === 0) {
    errors.push(
      makeBizValidationError(
        'MISSING_REQUIRED_FIELD',
        'shipment_status',
        'events',
        "Missing required non-empty 'events' array for shipment_status.",
      ),
    );
  }

  const headerFields = compactFields([
    fieldEntry('shipment_id', 'Shipment ID', doc.shipment_id),
    fieldEntry('reference_id', 'Reference / PRO #', doc.reference_id),
    fieldEntry('carrier_scac', 'Carrier SCAC', doc.carrier_scac),
    fieldEntry('consignment_number', 'Consignment #', doc.consignment_number),
    asStringArray(doc.marks).length > 0
      ? fieldEntry('marks', 'Marks', asStringArray(doc.marks).join(', '))
      : null,
  ]);
  const children: DocumentNode[] = [];
  if (headerFields.length > 0) {
    children.push(makeBizSegment(`${pathPrefix}.header`, 'Shipment Status Summary', headerFields));
  }
  appendCommonMetadataSegments(pathPrefix, doc, children);

  rawEvents.forEach((ev, idx) => {
    const seq =
      asTrimmed(ev.sequence) ??
      (typeof ev.sequence === 'number' ? String(ev.sequence) : String(idx + 1));
    const evStatus = requireStringField(
      ev,
      'status',
      `events[${idx}]`,
      errors,
      `events[${idx}].status`,
    );
    const evChildren: DocumentNode[] = [];
    const evFields = compactFields([
      fieldEntry('status', 'Status', ev.status),
      fieldEntry('reason', 'Reason', ev.reason),
      fieldEntry('date', 'Date', ev.date),
      fieldEntry('time', 'Time', ev.time),
      fieldEntry('timezone', 'Timezone', ev.timezone),
      fieldEntry(
        'location',
        'Location',
        [asTrimmed(ev.city), asTrimmed(ev.state), asTrimmed(ev.country)]
          .filter(Boolean)
          .join(', ') ||
          asTrimmed(ev.location_name) ||
          asTrimmed(ev.location_code),
      ),
      fieldEntry('weight', 'Weight', formatWeight(ev.weight)),
      fieldEntry('quantity', 'Quantity', ev.quantity),
      fieldEntry('volume', 'Volume', formatVolume(ev.volume)),
      asStringArray(ev.purchase_orders).length > 0
        ? fieldEntry(
            'purchase_orders',
            'Purchase Orders',
            asStringArray(ev.purchase_orders).join(', '),
          )
        : null,
    ]);
    if (evFields.length > 0) {
      evChildren.push(
        makeBizSegment(`${pathPrefix}.events[${idx}].info`, 'Status Event', evFields),
      );
    }
    if (isRecord(ev.equipment)) {
      const eqText = formatEquipmentSummary(ev.equipment);
      if (eqText) {
        evChildren.push(
          makeBizSegment(`${pathPrefix}.events[${idx}].equipment`, 'Event Equipment', [
            makeInfoField('equipment', 'Equipment', eqText),
          ]),
        );
      }
    }
    const exceptions = asRecordArray(ev.exceptions);
    if (exceptions.length > 0) {
      evChildren.push(
        makeBizSegment(
          `${pathPrefix}.events[${idx}].exceptions`,
          'Lading Exceptions',
          exceptions.map((ex, exIdx) =>
            makeInfoField(
              `exc_${exIdx}`,
              asTrimmed(ex.exception_type) ?? 'Exception',
              [ex.quantity !== undefined ? `Qty ${ex.quantity}` : null, asTrimmed(ex.packaging)]
                .filter(Boolean)
                .join(' · ') || '—',
            ),
          ),
        ),
      );
    }
    const evRefs = buildReferencesSegment(`${pathPrefix}.events[${idx}].refs`, ev.references);
    if (evRefs) evChildren.push(evRefs);
    const evNotes = buildNotesSegment(`${pathPrefix}.events[${idx}].notes`, ev.notes);
    if (evNotes) evChildren.push(evNotes);

    children.push({
      kind: 'group',
      id: `${pathPrefix}.events[${idx}]`,
      rawKey: '',
      groupType: 'loop',
      title: evStatus ? `Event #${seq} — ${evStatus}` : `Event #${seq}`,
      subtitle: null,
      badge: null,
      isEnvelope: false,
      summary: null,
      nestedParties: [],
      children: evChildren,
      totalErrorCount: 0,
    });
  });

  const highlights: DocumentSummaryHighlight[] = [];
  if (shipmentId) highlights.push({ label: 'Shipment ID', value: shipmentId });
  const refId = asTrimmed(doc.reference_id);
  if (refId) highlights.push({ label: 'Reference', value: refId });
  const carrier = asTrimmed(doc.carrier_scac);
  if (carrier) highlights.push({ label: 'Carrier', value: carrier });
  highlights.push({ label: 'Events', value: String(rawEvents.length) });

  return buildOverviewResult(
    pathPrefix,
    header,
    shipmentId,
    highlights,
    children,
    buildPartiesList(pathPrefix, doc.parties),
    errors,
  );
}

function interpretFreightInvoice(
  doc: JsonRecord,
  docIndex: number,
  hint?: EdiDocumentMetadataHint,
): BusinessJsonInterpretationResult {
  const pathPrefix = `biz[${docIndex}]`;
  const header = resolveDocumentHeader(doc, '210', 'Freight Invoice', hint);
  const errors: ParsedEdiError[] = [];

  const invoiceNumber = requireStringField(doc, 'invoice_number', 'freight_invoice', errors);
  const headerFields = compactFields([
    fieldEntry('invoice_number', 'Invoice #', doc.invoice_number),
    fieldEntry('shipment_id', 'Shipment ID', doc.shipment_id),
    fieldEntry('carrier_scac', 'Carrier SCAC', doc.carrier_scac),
    fieldEntry('payment_method', 'Payment Method', doc.payment_method),
    fieldEntry('invoice_date', 'Invoice Date', doc.invoice_date),
    fieldEntry('currency', 'Currency', doc.currency),
    fieldEntry('net_amount_due', 'Net Amount Due', formatMoneyAmount(doc.net_amount_due)),
  ]);
  const children: DocumentNode[] = [];
  if (headerFields.length > 0) {
    children.push(makeBizSegment(`${pathPrefix}.header`, 'Invoice Header', headerFields));
  }
  if (isRecord(doc.payment_terms)) {
    const termFields = compactFields([
      fieldEntry('terms_type', 'Terms Type', doc.payment_terms.terms_type),
      fieldEntry('discount_percent', 'Discount %', doc.payment_terms.discount_percent),
      fieldEntry('net_due_date', 'Due Date', doc.payment_terms.net_due_date),
      fieldEntry('net_days', 'Net Days', doc.payment_terms.net_days),
      fieldEntry('description', 'Description', doc.payment_terms.description),
    ]);
    if (termFields.length > 0) {
      children.push(makeBizSegment(`${pathPrefix}.terms`, 'Payment Terms', termFields));
    }
  }
  if (isRecord(doc.totals)) {
    const totalFields = compactFields([
      fieldEntry('weight', 'Total Weight', formatWeight(doc.totals.weight)),
      fieldEntry('total_charge', 'Total Charge', formatMoneyAmount(doc.totals.total_charge)),
      fieldEntry('freight_rate', 'Rate', doc.totals.freight_rate),
      fieldEntry('rate_qualifier', 'Rate Qualifier', doc.totals.rate_qualifier),
      fieldEntry('volume', 'Total Volume', formatVolume(doc.totals.volume)),
      fieldEntry('lading_quantity', 'Lading Qty', doc.totals.lading_quantity),
    ]);
    if (totalFields.length > 0) {
      children.push(makeBizSegment(`${pathPrefix}.totals`, 'Invoice Totals', totalFields));
    }
  }
  appendCommonMetadataSegments(pathPrefix, doc, children);

  const lineItems = asRecordArray(doc.line_items);
  lineItems.forEach((li, idx) => {
    const lineNo =
      asTrimmed(li.line_number) ??
      (typeof li.line_number === 'number' ? String(li.line_number) : String(idx + 1));
    const desc = asTrimmed(li.description);
    const liChildren: DocumentNode[] = [];
    const liFields = compactFields([
      fieldEntry('description', 'Description', li.description),
      fieldEntry('commodity_code', 'Commodity Code', li.commodity_code),
      fieldEntry('billed_quantity', 'Billed Qty', li.billed_quantity),
      fieldEntry('billed_qualifier', 'Qualifier', li.billed_qualifier),
      fieldEntry('weight', 'Weight', formatWeight(li.weight)),
      fieldEntry('lading_quantity', 'Lading Qty', li.lading_quantity),
      fieldEntry('packaging', 'Packaging', li.packaging),
      fieldEntry('freight_class', 'Freight Class', li.freight_class),
    ]);
    if (liFields.length > 0) {
      liChildren.push(makeBizSegment(`${pathPrefix}.lines[${idx}].info`, 'Line Details', liFields));
    }
    const charges = asRecordArray(li.charges);
    if (charges.length > 0) {
      liChildren.push(
        makeBizSegment(
          `${pathPrefix}.lines[${idx}].charges`,
          'Freight Charges',
          charges.map((ch, cIdx) =>
            makeInfoField(
              `chg_${cIdx}`,
              asTrimmed(ch.charge_type) ?? asTrimmed(ch.description) ?? `Charge #${cIdx + 1}`,
              [
                formatMoneyAmount(ch.amount),
                asTrimmed(ch.rate_qualifier),
                asTrimmed(ch.freight_rate) ? `Rate ${asTrimmed(ch.freight_rate)}` : null,
              ]
                .filter(Boolean)
                .join(' · ') || '—',
            ),
          ),
        ),
      );
    }
    const liRefs = buildReferencesSegment(`${pathPrefix}.lines[${idx}].refs`, li.references);
    if (liRefs) liChildren.push(liRefs);
    const liNotes = buildNotesSegment(`${pathPrefix}.lines[${idx}].notes`, li.notes);
    if (liNotes) liChildren.push(liNotes);

    children.push({
      kind: 'group',
      id: `${pathPrefix}.lines[${idx}]`,
      rawKey: '',
      groupType: 'loop',
      title: desc ? `Line #${lineNo} — ${desc}` : `Line #${lineNo}`,
      subtitle: null,
      badge: null,
      isEnvelope: false,
      summary: null,
      nestedParties: [],
      children: liChildren,
      totalErrorCount: 0,
    });
  });

  const highlights: DocumentSummaryHighlight[] = [];
  if (invoiceNumber) highlights.push({ label: 'Invoice #', value: invoiceNumber });
  const shipmentId = asTrimmed(doc.shipment_id);
  if (shipmentId) highlights.push({ label: 'Shipment ID', value: shipmentId });
  const netDue = formatMoneyAmount(doc.net_amount_due);
  if (netDue) highlights.push({ label: 'Net Due', value: netDue });
  const carrier = asTrimmed(doc.carrier_scac);
  if (carrier) highlights.push({ label: 'Carrier', value: carrier });
  highlights.push({ label: 'Lines', value: String(lineItems.length) });

  return buildOverviewResult(
    pathPrefix,
    header,
    invoiceNumber,
    highlights,
    children,
    buildPartiesList(pathPrefix, doc.parties),
    errors,
  );
}

function interpretFunctionalAck(
  doc: JsonRecord,
  docIndex: number,
  hint?: EdiDocumentMetadataHint,
): BusinessJsonInterpretationResult {
  const pathPrefix = `biz[${docIndex}]`;
  const header = resolveDocumentHeader(doc, '997', 'Functional Acknowledgment', hint);
  const errors: ParsedEdiError[] = [];

  const ackStatus = requireStringField(doc, 'ack_status', 'functional_acknowledgment', errors);
  const controlRef =
    asTrimmed(doc.group_control_number) ?? asTrimmed(doc.interchange_control_number);
  if (!controlRef) {
    errors.push(
      makeBizValidationError(
        'MISSING_REQUIRED_FIELD',
        'functional_acknowledgment',
        'control_number',
        "Missing required 'group_control_number' or 'interchange_control_number'.",
      ),
    );
  }

  const errCodes = asStringArray(doc.error_codes);
  const headerFields = compactFields([
    fieldEntry('ack_status', 'Acknowledgment Status', doc.ack_status),
    fieldEntry('accepted', 'Accepted', doc.accepted),
    fieldEntry('group_code', 'Functional Group', doc.group_code),
    fieldEntry('group_control_number', 'Group Control #', doc.group_control_number),
    fieldEntry(
      'interchange_control_number',
      'Interchange Control #',
      doc.interchange_control_number,
    ),
    fieldEntry('implementation_guide', 'Implementation Guide', doc.implementation_guide),
    fieldEntry('included_transactions', 'Included Sets', doc.included_transactions),
    fieldEntry('received_transactions', 'Received Sets', doc.received_transactions),
    fieldEntry('accepted_transactions', 'Accepted Sets', doc.accepted_transactions),
    errCodes.length > 0 ? fieldEntry('error_codes', 'Error Codes', errCodes.join(', ')) : null,
  ]);
  const children: DocumentNode[] = [
    makeBizSegment(`${pathPrefix}.ack`, 'Acknowledgment Summary', headerFields),
  ];

  const txns = asRecordArray(doc.transactions);
  txns.forEach((tx, tIdx) => {
    const txType = asTrimmed(tx.transaction_type) ?? 'Set';
    const txCtrl = asTrimmed(tx.control_number) ?? String(tIdx + 1);
    const txStatus = asTrimmed(tx.ack_status);
    const txChildren: DocumentNode[] = [];
    const txErrors = asStringArray(tx.error_codes);
    const txSummaryFields = compactFields([
      fieldEntry('transaction_type', 'Transaction Type', tx.transaction_type),
      fieldEntry('control_number', 'Control #', tx.control_number),
      fieldEntry('ack_status', 'Status', tx.ack_status),
      fieldEntry('accepted', 'Accepted', tx.accepted),
      txErrors.length > 0 ? fieldEntry('error_codes', 'Error Codes', txErrors.join(', ')) : null,
    ]);
    if (txSummaryFields.length > 0) {
      txChildren.push(
        makeBizSegment(
          `${pathPrefix}.tx[${tIdx}].summary`,
          'Transaction Response',
          txSummaryFields,
        ),
      );
    }

    const segErrs = asRecordArray(tx.segment_errors);
    if (segErrs.length > 0) {
      const segFields: InterpretedField[] = segErrs.map((se, sIdx) => {
        const elems = asRecordArray(se.element_errors)
          .map((el) => {
            const pos = el.element_position !== undefined ? `pos ${el.element_position}` : null;
            const ec = asTrimmed(el.error_code) ? `err ${asTrimmed(el.error_code)}` : null;
            return [pos, asTrimmed(el.element_reference), ec].filter(Boolean).join(' ');
          })
          .filter(Boolean);
        return makeInfoField(
          `seg_err_${sIdx}`,
          `${asTrimmed(se.segment_id) ?? 'Segment'} @ pos ${se.position ?? '?'}`,
          [
            asTrimmed(se.error_code) ? `Code ${asTrimmed(se.error_code)}` : null,
            asTrimmed(se.loop_id) ? `Loop ${asTrimmed(se.loop_id)}` : null,
            elems.length > 0 ? `Elements: ${elems.join('; ')}` : null,
          ]
            .filter(Boolean)
            .join(' · ') || 'Error reported',
        );
      });
      txChildren.push(
        makeBizSegment(
          `${pathPrefix}.tx[${tIdx}].seg_errors`,
          'Segment & Element Errors',
          segFields,
        ),
      );
    }

    children.push({
      kind: 'group',
      id: `${pathPrefix}.tx[${tIdx}]`,
      rawKey: '',
      groupType: 'loop',
      title: txStatus ? `${txType} #${txCtrl} — ${txStatus}` : `${txType} #${txCtrl}`,
      subtitle: null,
      badge: null,
      isEnvelope: false,
      summary: null,
      nestedParties: [],
      children: txChildren,
      totalErrorCount: 0,
    });
  });

  const highlights: DocumentSummaryHighlight[] = [];
  if (ackStatus) highlights.push({ label: 'Ack Status', value: ackStatus });
  if (controlRef) highlights.push({ label: 'Control #', value: controlRef });
  const groupCode = asTrimmed(doc.group_code);
  if (groupCode) highlights.push({ label: 'Group', value: groupCode });
  if (
    typeof doc.accepted_transactions === 'number' &&
    typeof doc.received_transactions === 'number'
  ) {
    highlights.push({
      label: 'Sets Accepted',
      value: `${doc.accepted_transactions}/${doc.received_transactions}`,
    });
  }

  return buildOverviewResult(pathPrefix, header, controlRef, highlights, children, [], errors);
}

function interpretAdvanceShipNotice(
  doc: JsonRecord,
  docIndex: number,
  hint?: EdiDocumentMetadataHint,
): BusinessJsonInterpretationResult {
  const pathPrefix = `biz[${docIndex}]`;
  const header = resolveDocumentHeader(doc, '856', 'Advance Ship Notice', hint);
  const errors: ParsedEdiError[] = [];

  const asnId = requireStringField(doc, 'asn_id', 'advance_ship_notice', errors);
  const headerFields = compactFields([
    fieldEntry('asn_id', 'ASN / Despatch ID', doc.asn_id),
    fieldEntry('purpose', 'Purpose', doc.purpose),
    fieldEntry('ship_date', 'Ship Date', doc.ship_date),
    fieldEntry('ship_time', 'Ship Time', doc.ship_time),
    fieldEntry('hierarchical_structure_code', 'Structure Code', doc.hierarchical_structure_code),
    fieldEntry('totals_quantity', 'Total Quantity', doc.totals_quantity),
  ]);
  const children: DocumentNode[] = [];
  if (headerFields.length > 0) {
    children.push(makeBizSegment(`${pathPrefix}.header`, 'ASN Header', headerFields));
  }
  appendCommonMetadataSegments(pathPrefix, doc, children);

  const nodes = asRecordArray(doc.hierarchy_nodes);
  nodes.forEach((node, idx) => {
    const nodeId = asTrimmed(node.id) ?? String(idx + 1);
    const level = asTrimmed(node.level) ?? 'Node';
    const nodeChildren: DocumentNode[] = [];
    const prodIds = asRecordArray(node.product_ids)
      .map((p) => {
        const t = asTrimmed(p.type);
        const v = asTrimmed(p.value);
        return t && v ? `${t}: ${v}` : v;
      })
      .filter(Boolean);
    const measurements = asRecordArray(node.measurements)
      .map((m) =>
        [asTrimmed(m.qualifier), m.value !== undefined ? String(m.value) : null, asTrimmed(m.unit)]
          .filter(Boolean)
          .join(' '),
      )
      .filter(Boolean);
    const nodeFields = compactFields([
      fieldEntry('level', 'Level', node.level),
      fieldEntry('parent_id', 'Parent Node', node.parent_id),
      fieldEntry('purchase_order_number', 'PO #', node.purchase_order_number),
      fieldEntry('order_date', 'Order Date', node.order_date),
      fieldEntry('line_number', 'Line #', node.line_number),
      fieldEntry('description', 'Description', node.description),
      fieldEntry('quantity_shipped', 'Qty Shipped', node.quantity_shipped),
      fieldEntry('quantity_unit', 'Unit', node.quantity_unit),
      fieldEntry('packaging', 'Packaging', node.packaging),
      fieldEntry('package_count', 'Packages', node.package_count),
      fieldEntry('weight', 'Weight', formatWeight(node.weight)),
      prodIds.length > 0 ? fieldEntry('product_ids', 'Product IDs', prodIds.join(', ')) : null,
      asStringArray(node.marks).length > 0
        ? fieldEntry('marks', 'Marks', asStringArray(node.marks).join(', '))
        : null,
      measurements.length > 0
        ? fieldEntry('measurements', 'Measurements', measurements.join(', '))
        : null,
    ]);
    if (nodeFields.length > 0) {
      nodeChildren.push(
        makeBizSegment(`${pathPrefix}.hl[${idx}].info`, 'Hierarchy Details', nodeFields),
      );
    }
    appendCommonMetadataSegments(`${pathPrefix}.hl[${idx}]`, node, nodeChildren);

    children.push({
      kind: 'group',
      id: `${pathPrefix}.hl[${idx}]`,
      rawKey: '',
      groupType: 'loop',
      title: `HL #${nodeId} — ${level}`,
      subtitle: asTrimmed(node.parent_id) ? `Parent HL #${asTrimmed(node.parent_id)}` : null,
      badge: null,
      isEnvelope: false,
      summary: null,
      nestedParties: buildPartiesList(`${pathPrefix}.hl[${idx}]`, node.parties),
      children: nodeChildren,
      totalErrorCount: 0,
    });
  });

  const highlights: DocumentSummaryHighlight[] = [];
  if (asnId) highlights.push({ label: 'ASN ID', value: asnId });
  const purpose = asTrimmed(doc.purpose);
  if (purpose) highlights.push({ label: 'Purpose', value: purpose });
  const shipDate = asTrimmed(doc.ship_date);
  if (shipDate) highlights.push({ label: 'Ship Date', value: shipDate });
  highlights.push({ label: 'Nodes', value: String(nodes.length) });

  return buildOverviewResult(
    pathPrefix,
    header,
    asnId,
    highlights,
    children,
    buildPartiesList(pathPrefix, doc.parties),
    errors,
  );
}

function interpretWarehouseOrder(
  doc: JsonRecord,
  docIndex: number,
  hint?: EdiDocumentMetadataHint,
): BusinessJsonInterpretationResult {
  const pathPrefix = `biz[${docIndex}]`;
  const header = resolveDocumentHeader(doc, '940', 'Warehouse Shipping Order', hint);
  const errors: ParsedEdiError[] = [];

  const action = requireStringField(doc, 'action', 'warehouse_shipping_order', errors);
  const orderNumber = requireStringField(
    doc,
    'depositor_order_number',
    'warehouse_shipping_order',
    errors,
  );

  const children: DocumentNode[] = [];
  const headerFields = compactFields([
    fieldEntry('action', 'Order Action', doc.action),
    fieldEntry('depositor_order_number', 'Depositor Order #', doc.depositor_order_number),
    fieldEntry('purchase_order_number', 'PO #', doc.purchase_order_number),
    fieldEntry('master_reference', 'Master Reference', doc.master_reference),
    fieldEntry('payment_method', 'Payment Method', doc.payment_method),
    isRecord(doc.carrier_info)
      ? fieldEntry('carrier_info', 'Carrier', formatTransportLegSummary(doc.carrier_info))
      : null,
  ]);
  children.push(makeBizSegment(`${pathPrefix}.header`, 'Warehouse Order Header', headerFields));
  if (isRecord(doc.totals)) {
    const totalFields = compactFields([
      fieldEntry('total_quantity', 'Total Quantity', doc.totals.total_quantity),
      fieldEntry('weight', 'Total Weight', formatWeight(doc.totals.weight)),
      fieldEntry('volume', 'Total Volume', formatVolume(doc.totals.volume)),
    ]);
    if (totalFields.length > 0) {
      children.push(makeBizSegment(`${pathPrefix}.totals`, 'Order Totals', totalFields));
    }
  }
  appendCommonMetadataSegments(pathPrefix, doc, children);

  const lines = asRecordArray(doc.line_items);
  lines.forEach((li, idx) => {
    const sku = asTrimmed(li.product_id) ?? asTrimmed(li.upc) ?? `Line #${idx + 1}`;
    const liChildren: DocumentNode[] = [];
    const liFields = compactFields([
      fieldEntry('quantity_ordered', 'Qty Ordered', li.quantity_ordered),
      fieldEntry('unit', 'Unit', li.unit),
      fieldEntry('product_id', 'Product ID', li.product_id),
      fieldEntry('product_id_type', 'Product ID Type', li.product_id_type),
      fieldEntry('upc', 'UPC', li.upc),
      fieldEntry('description', 'Description', li.description),
      fieldEntry('weight', 'Weight', formatWeight(li.weight)),
      asStringArray(li.marks).length > 0
        ? fieldEntry('marks', 'Marks', asStringArray(li.marks).join(', '))
        : null,
    ]);
    liChildren.push(
      makeBizSegment(`${pathPrefix}.lines[${idx}].info`, 'Line Allocation', liFields),
    );
    appendCommonMetadataSegments(`${pathPrefix}.lines[${idx}]`, li, liChildren);

    children.push({
      kind: 'group',
      id: `${pathPrefix}.lines[${idx}]`,
      rawKey: '',
      groupType: 'loop',
      title: `Item #${idx + 1} — ${sku}`,
      subtitle: null,
      badge: null,
      isEnvelope: false,
      summary: null,
      nestedParties: [],
      children: liChildren,
      totalErrorCount: 0,
    });
  });

  const highlights: DocumentSummaryHighlight[] = [];
  if (orderNumber) highlights.push({ label: 'Order #', value: orderNumber });
  if (action) highlights.push({ label: 'Action', value: action });
  const po = asTrimmed(doc.purchase_order_number);
  if (po) highlights.push({ label: 'PO #', value: po });
  highlights.push({ label: 'Line Items', value: String(lines.length) });

  return buildOverviewResult(
    pathPrefix,
    header,
    orderNumber,
    highlights,
    children,
    buildPartiesList(pathPrefix, doc.parties),
    errors,
  );
}

function interpretWarehouseAdvice(
  doc: JsonRecord,
  docIndex: number,
  hint?: EdiDocumentMetadataHint,
): BusinessJsonInterpretationResult {
  const pathPrefix = `biz[${docIndex}]`;
  const header = resolveDocumentHeader(doc, '945', 'Warehouse Shipping Advice', hint);
  const errors: ParsedEdiError[] = [];

  const reportingCode = requireStringField(
    doc,
    'reporting_code',
    'warehouse_shipping_advice',
    errors,
  );
  const orderNumber = requireStringField(
    doc,
    'depositor_order_number',
    'warehouse_shipping_advice',
    errors,
  );

  const children: DocumentNode[] = [];
  const headerFields = compactFields([
    fieldEntry('reporting_code', 'Reporting Code', doc.reporting_code),
    fieldEntry('depositor_order_number', 'Depositor Order #', doc.depositor_order_number),
    fieldEntry('shipment_id', 'Shipment ID', doc.shipment_id),
    fieldEntry('agent_shipment_id', 'Agent Shipment ID', doc.agent_shipment_id),
    fieldEntry('purchase_order_number', 'PO #', doc.purchase_order_number),
    fieldEntry('ship_date', 'Ship Date', doc.ship_date),
    fieldEntry('payment_method', 'Payment Method', doc.payment_method),
    isRecord(doc.carrier_info)
      ? fieldEntry('carrier_info', 'Carrier', formatTransportLegSummary(doc.carrier_info))
      : null,
    isRecord(doc.equipment)
      ? fieldEntry('equipment', 'Equipment', formatEquipmentSummary(doc.equipment))
      : null,
  ]);
  children.push(makeBizSegment(`${pathPrefix}.header`, 'Shipping Advice Header', headerFields));
  if (isRecord(doc.totals)) {
    const totalFields = compactFields([
      fieldEntry('total_units_shipped', 'Total Shipped', doc.totals.total_units_shipped),
      fieldEntry('weight', 'Total Weight', formatWeight(doc.totals.weight)),
      fieldEntry('lading_quantity', 'Lading Qty', doc.totals.lading_quantity),
      fieldEntry('volume', 'Total Volume', formatVolume(doc.totals.volume)),
    ]);
    if (totalFields.length > 0) {
      children.push(makeBizSegment(`${pathPrefix}.totals`, 'Shipment Totals', totalFields));
    }
  }
  const datesSeg = buildDatesSegment(`${pathPrefix}.dates`, 'Dates', doc.dates, 'Date');
  if (datesSeg) children.push(datesSeg);
  const refsSeg = buildReferencesSegment(`${pathPrefix}.references`, doc.references);
  if (refsSeg) children.push(refsSeg);
  const notesSeg = buildNotesSegment(`${pathPrefix}.notes`, doc.notes);
  if (notesSeg) children.push(notesSeg);

  const lines = asRecordArray(doc.line_items);
  lines.forEach((li, idx) => {
    const sku = asTrimmed(li.product_id) ?? asTrimmed(li.upc) ?? `Line #${idx + 1}`;
    const liChildren: DocumentNode[] = [];
    const liFields = compactFields([
      fieldEntry('shipment_status', 'Line Status', li.shipment_status),
      fieldEntry('quantity_ordered', 'Qty Ordered', li.quantity_ordered),
      fieldEntry('quantity_shipped', 'Qty Shipped', li.quantity_shipped),
      fieldEntry('quantity_difference', 'Difference', li.quantity_difference),
      fieldEntry('unit', 'Unit', li.unit),
      fieldEntry('product_id', 'Product ID', li.product_id),
      fieldEntry('lot_number', 'Lot #', li.lot_number),
      fieldEntry('description', 'Description', li.description),
      fieldEntry('weight', 'Weight', formatWeight(li.weight)),
      asStringArray(li.marks).length > 0
        ? fieldEntry('marks', 'Marks', asStringArray(li.marks).join(', '))
        : null,
    ]);
    liChildren.push(
      makeBizSegment(`${pathPrefix}.lines[${idx}].info`, 'Line Confirmation', liFields),
    );
    appendCommonMetadataSegments(`${pathPrefix}.lines[${idx}]`, li, liChildren);

    children.push({
      kind: 'group',
      id: `${pathPrefix}.lines[${idx}]`,
      rawKey: '',
      groupType: 'loop',
      title: `Item #${idx + 1} — ${sku}`,
      subtitle: asTrimmed(li.shipment_status),
      badge: null,
      isEnvelope: false,
      summary: null,
      nestedParties: [],
      children: liChildren,
      totalErrorCount: 0,
    });
  });

  const highlights: DocumentSummaryHighlight[] = [];
  if (orderNumber) highlights.push({ label: 'Order #', value: orderNumber });
  if (reportingCode) highlights.push({ label: 'Status', value: reportingCode });
  const shipmentId = asTrimmed(doc.shipment_id);
  if (shipmentId) highlights.push({ label: 'Shipment ID', value: shipmentId });
  highlights.push({ label: 'Line Items', value: String(lines.length) });

  return buildOverviewResult(
    pathPrefix,
    header,
    shipmentId ?? orderNumber,
    highlights,
    children,
    buildPartiesList(pathPrefix, doc.parties),
    errors,
  );
}

function interpretOceanStatus(
  doc: JsonRecord,
  docIndex: number,
  hint?: EdiDocumentMetadataHint,
): BusinessJsonInterpretationResult {
  const pathPrefix = `biz[${docIndex}]`;
  const header = resolveDocumentHeader(doc, '315', 'Ocean Shipment Status', hint);
  const errors: ParsedEdiError[] = [];

  const status = requireStringField(doc, 'status', 'ocean_shipment_status', errors);
  const container = [asTrimmed(doc.equipment_initial), asTrimmed(doc.equipment_number)]
    .filter(Boolean)
    .join('');

  const children: DocumentNode[] = [];
  const headerFields = compactFields([
    fieldEntry('status', 'Status', doc.status),
    fieldEntry('status_date', 'Status Date', doc.status_date),
    fieldEntry('status_time', 'Status Time', doc.status_time),
    fieldEntry('location_code', 'Location Code', doc.location_code),
    fieldEntry('location_name', 'Location', doc.location_name),
    fieldEntry('equipment', 'Container', container || null),
    fieldEntry('equipment_status', 'Container Status', doc.equipment_status),
    fieldEntry('equipment_type', 'Equipment Type', doc.equipment_type),
    asStringArray(doc.status_events).length > 0
      ? fieldEntry('status_events', 'Vessel Events', asStringArray(doc.status_events).join(', '))
      : null,
  ]);
  children.push(makeBizSegment(`${pathPrefix}.header`, 'Ocean Status Header', headerFields));

  const vesselSeg = buildVesselSegment(`${pathPrefix}.vessel`, doc.vessel);
  if (vesselSeg) children.push(vesselSeg);

  const refsSeg = buildReferencesSegment(`${pathPrefix}.references`, doc.references);
  if (refsSeg) children.push(refsSeg);

  const ports = asRecordArray(doc.ports);
  ports.forEach((port, idx) => {
    children.push(buildPortGroup(`${pathPrefix}.ports[${idx}]`, port, idx));
  });

  const highlights: DocumentSummaryHighlight[] = [];
  if (status) highlights.push({ label: 'Status', value: status });
  if (container) highlights.push({ label: 'Container', value: container });
  if (isRecord(doc.vessel) && asTrimmed(doc.vessel.vessel_name)) {
    highlights.push({ label: 'Vessel', value: asTrimmed(doc.vessel.vessel_name)! });
  }
  highlights.push({ label: 'Ports', value: String(ports.length) });

  return buildOverviewResult(
    pathPrefix,
    header,
    container || null,
    highlights,
    children,
    [],
    errors,
  );
}

function interpretShippingInstructions(
  doc: JsonRecord,
  docIndex: number,
  hint?: EdiDocumentMetadataHint,
): BusinessJsonInterpretationResult {
  const pathPrefix = `biz[${docIndex}]`;
  const header = resolveDocumentHeader(doc, '304', 'Shipping Instructions', hint);
  const errors: ParsedEdiError[] = [];

  const shipmentId = requireStringField(doc, 'shipment_id', 'shipping_instructions', errors);
  const children: DocumentNode[] = [];
  const headerFields = compactFields([
    fieldEntry('shipment_id', 'Booking / Reference ID', doc.shipment_id),
    fieldEntry('purpose', 'Purpose', doc.purpose),
    fieldEntry('carrier_scac', 'Carrier SCAC', doc.carrier_scac),
    fieldEntry('payment_method', 'Payment Method', doc.payment_method),
    fieldEntry('total_packages', 'Total Packages', doc.total_packages),
    fieldEntry('total_weight', 'Total Weight', formatWeight(doc.total_weight)),
  ]);
  children.push(
    makeBizSegment(`${pathPrefix}.header`, 'Shipping Instructions Header', headerFields),
  );

  const vesselSeg = buildVesselSegment(`${pathPrefix}.vessel`, doc.vessel);
  if (vesselSeg) children.push(vesselSeg);

  appendCommonMetadataSegments(pathPrefix, doc, children);

  const ports = asRecordArray(doc.ports);
  ports.forEach((port, idx) => {
    children.push(buildPortGroup(`${pathPrefix}.ports[${idx}]`, port, idx));
  });

  const goods = asRecordArray(doc.goods_items);
  goods.forEach((gi, idx) => {
    const itemNo =
      asTrimmed(gi.item_number) ??
      (typeof gi.item_number === 'number' ? String(gi.item_number) : String(idx + 1));
    const desc = asTrimmed(gi.description);
    const giFields = compactFields([
      fieldEntry('item_number', 'Item #', gi.item_number),
      fieldEntry('description', 'Description', gi.description),
      fieldEntry('commodity_code', 'Commodity Code', gi.commodity_code),
      fieldEntry('packaging', 'Packaging', gi.packaging),
      fieldEntry('package_count', 'Packages', gi.package_count),
      fieldEntry('weight', 'Weight', formatWeight(gi.weight)),
      fieldEntry('volume', 'Volume', formatVolume(gi.volume)),
    ]);
    children.push({
      kind: 'group',
      id: `${pathPrefix}.goods[${idx}]`,
      rawKey: '',
      groupType: 'loop',
      title: desc ? `Goods #${itemNo} — ${desc}` : `Goods #${itemNo}`,
      subtitle: null,
      badge: null,
      isEnvelope: false,
      summary: null,
      nestedParties: [],
      children: [makeBizSegment(`${pathPrefix}.goods[${idx}].info`, 'Cargo Details', giFields)],
      totalErrorCount: 0,
    });
  });

  const highlights: DocumentSummaryHighlight[] = [];
  if (shipmentId) highlights.push({ label: 'Shipment ID', value: shipmentId });
  const carrier = asTrimmed(doc.carrier_scac);
  if (carrier) highlights.push({ label: 'Carrier', value: carrier });
  highlights.push({ label: 'Ports', value: String(ports.length) });
  highlights.push({ label: 'Goods Items', value: String(goods.length) });

  return buildOverviewResult(
    pathPrefix,
    header,
    shipmentId,
    highlights,
    children,
    buildPartiesList(pathPrefix, doc.parties),
    errors,
  );
}

function interpretUnsupportedDocument(
  doc: JsonRecord,
  docIndex: number,
  docType: string,
  hint?: EdiDocumentMetadataHint,
): BusinessJsonInterpretationResult {
  const pathPrefix = `biz[${docIndex}]`;
  const txn = asTrimmed(doc.transaction_type) ?? asTrimmed(hint?.transactionType) ?? '';
  const header = resolveDocumentHeader(
    doc,
    txn,
    docType ? `Unsupported Document (${docType})` : 'Unsupported Business Document',
    hint,
  );
  const err = makeBizValidationError(
    'UNSUPPORTED_DOCUMENT_TYPE',
    'envelope',
    'document_type',
    `No Business JSON viewer strategy is registered for document_type '${docType || '(missing)'}'.`,
  );
  const fields = compactFields([
    fieldEntry('document_type', 'Document Type', doc.document_type),
    fieldEntry('schema_version', 'Schema Version', doc.schema_version),
    fieldEntry('transaction_type', 'Transaction Type', doc.transaction_type),
    fieldEntry('standard', 'Standard', doc.standard),
    fieldEntry('standard_version', 'Standard Version', doc.standard_version),
  ]);
  const segment = makeBizSegment(
    `${pathPrefix}.unsupported`,
    'Unsupported Canonical Document Type',
    fields,
    [err],
  );
  const highlights: DocumentSummaryHighlight[] = [];
  if (docType) highlights.push({ label: 'Document Type', value: docType });
  if (txn) highlights.push({ label: 'Transaction', value: txn });

  return buildOverviewResult(pathPrefix, header, null, highlights, [segment], [], [err]);
}

const BUSINESS_JSON_INTERPRETERS: Readonly<Record<string, BusinessJsonDocumentInterpreter>> = {
  load_tender: interpretLoadTender,
  load_tender_response: interpretLoadTenderResponse,
  shipment_status: interpretShipmentStatus,
  freight_invoice: interpretFreightInvoice,
  functional_acknowledgment: interpretFunctionalAck,
  advance_ship_notice: interpretAdvanceShipNotice,
  warehouse_shipping_order: interpretWarehouseOrder,
  warehouse_shipping_advice: interpretWarehouseAdvice,
  ocean_shipment_status: interpretOceanStatus,
  shipping_instructions: interpretShippingInstructions,
};

function interpretSingleBusinessJson(
  doc: JsonRecord,
  docIndex: number,
  hint?: EdiDocumentMetadataHint,
): BusinessJsonInterpretationResult {
  const docType = asTrimmed(doc.document_type)?.toLowerCase() ?? '';
  const interpreter = BUSINESS_JSON_INTERPRETERS[docType];
  if (!interpreter) {
    return interpretUnsupportedDocument(doc, docIndex, docType, hint);
  }
  return interpreter(doc, docIndex, hint);
}

/** Converts Canonical Business JSON (single doc or array) into InterpretedDocumentModel. */
export function interpretBusinessJsonToModel(
  data: unknown,
  validationErrors: readonly string[],
  hint?: EdiDocumentMetadataHint,
): InterpretedDocumentModel {
  const docs = Array.isArray(data) ? data.filter(isRecord) : isRecord(data) ? [data] : [];
  const { parsedErrors: externalErrors } = groupValidationErrors(validationErrors);
  const interpretedResults = docs.map((doc, idx) => interpretSingleBusinessJson(doc, idx, hint));
  const transactions = interpretedResults.map((res) => res.overview);
  const bizErrors = interpretedResults.flatMap((res) => res.errors);
  const parsedErrors = [...externalErrors, ...bizErrors];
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
