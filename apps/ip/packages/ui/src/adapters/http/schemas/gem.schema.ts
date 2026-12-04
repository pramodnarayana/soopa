import { z } from 'zod';
import { GlobalEntityMapWireSchema } from './trace.schema';

export const GemEntryListWireSchema = z.array(GlobalEntityMapWireSchema);

export const ReconcileGemResultWireSchema = z.object({
  entity_domain: z.string(),
  source_connection_id: z.string(),
  dest_connection_id: z.string(),
  natural_key_field: z.string(),
  scanned_source_count: z.number(),
  indexed_dest_count: z.number(),
  auto_matched_count: z.number(),
  unmatched_count: z.number(),
  already_confirmed_count: z.number(),
});

export type ReconcileGemResultWire = z.infer<typeof ReconcileGemResultWireSchema>;
