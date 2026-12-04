import { Button, FormSection, Input, Skeleton, StatusBadge, StatusTone } from '@soopa/ui';
import { LayoutGrid } from 'lucide-react';
import React, { useEffect, useState } from 'react';
import { useCatalogAppsQuery } from '../../application/use-catalog-queries';
import type { CatalogAppSummary } from '../../domain/catalog';
import { ApiProblemBanner } from '../shared/ApiProblemBanner';

export interface CreateConnectionCatalogStepProps {
  readonly onSelectApp: (app: CatalogAppSummary) => void;
  readonly onCancel: () => void;
}

export function CreateConnectionCatalogStep({
  onSelectApp,
  onCancel,
}: CreateConnectionCatalogStepProps): React.JSX.Element {
  const [search, setSearch] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');

  useEffect(() => {
    const timer = setTimeout(() => setDebouncedSearch(search.trim()), 250);
    return () => clearTimeout(timer);
  }, [search]);

  const appsView = useCatalogAppsQuery({ search: debouncedSearch || undefined });
  const apps = appsView.data ?? [];

  return (
    <FormSection
      title="Select Connector"
      description="Choose an integration connector from the catalog to configure credentials and endpoint settings."
      footer={
        <Button type="button" variant="outline" size="sm" onClick={onCancel}>
          Cancel
        </Button>
      }
    >
      <ApiProblemBanner problem={appsView.problem} onRetry={() => void appsView.refetch()} />
      <Input
        aria-label="Search connectors"
        value={search}
        onChange={(e) => setSearch(e.target.value)}
        placeholder="Search connectors by name, category, or authentication protocol..."
      />

      {appsView.isLoading ? (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {Array.from({ length: 6 }).map((_, idx) => (
            <Skeleton key={idx} className="h-24 w-full rounded-xl" />
          ))}
        </div>
      ) : apps.length === 0 ? (
        <div className="flex min-h-[200px] flex-col items-center justify-center rounded-xl border border-dashed border-border p-8 text-center">
          <LayoutGrid className="h-7 w-7 text-muted-foreground" />
          <h3 className="mt-3 text-sm font-semibold text-foreground">No Matching Connectors</h3>
          <p className="mt-1 max-w-sm text-xs text-muted-foreground">
            {search
              ? 'No connectors matched your search query. Try a different keyword or clear the search.'
              : 'No connectors are currently available in this tenant catalog.'}
          </p>
          {search ? (
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => {
                setSearch('');
                setDebouncedSearch('');
              }}
              className="mt-4"
            >
              Clear Search
            </Button>
          ) : null}
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {apps.map((app) => (
            <Button
              key={app.appId}
              type="button"
              variant="outline"
              onClick={() => onSelectApp(app)}
              className="h-auto flex-col items-start gap-1.5 rounded-xl p-4 text-left hover:border-primary hover:bg-accent/60"
            >
              <div className="flex w-full items-center justify-between gap-2">
                <span className="font-semibold text-foreground">{app.displayName}</span>
                <StatusBadge label={app.authType} tone={StatusTone.NEUTRAL} />
              </div>
              <span className="font-mono text-xs text-brand-ink">
                {app.category} · {app.runtimeArchitecture}
              </span>
              {app.description ? (
                <p className="line-clamp-2 text-xs text-muted-foreground whitespace-normal">
                  {app.description}
                </p>
              ) : null}
            </Button>
          ))}
        </div>
      )}
    </FormSection>
  );
}
