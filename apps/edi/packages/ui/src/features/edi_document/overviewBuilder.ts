import { formatEdifactReleaseVersion, isPartyGroupNode } from './astDetection';
import { EDI_DOC_TYPE_LABELS } from './constants';
import {
  combineQualifierAndId,
  extractPartySummary,
  fieldDisplay,
  fieldRaw,
  makeInfoField,
} from './partyExtractor';
import { buildTransactionSummary } from './summaryExtractors';
import type {
  DocumentGroupNode,
  DocumentNode,
  DocumentSegmentNode,
  DocumentSelection,
  EdiDocumentStandard,
  FunctionalGroupOverview,
  InterchangeOverview,
  InterpretedDocumentModel,
  InterpretedField,
  TransactionDocumentSummary,
  TransactionOverview,
} from './types';
import { formatEdiDate, formatEdiTime } from './valueFormatters';

function formatMetaDate(raw: string): string {
  return (raw ? formatEdiDate(raw) : null) || raw || '—';
}

function formatMetaTime(raw: string): string {
  return (raw ? formatEdiTime(raw) : null) || raw || '—';
}

function formatX12TestIndicator(code: string): string {
  const upper = code.toUpperCase();
  if (upper === 'T') return 'True';
  if (upper === 'P') return 'False';
  if (upper === 'I') return 'Information';
  return code || '—';
}

function formatX12AckIndicator(code: string): string {
  if (code === '1') return 'True';
  if (code === '0') return 'False';
  return code || '—';
}

export function buildTransactionOverview(params: {
  readonly id: string;
  readonly summary: TransactionDocumentSummary;
  readonly groupNode: DocumentGroupNode | null;
  readonly children: readonly DocumentNode[];
  readonly standard: EdiDocumentStandard;
}): TransactionOverview {
  const { id, summary, groupNode, children, standard } = params;
  const headerSegments = children.filter(
    (c): c is DocumentSegmentNode => c.kind === 'segment' && !c.isEnvelope,
  );
  const partyGroups = children.filter(isPartyGroupNode);
  const parties = partyGroups.map((g) => extractPartySummary(g, standard));
  const loops = children.filter(
    (c): c is DocumentGroupNode => c.kind === 'group' && !isPartyGroupNode(c),
  );
  const totalErrorCount = groupNode
    ? groupNode.totalErrorCount
    : children.reduce((acc, c) => acc + c.totalErrorCount, 0);

  return {
    id,
    controlNumber: summary.controlNumber ?? '',
    transactionType: summary.transactionType ?? '',
    documentTitle: summary.documentTitle,
    summary,
    groupNode,
    headerSegments,
    parties,
    loops,
    totalErrorCount,
  };
}

export function collectTransactionNodes(
  nodes: readonly DocumentNode[],
): readonly DocumentGroupNode[] {
  const out: DocumentGroupNode[] = [];
  for (const node of nodes) {
    if (node.kind !== 'group') continue;
    if (node.groupType === 'transaction') {
      out.push(node);
    } else if (node.groupType === 'functional_group' || node.groupType === 'interchange') {
      out.push(...collectTransactionNodes(node.children));
    }
  }
  return out;
}

