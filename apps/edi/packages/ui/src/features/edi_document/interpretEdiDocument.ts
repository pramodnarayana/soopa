import {
  detectDocumentStandard,
  detectDocumentVersion,
  formatEdifactReleaseVersion,
  isPartyGroupNode,
  isSegmentObject,
} from './astDetection';
import { EDI_DOC_TYPE_LABELS } from './constants';
import { groupValidationErrors, type ParsedEdiError } from './ediErrors';
import { buildSegmentNode } from './fieldPairing';
import { interpretBusinessJsonToModel, isBusinessJsonDocument } from './interpretBusinessJson';
import { asRecords, asTrimmed, type JsonRecord, unwrapAstRecord } from './jsonHelpers';
import {
  buildInterchangeOverview,
  buildTransactionOverview,
  collectTransactionNodes,
} from './overviewBuilder';
import { extractPartySummary } from './partyExtractor';
import { decodeQualifierValue } from './qualifierRegistry';
import { buildTransactionSummary, type RawTransactionContext } from './summaryExtractors';
import type {
  DocumentGroupNode,
  DocumentNode,
  EdiDictionary,
  EdiDocumentMetadataHint,
  EdiDocumentStandard,
  InterchangeOverview,
  InterpretedDocumentModel,
  TransactionDocumentSummary,
  TransactionOverview,
} from './types';

export { detectDocumentStandard, detectDocumentVersion } from './astDetection';
export { resolveInitialDocumentSelection } from './overviewBuilder';

interface LoopTitleInfo {
  readonly title: string;
  readonly subtitle: string | null;
  readonly badge: string | null;
  readonly groupType: DocumentGroupNode['groupType'];
  readonly isEnvelope: boolean;
}

type LoopTitleBuilder = (rawLoop: JsonRecord) => LoopTitleInfo;

function docTitleSuffix(code: string | null): string {
  if (!code) return '';
  const name = EDI_DOC_TYPE_LABELS[code.toUpperCase()];
  return name ? ` · ${code} ${name}` : ` · ${code}`;
}

