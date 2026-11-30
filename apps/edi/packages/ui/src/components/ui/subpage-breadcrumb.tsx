import { Switch } from '@soopa/ui/components/ui/switch';
import { ArrowLeft } from 'lucide-react';
import type React from 'react';

export interface SubpageStatusToggle {
  readonly checked: boolean;
  readonly disabled?: boolean;
  readonly label: string;
  readonly onCheckedChange: (checked: boolean) => void;
}

export interface SubpageBreadcrumbProps {
  readonly section: string;
  readonly title: string;
  readonly onBack: () => void;
  readonly statusToggle?: SubpageStatusToggle;
  readonly actions?: React.ReactNode;
}

export function SubpageBreadcrumb({
  section,
  title,
  onBack,
  statusToggle,
  actions,
}: SubpageBreadcrumbProps) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border pb-4">
      <div className="flex min-w-0 items-center gap-2 text-sm">
        <button
          type="button"
          onClick={onBack}
          className="inline-flex shrink-0 items-center gap-1.5 rounded-sm text-muted-foreground transition-colors hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          <ArrowLeft aria-hidden="true" className="h-3.5 w-3.5" />
          <span>{section}</span>
        </button>
        <span aria-hidden="true" className="text-muted-foreground/50">
          /
        </span>
        <h2 className="truncate font-medium text-foreground">{title}</h2>
      </div>
      {statusToggle || actions ? (
        <div className="flex flex-wrap items-center gap-2.5">
          {statusToggle ? (
            <div className="inline-flex items-center gap-2 rounded-full border border-border bg-card px-3 py-1">
              <Switch
                checked={statusToggle.checked}
                disabled={statusToggle.disabled}
                aria-label={statusToggle.label}
                onCheckedChange={statusToggle.onCheckedChange}
                className="scale-90"
              />
              <span
                className={`text-xs ${
                  statusToggle.checked ? 'text-foreground' : 'text-muted-foreground'
                }`}
              >
                {statusToggle.checked ? 'Active' : 'Inactive'}
              </span>
            </div>
          ) : null}
          {actions}
        </div>
      ) : null}
    </div>
  );
}
