import type { InterpretedField } from './types';

interface MetadataInfoSectionProps {
  readonly title: string;
  readonly fields: readonly InterpretedField[];
  readonly showEdiCodes: boolean;
}

/** Clean Soopa shaded section bar paired with aligned Key : Value metadata rows. */
export function MetadataInfoSection({ title, fields, showEdiCodes }: MetadataInfoSectionProps) {
  return (
    <section aria-label={title} className="space-y-3">
      <h3 className="rounded-md border border-border/70 bg-muted/70 px-3 py-1.5 text-sm font-semibold text-foreground">
        {title}
      </h3>
      <dl className="grid grid-cols-1 gap-x-6 gap-y-1.5 px-1 text-xs sm:grid-cols-[minmax(160px,220px)_1fr]">
        {fields.map((field) => (
          <div key={field.elementKey} className="contents">
            <dt className="flex items-center gap-1.5 font-semibold text-foreground">
              <span>{field.label}:</span>
              {showEdiCodes ? (
                <code className="rounded bg-muted px-1 py-0.5 font-mono text-[10px] font-normal text-muted-foreground">
                  {field.elementKey}
                </code>
              ) : null}
            </dt>
            <dd className="min-w-0 break-words text-foreground/90 tabular-nums">
              {field.displayValue}
              {showEdiCodes && field.rawValue && field.rawValue !== field.displayValue ? (
                <span className="ml-2 font-mono text-[10px] text-muted-foreground">
                  [{field.rawValue}]
                </span>
              ) : null}
            </dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