const LOOP_TITLE_BUILDERS: Readonly<Record<string, LoopTitleBuilder>> = {
  interchange_ISA: (raw) => {
    const isa = asRecords(raw.ISA)[0];
    const sender = asTrimmed(isa?.ISA06) ?? 'Sender';
    const receiver = asTrimmed(isa?.ISA08) ?? 'Receiver';
    const ctrl = asTrimmed(isa?.ISA13);
    return {
      title: `Interchange · ${sender} → ${receiver}${ctrl ? ` · #${ctrl}` : ''}`,
      subtitle: null,
      badge: 'ISA',
      groupType: 'interchange',
      isEnvelope: true,
    };
  },
  group_GS: (raw) => {
    const gs = asRecords(raw.GS)[0];
    const gs01 = asTrimmed(gs?.GS01) ?? 'Group';
    const gs06 = asTrimmed(gs?.GS06);
    const firstSt = asRecords(raw.transaction_ST)[0];
    const st01 = asTrimmed(asRecords(firstSt?.ST)[0]?.ST01);
    return {
      title: `Functional Group${docTitleSuffix(st01) || ` · ${gs01}`}${gs06 ? ` · #${gs06}` : ''}`,
      subtitle: null,
      badge: gs01,
      groupType: 'functional_group',
      isEnvelope: true,
    };
  },
  transaction_ST: (raw) => {
    const st = asRecords(raw.ST)[0];
    const st01 = asTrimmed(st?.ST01);
    const st02 = asTrimmed(st?.ST02);
    return {
      title: `Transaction${st02 ? ` #${st02}` : ''}${docTitleSuffix(st01)}`,
      subtitle: null,
      badge: st01,
      groupType: 'transaction',
      isEnvelope: false,
    };
  },
  interchange_UNB: (raw) => {
    const unb = asRecords(raw.UNB)[0];
    const sender = asTrimmed(unb?.['S002.0004']) ?? 'Sender';
    const receiver = asTrimmed(unb?.['S003.0010']) ?? 'Receiver';
    const ctrl = asTrimmed(unb?.['0020']);
    return {
      title: `Interchange · ${sender} → ${receiver}${ctrl ? ` · #${ctrl}` : ''}`,
      subtitle: null,
      badge: 'UNB',
      groupType: 'interchange',
      isEnvelope: true,
    };
  },
  group_UNG: (raw) => {
    const ung = asRecords(raw.UNG)[0];
    const ctrl = asTrimmed(ung?.['0048']);
    return {
      title: `Functional Group${ctrl ? ` · #${ctrl}` : ''}`,
      subtitle: null,
      badge: 'UNG',
      groupType: 'functional_group',
      isEnvelope: true,
    };
  },
  transaction_UNH: (raw) => {
    const unh = asRecords(raw.UNH)[0];
    const msgType = asTrimmed(unh?.['S009.0065']);
    const msgRef = asTrimmed(unh?.['0062']);
    return {
      title: `Message${msgRef ? ` #${msgRef}` : ''}${docTitleSuffix(msgType)}`,
      subtitle: null,
      badge: msgType,
      groupType: 'transaction',
      isEnvelope: false,
    };
  },
  loop_S5: (raw) => {
    const s5 = asRecords(raw.S5)[0];
    const stopNum = asTrimmed(s5?.S501);
    const reasonCode = asTrimmed(s5?.S502);
    const reasonLabel = reasonCode
      ? (decodeQualifierValue('X12', 'F163', 'S502', reasonCode) ?? reasonCode)
      : null;
    const prefix = stopNum ? `Stop #${stopNum}` : 'Stop';
    return {
      title: reasonLabel ? `${prefix} — ${reasonLabel}` : prefix,
      subtitle: null,
      badge: reasonCode,
      groupType: 'loop',
      isEnvelope: false,
    };
  },
  loop_N1: (raw) => {
    const n1 = asRecords(raw.N1)[0];
    const n4 = asRecords(raw.N4)[0];
    const roleCode = asTrimmed(n1?.N101);
    const roleLabel = roleCode
      ? (decodeQualifierValue('X12', 'F98', 'N101', roleCode) ?? roleCode)
      : 'Party';
    const name = asTrimmed(n1?.N102);
    const city = asTrimmed(n4?.N401);
    const state = asTrimmed(n4?.N402);
    const zip = asTrimmed(n4?.N403);
    const loc = [city, [state, zip].filter(Boolean).join(' ')].filter(Boolean).join(', ');
    return {
      title: name ? `${roleLabel} — ${name}` : roleLabel,
      subtitle: loc || null,
      badge: roleCode,
      groupType: 'loop',
      isEnvelope: false,
    };
  },
  loop_NAD: (raw) => {
    const nad = asRecords(raw.NAD)[0];
    const roleCode = asTrimmed(nad?.['3035']);
    const roleLabel = roleCode
      ? (decodeQualifierValue('EDIFACT', '3035', '3035', roleCode) ?? roleCode)
      : 'Party';
    const name = asTrimmed(nad?.['C080.3036']);
    return {
      title: name ? `${roleLabel} — ${name}` : roleLabel,
      subtitle: null,
      badge: roleCode,
      groupType: 'loop',
      isEnvelope: false,
    };
  },
  loop_L5: (raw) => {
    const l5 = asRecords(raw.L5)[0];
    const lineNum = asTrimmed(l5?.L501);
    const desc = asTrimmed(l5?.L502);
    const prefix = lineNum ? `Item #${lineNum}` : 'Item';
    return {
      title: desc ? `${prefix} — ${desc}` : prefix,
      subtitle: null,
      badge: null,
      groupType: 'loop',
      isEnvelope: false,
    };
  },
  loop_PO1: (raw) => {
    const po1 = asRecords(raw.PO1)[0];
    const lineNum = asTrimmed(po1?.PO101);
    const qty = asTrimmed(po1?.PO102);
    const uom = asTrimmed(po1?.PO103);
    const suffix = qty ? ` · Qty ${qty}${uom ? ` ${uom}` : ''}` : '';
    return {
      title: `Line Item${lineNum ? ` #${lineNum}` : ''}${suffix}`,
      subtitle: null,
      badge: null,
      groupType: 'loop',
      isEnvelope: false,
    };
  },
  loop_AK2: (raw) => {
    const ak2 = asRecords(raw.AK2)[0];
    const tx = asTrimmed(ak2?.AK201);
    const ctrl = asTrimmed(ak2?.AK202);
    return {
      title: `Acknowledged Transaction${ctrl ? ` #${ctrl}` : ''}${tx ? ` (${tx})` : ''}`,
      subtitle: null,
      badge: tx,
      groupType: 'loop',
      isEnvelope: false,
    };
  },
  loop_LX: (raw) => {
    const lx = asRecords(raw.LX)[0];
    const seq = asTrimmed(lx?.LX01);
    return {
      title: seq ? `Assigned Line #${seq}` : 'Assigned Line',
      subtitle: null,
      badge: null,
      groupType: 'loop',
      isEnvelope: false,
    };
  },
};

