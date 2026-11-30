import { AlertTriangle } from 'lucide-react';
import { groupValidationErrors } from './ediErrors';
import { type EdiDocument, useEdiDictionary } from './useEdiDictionary';

interface ViewerProps {
  data: Record<string, unknown> | Array<unknown> | null | undefined; // The JSON AST
  validationErrors: string[];
}

export function EdiHumanReadableViewer({ data, validationErrors }: ViewerProps) {
  const normalizedData: EdiDocument | EdiDocument[] = Array.isArray(data)
    ? (data as EdiDocument[])
    : ((data ?? {}) as EdiDocument);
  const { dictionary, loading } = useEdiDictionary(normalizedData);

  if (loading) {
    return <div className="p-4 text-muted-foreground animate-pulse">Loading dictionary...</div>;
  }

  if (!dictionary) {
    return (
      <div role="alert" className="p-4 text-destructive">
        Failed to load EDI descriptions.
      </div>
    );
  }

  const { parsedErrors, errorMap } = groupValidationErrors(validationErrors);

  // Recursive function to render a node
  const renderNode = (key: string, value: unknown, depth = 0): React.ReactNode => {
    if (Array.isArray(value)) {
      return value.map((item, index) => (
        <div key={`${key}-${index}`} className="ml-4 border-l-2 border-border pl-4 py-2 mt-2">
          {renderNode(key, item, depth + 1)}
        </div>
      ));
    }

    if (typeof value === 'object' && value !== null) {
      return Object.entries(value).map(([childKey, childValue]) => {
        const segDef = dictionary.segments[childKey];
        const segErrors = errorMap.get(childKey) || [];
        const hasSegError = segErrors.length > 0;

        // If it's a known segment, render it nicely
        if (segDef && typeof childValue === 'object' && childValue !== null) {
          const headerBgClass = hasSegError ? 'bg-destructive/10' : 'bg-emerald-500/10';
          const headerTextClass = hasSegError
            ? 'text-destructive'
            : 'text-emerald-700 dark:text-emerald-300';
          const badgeClass = hasSegError
            ? 'bg-destructive text-destructive-foreground'
            : 'bg-emerald-600 text-white';

          const elemErrors = segErrors.filter((e) => e.element);
          const segmentOnlyErrors = segErrors.filter((e) => !e.element);
          const hasHeaderErrors = segmentOnlyErrors.length > 0;

          // If an error is for a missing element, inject it so it gets rendered
          const elementsToRender: Record<string, unknown> = {
            ...(childValue as Record<string, unknown>),
          };
          elemErrors.forEach((err) => {
            if (err.element && !(err.element in elementsToRender)) {
              elementsToRender[err.element] = '';
            }
          });

          return (
            <div
              key={childKey}
              className={`mb-3 bg-card rounded-lg border ${hasSegError ? 'border-destructive/40' : 'border-border'} shadow-sm overflow-hidden`}
            >
              <div
                className={`${headerBgClass} px-4 py-2 border-b border-border flex items-center justify-between`}
              >
                <div className={`font-semibold ${headerTextClass} flex items-center gap-2`}>
                  <span className={`${badgeClass} text-xs px-2 py-1 rounded font-mono`}>
                    {childKey}
                  </span>
                  <span>{segDef.info}</span>
                </div>
              </div>

              {hasHeaderErrors && (
                <div className="bg-destructive/10 border-b border-destructive/20 px-4 py-2">
                  <div className="flex items-start gap-2">
                    <AlertTriangle className="w-4 h-4 text-destructive mt-0.5 shrink-0" />
                    <ul className="text-sm font-medium text-destructive">
                      {segmentOnlyErrors.map((err, idx) => (
                        <li key={idx}>{err.localMessage}</li>
                      ))}
                    </ul>
                  </div>
                </div>
              )}

              <div className="p-4 bg-muted/30 grid grid-cols-1 md:grid-cols-2 gap-4">
                {Object.entries(elementsToRender).map(([elemKey, elemValue]) => {
                  const match = elemKey.match(/^[A-Z0-9]+(\d{2})$/);
                  let elemDesc = 'Unknown Element';
                  if (match) {
                    const idx = parseInt(match[1], 10) - 1; // 01 is index 0
                    const fRef = segDef.elements[idx];
                    if (fRef) {
                      elemDesc = dictionary.elements[fRef] || elemDesc;
                    }
                  }

                  const myErrors = elemErrors.filter((e) => e.element === elemKey);
                  const isElemError = myErrors.length > 0;
                  const elemTextClass = isElemError
                    ? 'text-destructive'
                    : 'text-emerald-600 dark:text-emerald-400';
                  const elemBgClass = isElemError
                    ? 'bg-destructive/5 border-destructive/30 shadow-sm'
                    : 'bg-card border-border';
                  const textColorClass =
                    isElemError && elemValue === ''
                      ? 'text-destructive/70 italic'
                      : isElemError
                        ? 'text-destructive font-bold'
                        : 'text-foreground';

                  return (
                    <div
                      key={elemKey}
                      className={`flex flex-col p-3 rounded border ${elemBgClass}`}
                    >
                      <span className="text-xs font-semibold text-muted-foreground uppercase flex items-center gap-2">
                        <span className={elemTextClass}>{elemKey}</span>
                        <span className="truncate">{elemDesc}</span>
                      </span>
                      {elemValue !== '' && (
                        <span className={`text-sm font-medium mt-1 break-all ${textColorClass}`}>
                          {typeof elemValue === 'string' ? elemValue : JSON.stringify(elemValue)}
                        </span>
                      )}
                      {isElemError && (
                        <div
                          className={`flex flex-col gap-1 ${elemValue !== '' ? 'mt-2 pt-2 border-t border-destructive/20' : 'mt-1'}`}
                        >
                          {myErrors.map((err, idx) => (
                            <div
                              key={idx}
                              className="flex items-center gap-1.5 text-destructive text-xs font-semibold"
                            >
                              <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
                              <span>{err.localMessage}</span>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          );
        }

        // Otherwise, it's a loop wrapper or standard container
        return (
          <div key={childKey} className="mt-2">
            {depth > 0 && (
              <div className="text-xs font-semibold text-muted-foreground uppercase tracking-wider mb-1">
                Loop {childKey}
              </div>
            )}
            {renderNode(childKey, childValue, depth + 1)}
          </div>
        );
      });
    }

    return <span className="text-sm font-medium text-foreground break-all">{String(value)}</span>;
  };

  // The root structure usually has the transactions object
  // bots AST typically: data -> {"type": "message", "record": { "ST": ... }} or similar
  const astRoot = (data as { record?: unknown })?.record || data;

  return (
    <div className="p-4 overflow-y-auto h-full bg-muted/20">
      {parsedErrors.length > 0 && (
        <div
          role="alert"
          className="mb-4 bg-destructive/10 border border-destructive/30 rounded-lg p-4 shadow-sm shrink-0"
        >
          <h3 className="text-destructive font-bold uppercase tracking-wider text-sm flex items-center gap-2 mb-2">
            <AlertTriangle className="w-5 h-5 text-destructive" />
            Validation Errors Summary
          </h3>
          <ul className="list-disc list-inside text-destructive text-sm space-y-1 font-medium">
            {parsedErrors.map((err, i) => (
              <li key={i}>{err.globalMessage || err.raw}</li>
            ))}
          </ul>
        </div>
      )}
      {renderNode('root', astRoot)}
    </div>
  );
}
