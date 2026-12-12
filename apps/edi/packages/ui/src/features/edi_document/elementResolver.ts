import type { EdiDictionary, EdiDocumentStandard } from './types';

export interface ResolvedElementMetadata {
  readonly label: string;
  readonly elementRef: string | null;
}

function resolveEdifactElement(
  dictionary: EdiDictionary,
  segmentTag: string,
  elementKey: string,
): ResolvedElementMetadata {
  const fullKeyLookup = dictionary.elements[elementKey];
  if (fullKeyLookup) {
    return { label: fullKeyLookup, elementRef: elementKey };
  }

  const tailTag = elementKey.includes('.')
    ? (elementKey.split('.').pop() ?? elementKey)
    : elementKey;
  const tagLookup = dictionary.elements[tailTag];
  if (tagLookup) {
    return { label: tagLookup, elementRef: tailTag };
  }

  const posMatch = elementKey.match(/^[A-Z0-9]+(\d{2})$/);
  const segDef = dictionary.segments[segmentTag];
  if (posMatch?.[1] && segDef) {
    const idx = Number.parseInt(posMatch[1], 10) - 1;
    const fRef = segDef.elements[idx];
    if (fRef) {
      return { label: dictionary.elements[fRef] ?? fRef, elementRef: fRef };
    }
  }

  return { label: elementKey, elementRef: tailTag || null };
}

function resolveX12Element(
  dictionary: EdiDictionary,
  segmentTag: string,
  elementKey: string,
): ResolvedElementMetadata {
  const segDef = dictionary.segments[segmentTag];
  const match = elementKey.match(/^[A-Z0-9]+(\d{2})$/);
  if (match?.[1] && segDef) {
    const idx = Number.parseInt(match[1], 10) - 1;
    const fRef = segDef.elements[idx];
    if (fRef) {
      return {
        label: dictionary.elements[fRef] ?? fRef,
        elementRef: fRef,
      };
    }
  }

  if (dictionary.elements[elementKey]) {
    return { label: dictionary.elements[elementKey], elementRef: elementKey };
  }

  return { label: `Field ${elementKey}`, elementRef: null };
}

/** Resolves human field labels across X12 positional elements and EDIFACT composite/4-digit elements. */
export function resolveElementMetadata(
  standard: EdiDocumentStandard,
  dictionary: EdiDictionary,
  segmentTag: string,
  elementKey: string,
): ResolvedElementMetadata {
  if (standard === 'EDIFACT') {
    return resolveEdifactElement(dictionary, segmentTag, elementKey);
  }
  return resolveX12Element(dictionary, segmentTag, elementKey);
}