function buildFallbackLoopTitle(rawKey: string, dictionary: EdiDictionary): LoopTitleInfo {
  const segTag = rawKey.replace(/^loop_/, '');
  const segInfo = dictionary.segments[segTag]?.info;
  return {
    title: segInfo ? `${segInfo} (${segTag})` : segTag,
    subtitle: null,
    badge: null,
    groupType: 'loop',
    isEnvelope: false,
  };
}

function buildTransactionContextFromGroup(params: {
  readonly id: string;
  readonly standard: EdiDocumentStandard;
  readonly version: string | null;
  readonly groupObj: JsonRecord;
  readonly hint?: EdiDocumentMetadataHint;
}): RawTransactionContext {
  const { id, standard, version, groupObj, hint } = params;
  if (standard === 'EDIFACT') {
    const unhSeg = asRecords(groupObj.UNH)[0];
    return {
      id,
      standard,
      version: formatEdifactReleaseVersion(unhSeg, 'S009.0052', 'S009.0054') ?? version,
      transactionType: asTrimmed(unhSeg?.['S009.0065']) ?? hint?.transactionType ?? null,
      controlNumber: asTrimmed(unhSeg?.['0062']),
      body: groupObj,
    };
  }
  const stSeg = asRecords(groupObj.ST)[0];
  return {
    id,
    standard,
    version,
    transactionType: asTrimmed(stSeg?.ST01) ?? hint?.transactionType ?? null,
    controlNumber: asTrimmed(stSeg?.ST02),
    body: groupObj,
  };
}

function buildChildrenFromObject(params: {
  readonly pathPrefix: string;
  readonly record: JsonRecord;
  readonly standard: EdiDocumentStandard;
  readonly version: string | null;
  readonly dictionary: EdiDictionary;
  readonly errorMap: ReadonlyMap<string, readonly ParsedEdiError[]>;
}): readonly DocumentNode[] {
  const { pathPrefix, record, standard, version, dictionary, errorMap } = params;
  const nodes: DocumentNode[] = [];

  for (const [key, value] of Object.entries(record)) {
    const items = asRecords(value);
    if (items.length === 0) continue;

    if (isSegmentObject(key, items, dictionary)) {
      items.forEach((segObj, idx) => {
        nodes.push(
          buildSegmentNode({
            id: `${pathPrefix}.${key}[${idx}]`,
            tag: key,
            rawSegment: segObj,
            standard,
            dictionary,
            errorMap,
          }),
        );
      });
      continue;
    }

    const titleKey = key === 'message_UNH' ? 'transaction_UNH' : key;
    const titleBuilder = LOOP_TITLE_BUILDERS[titleKey];

    items.forEach((groupObj, idx) => {
      const groupPath = `${pathPrefix}.${key}[${idx}]`;
      const meta = titleBuilder ? titleBuilder(groupObj) : buildFallbackLoopTitle(key, dictionary);
      const childVer =
        key === 'group_GS' ? (asTrimmed(asRecords(groupObj.GS)[0]?.GS08) ?? version) : version;
      const children = buildChildrenFromObject({
        pathPrefix: groupPath,
        record: groupObj,
        standard,
        version: childVer,
        dictionary,
        errorMap,
      });
      const txSummary =
        meta.groupType === 'transaction'
          ? buildTransactionSummary(
              buildTransactionContextFromGroup({
                id: groupPath,
                standard,
                version: childVer,
                groupObj,
              }),
            )
          : null;
      const primaryHighlight = txSummary?.highlights[0];
      const subtitle =
        meta.subtitle ??
        (primaryHighlight ? `${primaryHighlight.label}: ${primaryHighlight.value}` : null);
      const nestedParties =
        meta.groupType === 'loop'
          ? children
              .filter(isPartyGroupNode)
              .map((partyGroup) => extractPartySummary(partyGroup, standard))
          : [];
      const totalErrorCount = children.reduce((acc, child) => acc + child.totalErrorCount, 0);
      nodes.push({
        kind: 'group',
        id: groupPath,
        rawKey: key,
        groupType: meta.groupType,
        title: meta.title,
        subtitle,
        badge: meta.badge,
        isEnvelope: meta.isEnvelope,
        summary: txSummary,
        nestedParties,
        children,
        totalErrorCount,
      });
    });
  }

  return nodes;
}

