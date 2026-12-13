import type { ParsedEdiError } from './ediErrors';

export type EdiDocumentStandard = 'X12' | 'EDIFACT';

export interface EdiDictionarySegment {
  readonly info: string;
  readonly elements: readonly string[];
}

export interface EdiDictionary {
  readonly segments: Readonly<Record<string, EdiDictionarySegment>>;
  readonly elements: Readonly<Record<string, string>>;
}

export interface EdiDocumentMetadataHint {
  readonly standard?: string | null;
  readonly version?: string | null;
  readonly transactionType?: string | null;
}

export interface EdiDocumentViewerProps {
  readonly data: Record<string, unknown> | readonly unknown[] | null | undefined;
  readonly validationErrors: readonly string[];
  readonly metadata?: EdiDocumentMetadataHint;
}

export interface InterpretedField {
  readonly elementKey: string;
  readonly elementRef: string | null;
  readonly label: string;
  readonly rawValue: string;
  readonly displayValue: string;
  readonly codeDescription: string | null;
  readonly rawCodeHint: string | null;
  readonly errors: readonly ParsedEdiError[];
}

export interface PartyContactInfo {
  readonly label: string;
  readonly value: string;
}

export interface PartySummary {
  readonly id: string;
  readonly roleCode: string;
  readonly roleLabel: string;
  readonly name: string | null;
  readonly identification: string | null;
  readonly addressLines: readonly string[];
  readonly cityStateZip: string | null;
  readonly country: string | null;
  readonly contacts: readonly PartyContactInfo[];
  readonly extraSegments: readonly DocumentSegmentNode[];
}

export interface DocumentSegmentNode {
  readonly kind: 'segment';
  readonly id: string;
  readonly tag: string;
  readonly title: string;
  readonly rawPreview: string;
  readonly isEnvelope: boolean;
  readonly fields: readonly InterpretedField[];
  readonly pairedFields: readonly InterpretedField[];
  readonly segmentErrors: readonly ParsedEdiError[];
  readonly totalErrorCount: number;
}

export interface DocumentGroupNode {
  readonly kind: 'group';
  readonly id: string;
  readonly rawKey: string;
  readonly groupType: 'interchange' | 'functional_group' | 'transaction' | 'loop';
  readonly title: string;
  readonly subtitle: string | null;
  readonly badge: string | null;
  readonly isEnvelope: boolean;
  readonly summary?: TransactionDocumentSummary | null;
  readonly nestedParties: readonly PartySummary[];
  readonly children: readonly DocumentNode[];
  readonly totalErrorCount: number;
}

export type DocumentNode = DocumentGroupNode | DocumentSegmentNode;

export interface DocumentSummaryHighlight {
  readonly label: string;
  readonly value: string;
}

export interface TransactionDocumentSummary {
  readonly id: string;
  readonly standard: EdiDocumentStandard;
  readonly version: string | null;
  readonly transactionType: string | null;
  readonly controlNumber: string | null;
  readonly documentTitle: string;
  readonly highlights: readonly DocumentSummaryHighlight[];
}

export type EdiDocumentViewLevel = 'interchange' | 'group' | 'transaction';

export interface DocumentSelection {
  readonly level: EdiDocumentViewLevel;
  readonly interchangeIndex: number;
  readonly groupIndex: number;
  readonly transactionIndex: number;
}

export interface TransactionOverview {
  readonly id: string;
  readonly controlNumber: string;
  readonly transactionType: string;
  readonly documentTitle: string;
  readonly summary: TransactionDocumentSummary;
  readonly groupNode: DocumentGroupNode | null;
  readonly headerSegments: readonly DocumentSegmentNode[];
  readonly parties: readonly PartySummary[];
  readonly loops: readonly DocumentGroupNode[];
  readonly totalErrorCount: number;
}

export interface FunctionalGroupOverview {
  readonly id: string;
  readonly hasGroupEnvelope: boolean;
  readonly controlNumber: string;
  readonly functionalCode: string;
  readonly functionalLabel: string;
  readonly senderId: string;
  readonly receiverId: string;
  readonly date: string;
  readonly time: string;
  readonly metadataFields: readonly InterpretedField[];
  readonly transactions: readonly TransactionOverview[];
  readonly totalErrorCount: number;
}

export interface InterchangeOverview {
  readonly id: string;
  readonly controlNumber: string;
  readonly metadataFields: readonly InterpretedField[];
  readonly groups: readonly FunctionalGroupOverview[];
  readonly totalErrorCount: number;
}

export interface InterpretedDocumentModel {
  readonly standard: EdiDocumentStandard;
  readonly version: string | null;
  readonly hasEdiCodes?: boolean;
  readonly parsedErrors: readonly ParsedEdiError[];
  readonly summaries: readonly TransactionDocumentSummary[];
  readonly interchanges: readonly InterchangeOverview[];
  readonly transactions: readonly TransactionOverview[];
  readonly nodes: readonly DocumentNode[];
  readonly totalErrorCount: number;
}
