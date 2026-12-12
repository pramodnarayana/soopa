import { decodeQualifierValue } from './qualifierRegistry';
import type {
  DocumentGroupNode,
  DocumentSegmentNode,
  EdiDocumentStandard,
  InterpretedField,
  PartyContactInfo,
  PartySummary,
} from './types';

function findField(
  segment: DocumentSegmentNode | undefined,
  elementKey: string,
): InterpretedField | undefined {
  return segment?.fields.find((f) => f.elementKey === elementKey);
}

export function fieldRaw(segment: DocumentSegmentNode | undefined, elementKey: string): string {
  return findField(segment, elementKey)?.rawValue.trim() ?? '';
}

export function fieldDisplay(segment: DocumentSegmentNode | undefined, elementKey: string): string {
  const f = findField(segment, elementKey);
  if (!f) return '';
  return f.displayValue.trim() || f.rawValue.trim();
}

export function makeInfoField(
  elementKey: string,
  label: string,
  value: string,
  rawValue?: string,
): InterpretedField {
  return {
    elementKey,
    elementRef: null,
    label,
    rawValue: rawValue ?? value,
    displayValue: value,
    codeDescription: null,
    rawCodeHint: null,
    errors: [],
  };
}

export function combineQualifierAndId(qual: string, id: string): string {
  if (qual && id) return `${qual}/${id}`;
  return id || qual || '—';
}

function extractEdifactPartyFields(
  group: DocumentGroupNode,
  firstOf: (tag: string) => DocumentSegmentNode | undefined,
  allOf: (tag: string) => readonly DocumentSegmentNode[],
  consumedTags: Set<string>,
) {
  let roleCode = '';
  let roleLabel = group.title;
  let name: string | null = null;
  let identification: string | null = null;
  const addressLines: string[] = [];
  let city = '';
  let state = '';
  let zip = '';
  let country: string | null = null;
  const contacts: PartyContactInfo[] = [];

  const nad = firstOf('NAD');
  if (nad) {
    consumedTags.add('NAD');
    roleCode = fieldRaw(nad, '3035');
    roleLabel =
      (roleCode ? decodeQualifierValue('EDIFACT', '3035', '3035', roleCode) : null) ??
      (group.title.split(' — ')[0] || 'Party');
    name =
      [fieldRaw(nad, 'C080.3036'), fieldRaw(nad, 'C080.3036-2'), fieldRaw(nad, 'C080.3036-3')]
        .filter(Boolean)
        .join(' ') || null;
    const partyId = fieldRaw(nad, 'C082.3039');
    if (partyId) identification = partyId;
    for (const streetKey of ['C059.3042', 'C059.3042-2', 'C059.3042-3']) {
      const line = fieldRaw(nad, streetKey);
      if (line) addressLines.push(line);
    }
    city = fieldRaw(nad, '3164');
    state = fieldRaw(nad, 'C819.3229');
    zip = fieldRaw(nad, '3251');
    country = fieldRaw(nad, '3207') || null;
  }
  for (const cta of allOf('CTA')) {
    consumedTags.add('CTA');
    const contactName = fieldRaw(cta, 'C056.3412');
    if (contactName) contacts.push({ label: 'Contact', value: contactName });
  }
  for (const com of allOf('COM')) {
    consumedTags.add('COM');
    const num = fieldRaw(com, 'C076.3148');
    const qual = fieldDisplay(com, 'C076.3155') || 'Channel';
    if (num) contacts.push({ label: qual, value: num });
  }

  return {
    roleCode,
    roleLabel,
    name,
    identification,
    addressLines,
    city,
    state,
    zip,
    country,
    contacts,
  };
}

