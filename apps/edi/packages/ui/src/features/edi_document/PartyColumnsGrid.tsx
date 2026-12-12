import type { PartySummary } from './types';

interface PartyColumnsGridProps {
  readonly parties: readonly PartySummary[];
  readonly showEdiCodes: boolean;
}

/** Side-by-side multi-column Party layout (e.g., Shipper | Consignee, Ship From | Bill-To). */
export function PartyColumnsGrid({ parties, showEdiCodes }: PartyColumnsGridProps) {
  if (parties.length === 0) return null;

  return (
    <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
      {parties.map((party) => (
        <section
          key={party.id}
          aria-label={party.roleLabel}
          className="min-w-0 space-y-1.5 border-t border-border/80 pt-3"
        >
          <div className="flex items-center gap-2 border-b border-border/60 pb-1">
            <h4 className="text-xs font-semibold text-foreground">{party.roleLabel}:</h4>
            {showEdiCodes && party.roleCode ? (
              <code className="rounded bg-muted px-1 py-0.5 font-mono text-[10px] text-muted-foreground">
                {party.roleCode}
              </code>
            ) : null}
          </div>

          <div className="space-y-0.5 break-words pl-3 text-xs leading-relaxed text-foreground/90">
            {party.name ? <p className="font-medium text-foreground">{party.name}</p> : null}
            {party.addressLines.map((line, i) => (
              <p key={`${party.id}-addr-${i}`}>{line}</p>
            ))}
            {party.cityStateZip ? <p>{party.cityStateZip}</p> : null}
            {party.country ? <p className="text-muted-foreground">{party.country}</p> : null}
            {party.identification ? (
              <p className="pt-0.5 text-muted-foreground">ID: {party.identification}</p>
            ) : null}
            {party.contacts.map((contact, i) => (
              <p key={`${party.id}-contact-${i}`} className="text-muted-foreground">
                <span className="font-medium text-foreground/80">{contact.label}:</span>{' '}
                {contact.value}
              </p>
            ))}
            {party.extraSegments.map((seg) => (
              <div key={seg.id} className="pt-1">
                {seg.pairedFields.map((field) => (
                  <p key={`${seg.id}-${field.elementKey}`} className="text-muted-foreground">
                    <span className="font-medium text-foreground/80">{field.label}:</span>{' '}
                    {field.displayValue}
                  </p>
                ))}
              </div>
            ))}
          </div>
        </section>
      ))}
    </div>
  );
}
