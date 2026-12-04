import type {
  ConfirmGemMatchInput,
  ReconcileGemCrosswalkInput,
  ReconcileGemCrosswalkResult,
} from '../../../domain/gem';
import type { ReconcileGemResultWire } from '../schemas/gem.schema';

export function mapReconcileGemToWire(input: ReconcileGemCrosswalkInput): Record<string, unknown> {
  return {
    entity_domain: input.entityDomain,
    source_connection_id: input.sourceConnectionId,
    dest_connection_id: input.destConnectionId,
    natural_key_field: input.naturalKeyField,
    ...(input.chunkSize !== undefined ? { chunk_size: input.chunkSize } : {}),
  };
}

export function mapReconcileGemFromWire(wire: ReconcileGemResultWire): ReconcileGemCrosswalkResult {
  return {
    entityDomain: wire.entity_domain,
    sourceConnectionId: wire.source_connection_id,
    destConnectionId: wire.dest_connection_id,
    naturalKeyField: wire.natural_key_field,
    scannedSourceCount: wire.scanned_source_count,
    indexedDestCount: wire.indexed_dest_count,
    autoMatchedCount: wire.auto_matched_count,
    unmatchedCount: wire.unmatched_count,
    alreadyConfirmedCount: wire.already_confirmed_count,
  };
}

export function mapConfirmGemMatchToWire(input: ConfirmGemMatchInput): Record<string, unknown> {
  return {
    dest_connection_id: input.destConnectionId,
    dest_entity_id: input.destEntityId,
  };
}