function extractX12PartyFields(
  group: DocumentGroupNode,
  firstOf: (tag: string) => DocumentSegmentNode | undefined,
  allOf: (tag: string) => readonly DocumentSegmentNode[],
  consumedTags: Set<string>,
) {
  let roleCode = '';
  let roleLabel = group.title;
  let name: string | null = null;
  let identification: string | null = null;
  const addressLines: string[] = [];
  let city = '';
  let state = '';
  let zip = '';
  let country: string | null = null;
  const contacts: PartyContactInfo[] = [];

  const n1 = firstOf('N1');
  if (n1) {
    consumedTags.add('N1');
    roleCode = fieldRaw(n1, 'N101');
    roleLabel =
      (roleCode ? decodeQualifierValue('X12', 'F98', 'N101', roleCode) : null) ??
      (group.title.split(' — ')[0] || 'Party');
    name = fieldRaw(n1, 'N102') || null;
    const idQual = fieldDisplay(n1, 'N103');
    const idVal = fieldRaw(n1, 'N104');
    if (idVal) identification = idQual ? `${idQual}: ${idVal}` : idVal;
  }
  const n2 = firstOf('N2');
  if (n2) {
    consumedTags.add('N2');
    const extraName = [fieldRaw(n2, 'N201'), fieldRaw(n2, 'N202')].filter(Boolean).join(' ');
    if (extraName) name = name ? `${name} (${extraName})` : extraName;
  }
  for (const n3 of allOf('N3')) {
    consumedTags.add('N3');
    const l1 = fieldRaw(n3, 'N301');
    const l2 = fieldRaw(n3, 'N302');
    if (l1) addressLines.push(l1);
    if (l2) addressLines.push(l2);
  }
  const n4 = firstOf('N4');
  if (n4) {
    consumedTags.add('N4');
    city = fieldRaw(n4, 'N401');
    state = fieldRaw(n4, 'N402');
    zip = fieldRaw(n4, 'N403');
    country = fieldRaw(n4, 'N404') || null;
  }
  for (const g61 of allOf('G61')) {
    consumedTags.add('G61');
    const contactName = fieldRaw(g61, 'G6102');
    const channel = fieldDisplay(g61, 'G6103') || 'Contact';
    const num = fieldRaw(g61, 'G6104');
    if (contactName && contactName.toUpperCase() !== 'NONE') {
      contacts.push({ label: 'Contact', value: contactName });
    }
    if (num) contacts.push({ label: channel, value: num });
  }
  for (const per of allOf('PER')) {
    consumedTags.add('PER');
    const contactName = fieldRaw(per, 'PER02');
    if (contactName) contacts.push({ label: 'Contact', value: contactName });
    for (const [qKey, vKey] of [
      ['PER03', 'PER04'],
      ['PER05', 'PER06'],
      ['PER07', 'PER08'],
    ] as const) {
      const val = fieldRaw(per, vKey);
      const label = fieldDisplay(per, qKey) || 'Contact';
      if (val) contacts.push({ label, value: val });
    }
  }

  return {
    roleCode,
    roleLabel,
    name,
    identification,
    addressLines,
    city,
    state,
    zip,
    country,
    contacts,
  };
}

/** Extracts a structured side-by-side PartySummary from an X12 `loop_N1` or EDIFACT `loop_NAD` group node. */
export function extractPartySummary(
  group: DocumentGroupNode,
  standard: EdiDocumentStandard,
): PartySummary {
  const segs = group.children.filter((c): c is DocumentSegmentNode => c.kind === 'segment');
  const firstOf = (tag: string) => segs.find((s) => s.tag === tag);
  const allOf = (tag: string) => segs.filter((s) => s.tag === tag);
  const consumedTags = new Set<string>();

  const parsed =
    standard === 'EDIFACT'
      ? extractEdifactPartyFields(group, firstOf, allOf, consumedTags)
      : extractX12PartyFields(group, firstOf, allOf, consumedTags);

  const stateZip = [parsed.state, parsed.zip].filter(Boolean).join(' ');
  const cityStateZip = [parsed.city, stateZip].filter(Boolean).join(', ') || null;
  const extraSegments = segs.filter((s) => !consumedTags.has(s.tag) && !s.isEnvelope);

  return {
    id: group.id,
    roleCode: parsed.roleCode,
    roleLabel: parsed.roleLabel,
    name: parsed.name,
    identification: parsed.identification,
    addressLines: parsed.addressLines,
    cityStateZip,
    country: parsed.country,
    contacts: parsed.contacts,
    extraSegments,
  };
}
