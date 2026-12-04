/**
 * Domain types for Global Entity Map (GEM) Crosswalk reconciliation & confirmation.
 */

export interface ListGemEntriesFilter {
  readonly entityDomain?: string;
  readonly sourceConnectionId?: string;
  readonly destConnectionId?: string;
  readonly matchStatus?: string;
  readonly limit?: number;
  readonly offset?: number;
}

export interface ReconcileGemCrosswalkInput {
  readonly entityDomain: string;
  readonly sourceConnectionId: string;
  readonly destConnectionId: string;
  readonly naturalKeyField: string;
  readonly chunkSize?: number;
}

export interface ReconcileGemCrosswalkResult {
  readonly entityDomain: string;
  readonly sourceConnectionId: string;
  readonly destConnectionId: string;
  readonly naturalKeyField: string;
  readonly scannedSourceCount: number;
  readonly indexedDestCount: number;
  readonly autoMatchedCount: number;
  readonly unmatchedCount: number;
  readonly alreadyConfirmedCount: number;
}

export interface ConfirmGemMatchInput {
  readonly destConnectionId: string;
  readonly destEntityId: string;
}