function collectGroupSummaries(
  nodes: readonly DocumentNode[],
): readonly TransactionDocumentSummary[] {
  const collected: TransactionDocumentSummary[] = [];
  for (const node of nodes) {
    if (node.kind !== 'group') continue;
    if (node.groupType === 'transaction' && node.summary) {
      collected.push(node.summary);
    }
    collected.push(...collectGroupSummaries(node.children));
  }
  return collected;
}

/** Pure domain interpreter transforming raw Bots ASTs or unwrapped EdiJson payloads into plain business data. */
export function interpretEdiDocument(
  data: unknown,
  dictionary: EdiDictionary,
  validationErrors: readonly string[],
  hint?: EdiDocumentMetadataHint,
): InterpretedDocumentModel {
  const astRoot = unwrapAstRecord(data);
  if (isBusinessJsonDocument(astRoot)) {
    return interpretBusinessJsonToModel(astRoot, validationErrors, hint);
  }
  const standard = detectDocumentStandard(astRoot, hint);
  const version = detectDocumentVersion(astRoot, standard, hint);
  const { parsedErrors, errorMap } = groupValidationErrors(validationErrors);

  const rootRecords = asRecords(astRoot);
  const childrenPerRoot = rootRecords.map((rec, idx) =>
    buildChildrenFromObject({
      pathPrefix: `doc[${idx}]`,
      record: rec,
      standard,
      version,
      dictionary,
      errorMap,
    }),
  );
  const nodes: DocumentNode[] = childrenPerRoot.flat();

  const interchangeNodes = nodes.filter(
    (n): n is DocumentGroupNode => n.kind === 'group' && n.groupType === 'interchange',
  );
  const interchanges: readonly InterchangeOverview[] = interchangeNodes.map((icNode) =>
    buildInterchangeOverview(icNode, standard, version),
  );

  const envelopeTransactions = interchanges.flatMap((ic) =>
    ic.groups.flatMap((g) => g.transactions),
  );

  const standaloneTxNodes = envelopeTransactions.length > 0 ? [] : collectTransactionNodes(nodes);

  const transactions: readonly TransactionOverview[] =
    envelopeTransactions.length > 0
      ? envelopeTransactions
      : standaloneTxNodes.length > 0
        ? standaloneTxNodes.map((txNode, idx) =>
            buildTransactionOverview({
              id: txNode.id,
              summary:
                txNode.summary ??
                buildTransactionSummary({
                  id: `tx-${idx}`,
                  standard,
                  version,
                  transactionType: txNode.badge,
                  controlNumber: null,
                  body: rootRecords[idx] ?? {},
                }),
              groupNode: txNode,
              children: txNode.children,
              standard,
            }),
          )
        : rootRecords.map((doc, idx) => {
            const summary = buildTransactionSummary(
              buildTransactionContextFromGroup({
                id: `tx-${idx}`,
                standard,
                version,
                groupObj: doc,
                hint,
              }),
            );
            return buildTransactionOverview({
              id: summary.id,
              summary,
              groupNode: null,
              children: childrenPerRoot[idx] ?? [],
              standard,
            });
          });

  const groupSummaries = collectGroupSummaries(nodes);
  const summaries: readonly TransactionDocumentSummary[] =
    groupSummaries.length > 0 ? groupSummaries : transactions.map((tx) => tx.summary);

  const totalErrorCount = nodes.reduce((acc, node) => acc + node.totalErrorCount, 0);

  return {
    standard,
    version,
    hasEdiCodes: true,
    parsedErrors,
    summaries,
    interchanges,
    transactions,
    nodes,
    totalErrorCount,
  };
}
