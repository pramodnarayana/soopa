import { StructuredJsonLoggerAdapter } from '@soopa/ui';
import { useEffect, useMemo, useState } from 'react';
import { detectDocumentStandard, detectDocumentVersion } from './astDetection';
import { isBusinessJsonDocument } from './interpretBusinessJson';
import { isRecord, unwrapAstRecord } from './jsonHelpers';
import type { EdiDictionary, EdiDocumentMetadataHint, EdiDocumentStandard } from './types';

export const EMPTY_DICTIONARY: EdiDictionary = { segments: {}, elements: {} };

const dictionaryCache = new Map<EdiDocumentStandard, EdiDictionary>();
const inflightLoads = new Map<EdiDocumentStandard, Promise<EdiDictionary>>();

function isEdiDictionary(value: unknown): value is EdiDictionary {
  return isRecord(value) && isRecord(value.segments) && isRecord(value.elements);
}

export function unwrapDictionaryModule(loadedModule: unknown): EdiDictionary {
  if (isEdiDictionary(loadedModule)) {
    return loadedModule;
  }
  if (
    isRecord(loadedModule) &&
    'default' in loadedModule &&
    isEdiDictionary(loadedModule.default)
  ) {
    return loadedModule.default;
  }
  throw new Error('Loaded EDI dictionary module did not match expected schema.');
}

export async function loadStandardDictionary(
  standard: EdiDocumentStandard,
): Promise<EdiDictionary> {
  const cached = dictionaryCache.get(standard);
  if (cached) return cached;

  const existingLoad = inflightLoads.get(standard);
  if (existingLoad) return existingLoad;

  const promise = (
    standard === 'EDIFACT'
      ? import('./dictionaries/edifact.json')
      : import('./dictionaries/x12.json')
  )
    .then((mod) => {
      const dictionary = unwrapDictionaryModule(mod);
      dictionaryCache.set(standard, dictionary);
      return dictionary;
    })
    .finally(() => {
      inflightLoads.delete(standard);
    });

  inflightLoads.set(standard, promise);
  return promise;
}

interface AsyncDictionaryState {
  readonly standard: EdiDocumentStandard;
  readonly dictionary: EdiDictionary;
  readonly loadFailed: boolean;
}

/** Lazily loads the code-split standard EDI dictionary (X12 or EDIFACT) with in-flight deduplication and fallback. */
export function useStandardDictionary(
  data: unknown,
  hint?: EdiDocumentMetadataHint,
): {
  readonly dictionary: EdiDictionary | null;
  readonly loading: boolean;
  readonly dictionaryError: boolean;
  readonly standard: EdiDocumentStandard;
  readonly version: string | null;
} {
  const hintStandard = hint?.standard ?? null;
  const hintVersion = hint?.version ?? null;
  const astRoot = useMemo(() => unwrapAstRecord(data), [data]);
  const isBusinessJson = useMemo(() => isBusinessJsonDocument(astRoot), [astRoot]);
  const standard = useMemo(
    () => detectDocumentStandard(astRoot, { standard: hintStandard }),
    [astRoot, hintStandard],
  );
  const version = useMemo(
    () =>
      detectDocumentVersion(astRoot, standard, { standard: hintStandard, version: hintVersion }),
    [astRoot, standard, hintStandard, hintVersion],
  );
  const cachedDictionary = dictionaryCache.get(standard) ?? null;

  const [asyncState, setAsyncState] = useState<AsyncDictionaryState | null>(null);

  useEffect(() => {
    if (isBusinessJson || dictionaryCache.has(standard)) {
      return;
    }

    let active = true;
    loadStandardDictionary(standard)
      .then((dict) => {
        if (!active) return;
        setAsyncState({ standard, dictionary: dict, loadFailed: false });
      })
      .catch((err: unknown) => {
        if (!active) return;
        const logger = new StructuredJsonLoggerAdapter({
          bindings: { product: 'edi', component: 'useStandardDictionary', standard },
        });
        logger.error('edi_dictionary.load_failed', {
          error: err instanceof Error ? err.message : String(err),
        });
        setAsyncState({ standard, dictionary: EMPTY_DICTIONARY, loadFailed: true });
      });

    return () => {
      active = false;
    };
  }, [isBusinessJson, standard]);

  if (isBusinessJson) {
    return {
      dictionary: EMPTY_DICTIONARY,
      loading: false,
      dictionaryError: false,
      standard,
      version,
    };
  }

  const dictionary =
    cachedDictionary ?? (asyncState?.standard === standard ? asyncState.dictionary : null);
  const loading = cachedDictionary === null && asyncState?.standard !== standard;
  const dictionaryError =
    cachedDictionary === null && asyncState?.standard === standard && asyncState.loadFailed;

  return { dictionary, loading, dictionaryError, standard, version };
}