export function buildFunctionalGroupOverview(
  groupNode: DocumentGroupNode,
  standard: EdiDocumentStandard,
  defaultVersion: string | null,
  hasGroupEnvelope = true,
): FunctionalGroupOverview {
  const gsSeg = groupNode.children.find(
    (c): c is DocumentSegmentNode => c.kind === 'segment' && (c.tag === 'GS' || c.tag === 'UNG'),
  );
  const txNodes = groupNode.children.filter(
    (c): c is DocumentGroupNode => c.kind === 'group' && c.groupType === 'transaction',
  );
  const transactions = txNodes.map((txNode, idx) =>
    buildTransactionOverview({
      id: txNode.id,
      summary:
        txNode.summary ??
        buildTransactionSummary({
          id: `${groupNode.id}-tx-${idx}`,
          standard,
          version: defaultVersion,
          transactionType: txNode.badge,
          controlNumber: null,
          body: {},
        }),
      groupNode: txNode,
      children: txNode.children,
      standard,
    }),
  );

  if (standard === 'EDIFACT') {
    const functionalCode = fieldRaw(gsSeg, '0038') || transactions[0]?.transactionType || '—';
    const senderId = fieldRaw(gsSeg, 'S006.0040') || '—';
    const receiverId = fieldRaw(gsSeg, 'S007.0044') || '—';
    const dateRaw = fieldRaw(gsSeg, 'S004.0017');
    const date = formatMetaDate(dateRaw);
    const timeRaw = fieldRaw(gsSeg, 'S004.0019');
    const time = formatMetaTime(timeRaw);
    const controlNumber = fieldRaw(gsSeg, '0048') || '—';
    const standardVersion =
      formatEdifactReleaseVersion(
        gsSeg ? Object.fromEntries(gsSeg.fields.map((f) => [f.elementKey, f.rawValue])) : undefined,
        'S008.0052',
        'S008.0054',
      ) ||
      defaultVersion ||
      '—';
    const responsibleAgency = fieldRaw(gsSeg, '0051') || 'UN';
    const functionalLabel = EDI_DOC_TYPE_LABELS[functionalCode.toUpperCase()] ?? functionalCode;

    return {
      id: groupNode.id,
      hasGroupEnvelope,
      controlNumber,
      functionalCode,
      functionalLabel,
      senderId,
      receiverId,
      date,
      time,
      metadataFields: [
        makeInfoField('S008', 'Standard Version', standardVersion),
        makeInfoField('0038', 'Transaction Type', functionalCode),
        makeInfoField('S006', 'Sender', senderId),
        makeInfoField('S007', 'Receiver', receiverId),
        makeInfoField('0017', 'Date', date, dateRaw),
        makeInfoField('0019', 'Time', time, timeRaw),
        makeInfoField('0048', 'Control Number', controlNumber),
        makeInfoField('0051', 'Responsible Agency', responsibleAgency),
      ],
      transactions,
      totalErrorCount: groupNode.totalErrorCount,
    };
  }

  const functionalCode = fieldRaw(gsSeg, 'GS01') || '—';
  const senderId = fieldRaw(gsSeg, 'GS02') || '—';
  const receiverId = fieldRaw(gsSeg, 'GS03') || '—';
  const dateRaw = fieldRaw(gsSeg, 'GS04');
  const date = formatMetaDate(dateRaw);
  const timeRaw = fieldRaw(gsSeg, 'GS05');
  const time = formatMetaTime(timeRaw);
  const controlNumber = fieldRaw(gsSeg, 'GS06') || '—';
  const responsibleAgency = fieldRaw(gsSeg, 'GS07') || 'X';
  const standardVersion = fieldRaw(gsSeg, 'GS08') || defaultVersion || '—';
  const functionalDisplay = fieldDisplay(gsSeg, 'GS01');
  const functionalLabel =
    functionalDisplay && functionalDisplay !== functionalCode
      ? `${functionalCode} — ${functionalDisplay}`
      : functionalCode;

  return {
    id: groupNode.id,
    hasGroupEnvelope,
    controlNumber,
    functionalCode,
    functionalLabel,
    senderId,
    receiverId,
    date,
    time,
    metadataFields: [
      makeInfoField('GS08', 'Standard Version', standardVersion),
      makeInfoField('GS01', 'Transaction Type', functionalLabel, functionalCode),
      makeInfoField('GS02', 'Sender', senderId),
      makeInfoField('GS03', 'Receiver', receiverId),
      makeInfoField('GS04', 'Date', date, dateRaw),
      makeInfoField('GS05', 'Time', time, timeRaw),
      makeInfoField('GS06', 'Control Number', controlNumber),
      makeInfoField('GS07', 'Responsible Agency', responsibleAgency),
    ],
    transactions,
    totalErrorCount: groupNode.totalErrorCount,
  };
}

export function buildInterchangeOverview(
  interchangeNode: DocumentGroupNode,
  standard: EdiDocumentStandard,
  defaultVersion: string | null,
): InterchangeOverview {
  const seg = interchangeNode.children.find(
    (c): c is DocumentSegmentNode => c.kind === 'segment' && (c.tag === 'ISA' || c.tag === 'UNB'),
  );
  const groupNodes = interchangeNode.children.filter(
    (c): c is DocumentGroupNode => c.kind === 'group' && c.groupType === 'functional_group',
  );
  const directTxNodes = interchangeNode.children.filter(
    (c): c is DocumentGroupNode => c.kind === 'group' && c.groupType === 'transaction',
  );

  const groups: FunctionalGroupOverview[] = groupNodes.map((g) =>
    buildFunctionalGroupOverview(g, standard, defaultVersion),
  );
  if (directTxNodes.length > 0) {
    groups.push(
      buildFunctionalGroupOverview(
        {
          kind: 'group',
          id: `${interchangeNode.id}.direct`,
          rawKey: 'group_direct',
          groupType: 'functional_group',
          title: 'Messages',
          subtitle: null,
          badge: null,
          isEnvelope: true,
          summary: null,
          nestedParties: [],
          children: directTxNodes,
          totalErrorCount: directTxNodes.reduce((sum, n) => sum + n.totalErrorCount, 0),
        },
        standard,
        defaultVersion,
        false,
      ),
    );
  }

  if (standard === 'EDIFACT') {
    const senderDisplay = combineQualifierAndId(
      fieldRaw(seg, 'S002.0007'),
      fieldRaw(seg, 'S002.0004'),
    );
    const receiverDisplay = combineQualifierAndId(
      fieldRaw(seg, 'S003.0007'),
      fieldRaw(seg, 'S003.0010'),
    );
    const standardVersion =
      [fieldRaw(seg, 'S001.0001'), fieldRaw(seg, 'S001.0002')].filter(Boolean).join(' v') ||
      defaultVersion ||
      '—';
    const dateRaw = fieldRaw(seg, 'S004.0017');
    const date = formatMetaDate(dateRaw);
    const timeRaw = fieldRaw(seg, 'S004.0019');
    const time = formatMetaTime(timeRaw);
    const testIndicator = fieldRaw(seg, '0035') === '1' ? 'True' : 'False';
    const acknowledgement = fieldRaw(seg, '0031') === '1' ? 'True' : 'False';
    const controlNumber = fieldRaw(seg, '0020') || '—';

    return {
      id: interchangeNode.id,
      controlNumber,
      metadataFields: [
        makeInfoField('S002', "Sender's Qualifier/ID", senderDisplay),
        makeInfoField('S003', "Recipient's Qualifier/ID", receiverDisplay),
        makeInfoField('S001.0001', 'Standard', 'UN/EDIFACT'),
        makeInfoField('S001.0002', 'Standard Version', standardVersion),
        makeInfoField('0017', 'Date', date, dateRaw),
        makeInfoField('0019', 'Time', time, timeRaw),
        makeInfoField('0035', 'Test Indicator', testIndicator),
        makeInfoField('0031', 'Acknowledgement', acknowledgement),
        makeInfoField('0020', 'Control Number', controlNumber),
      ],
      groups,
      totalErrorCount: interchangeNode.totalErrorCount,
    };
  }

  const senderDisplay = combineQualifierAndId(fieldRaw(seg, 'ISA05'), fieldRaw(seg, 'ISA06'));
  const receiverDisplay = combineQualifierAndId(fieldRaw(seg, 'ISA07'), fieldRaw(seg, 'ISA08'));
  const standardVersion = fieldRaw(seg, 'ISA12') || defaultVersion || '—';
  const dateRaw = fieldRaw(seg, 'ISA09');
  const date = formatMetaDate(dateRaw);
  const timeRaw = fieldRaw(seg, 'ISA10');
  const time = formatMetaTime(timeRaw);
  const testIndicator = formatX12TestIndicator(fieldRaw(seg, 'ISA15'));
  const acknowledgement = formatX12AckIndicator(fieldRaw(seg, 'ISA14'));
  const controlNumber = fieldRaw(seg, 'ISA13') || '—';
  const authQual = fieldRaw(seg, 'ISA01');
  const authInfo = fieldRaw(seg, 'ISA02');
  const authorizationDetails =
    authQual || authInfo ? [authQual, authInfo].filter(Boolean).join(', ') : null;
  const secQual = fieldRaw(seg, 'ISA03');
  const secInfo = fieldRaw(seg, 'ISA04');
  const securityDetails = secQual || secInfo ? [secQual, secInfo].filter(Boolean).join(', ') : null;

  const metadataFields: InterpretedField[] = [
    makeInfoField('ISA05/06', "Sender's Qualifier/ID", senderDisplay),
    makeInfoField('ISA07/08', "Recipient's Qualifier/ID", receiverDisplay),
    makeInfoField('STD', 'Standard', 'ANSI X12'),
    makeInfoField('ISA12', 'Standard Version', standardVersion),
    makeInfoField('ISA09', 'Date', date, dateRaw),
    makeInfoField('ISA10', 'Time', time, timeRaw),
    makeInfoField('ISA15', 'Test Indicator', testIndicator),
    makeInfoField('ISA14', 'Acknowledgement', acknowledgement),
    makeInfoField('ISA13', 'Control Number', controlNumber),
  ];
  if (authorizationDetails) {
    metadataFields.push(
      makeInfoField('ISA01/02', 'Authorization Qualifier/Details', authorizationDetails),
    );
  }
  if (securityDetails) {
    metadataFields.push(makeInfoField('ISA03/04', 'Security Qualifier/Details', securityDetails));
  }

  return {
    id: interchangeNode.id,
    controlNumber,
    metadataFields,
    groups,
    totalErrorCount: interchangeNode.totalErrorCount,
  };
}

/** Determines the default landing view level cleanly based on interchange/group/transaction cardinality. */
export function resolveInitialDocumentSelection(
  model: InterpretedDocumentModel,
): DocumentSelection {
  if (model.interchanges.length === 0) {
    return { level: 'transaction', interchangeIndex: 0, groupIndex: 0, transactionIndex: 0 };
  }
  if (model.interchanges.length > 1) {
    return { level: 'interchange', interchangeIndex: 0, groupIndex: 0, transactionIndex: 0 };
  }
  const interchange = model.interchanges[0];
  if (!interchange || interchange.groups.length !== 1) {
    return { level: 'interchange', interchangeIndex: 0, groupIndex: 0, transactionIndex: 0 };
  }
  const group = interchange.groups[0];
  if (!group) {
    return { level: 'interchange', interchangeIndex: 0, groupIndex: 0, transactionIndex: 0 };
  }
  if (!group.hasGroupEnvelope) {
    return {
      level: group.transactions.length > 1 ? 'interchange' : 'transaction',
      interchangeIndex: 0,
      groupIndex: 0,
      transactionIndex: 0,
    };
  }
  if (group.transactions.length > 1) {
    return { level: 'group', interchangeIndex: 0, groupIndex: 0, transactionIndex: 0 };
  }
  return { level: 'transaction', interchangeIndex: 0, groupIndex: 0, transactionIndex: 0 };
}
