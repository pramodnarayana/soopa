import { AlertTriangle, Check, Copy, Loader2, RefreshCw, Trash2 } from 'lucide-react';
import type React from 'react';
import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { toast } from 'sonner';
import { useClipboardCopy } from '../../../components/observability/use-clipboard-copy';
import { Badge } from '../../../components/ui/badge';
import { Button } from '../../../components/ui/button';
import { ConfirmActionDialog } from '../../../components/ui/confirm-action-dialog';
import { FormSection } from '../../../components/ui/form-section';
import { Input } from '../../../components/ui/input';
import { Label } from '../../../components/ui/label';
import { PageHeader } from '../../../components/ui/page-header';
import { Skeleton } from '../../../components/ui/skeleton';
import { StatusSwitchCell } from '../../../components/ui/status-switch-cell';
import type { ApiTokenHookConfig } from '../api/apiTokenHooks';
import {
  useApiTokenScopesQuery,
  useCreateApiTokenMutation,
  useDeleteApiTokenMutation,
  useUpdateApiTokenMutation,
} from '../api/apiTokenHooks';
import { extractTokenSecretSegment, formatRelativeUtc } from '../apiTokenFilters';
import {
  areScopeListsEqual,
  buildAvailablePresets,
  groupGrantableScopes,
  normalizeScopeSelection,
  resolveDefaultScopesForCatalog,
} from '../apiTokenScopes';
import type { ApiToken, ApiTokenCreated, ApiTokenScopeOption } from '../types';

function CopyableReadOnlyField({
  label,
  value,
}: {
  readonly label: string;
  readonly value: string;
}) {
  const inputId = useId();
  const { copied, copyText } = useClipboardCopy(2_000);

  const handleCopy = async () => {
    const ok = await copyText(value);
    if (ok) {
      toast.success(`${label} copied`);
    } else {
      toast.error(`Failed to copy ${label}`);
    }
  };

  return (
    <div className="space-y-1.5">
      <Label htmlFor={inputId} className="text-xs font-medium">
        {label}
      </Label>
      <div className="flex items-center gap-2">
        <Input
          id={inputId}
          value={value}
          readOnly
          type="text"
          className="h-9 bg-muted/40 font-mono text-xs text-foreground"
        />
        <Button
          type="button"
          variant="outline"
          size="icon"
          className="h-9 w-9 shrink-0 text-muted-foreground hover:text-foreground"
          onClick={() => void handleCopy()}
          aria-label={`Copy ${label}`}
          title={`Copy ${label}`}
        >
          {copied ? (
            <Check aria-hidden="true" className="h-3.5 w-3.5 text-[var(--status-healthy-fg)]" />
          ) : (
            <Copy aria-hidden="true" className="h-3.5 w-3.5" />
          )}
        </Button>
      </div>
    </div>
  );
}

function TokenScopesSelector({
  scopeOptions,
  isLoading,
  errorMessage,
  onRetry,
  selectedScopes,
  onChange,
  disabled,
}: {
  readonly scopeOptions: readonly ApiTokenScopeOption[];
  readonly isLoading: boolean;
  readonly errorMessage: string | null;
  readonly onRetry: () => void;
  readonly selectedScopes: readonly string[];
  readonly onChange: (nextScopes: string[]) => void;
  readonly disabled?: boolean;
}) {
  const groups = useMemo(() => groupGrantableScopes(scopeOptions), [scopeOptions]);
  const presets = useMemo(() => buildAvailablePresets(scopeOptions), [scopeOptions]);
  const grantableCodeSet = useMemo(
    () => new Set(scopeOptions.map((option) => option.code)),
    [scopeOptions],
  );
  const selectedSet = new Set(selectedScopes);
  const ungrantableSelected = selectedScopes.filter(
    (code) => scopeOptions.length > 0 && !grantableCodeSet.has(code),
  );

  const toggleScope = (code: string) => {
    const next = new Set(selectedSet);
    if (next.has(code)) next.delete(code);
    else next.add(code);
    onChange(normalizeScopeSelection([...next]));
  };

  if (isLoading) {
    return (
      <div className="space-y-3" aria-busy="true" aria-label="Loading available capability scopes">
        <div className="flex items-center gap-2">
          <Skeleton className="h-7 w-32" />
          <Skeleton className="h-7 w-28" />
        </div>
        <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
          <Skeleton className="h-16 w-full" />
          <Skeleton className="h-16 w-full" />
          <Skeleton className="h-16 w-full" />
          <Skeleton className="h-16 w-full" />
        </div>
      </div>
    );
  }

  if (errorMessage) {
    return (
      <div
        role="alert"
        className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-destructive/30 bg-destructive/10 px-3.5 py-2.5 text-xs text-destructive"
      >
        <span>Failed to load grantable capability scopes: {errorMessage}</span>
        <Button type="button" variant="outline" size="sm" className="h-7 text-xs" onClick={onRetry}>
          <RefreshCw aria-hidden="true" className="mr-1.5 h-3 w-3" />
          Retry
        </Button>
      </div>
    );
  }

  if (groups.length === 0) {
    return (
      <div className="rounded-md border border-border bg-muted/30 px-3.5 py-3 text-xs text-muted-foreground">
        No machine capability scopes are currently grantable for this workspace with your role and
        active application subscriptions.
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5">
          {presets.map((preset) => {
            const isActive = areScopeListsEqual(selectedScopes, preset.scopes);
            return (
              <Button
                key={preset.id}
                type="button"
                size="sm"
                variant={isActive ? 'default' : 'outline'}
                disabled={disabled}
                aria-pressed={isActive}
                onClick={() => onChange(normalizeScopeSelection(preset.scopes))}
                className="h-7 text-xs"
              >
                {preset.label}
              </Button>
            );
          })}
        </div>
        <div className="flex items-center gap-2">
          <span className="font-mono text-[11px] text-muted-foreground tabular-nums">
            {selectedScopes.length} selected
          </span>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            disabled={disabled || selectedScopes.length === 0}
            onClick={() => onChange([])}
            className="h-7 px-2 text-xs text-muted-foreground hover:text-foreground"
          >
            Clear
          </Button>
        </div>
      </div>

      {ungrantableSelected.length > 0 ? (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] px-3 py-2 text-xs text-[var(--status-warning-fg)]"
        >
          <span>
            This token currently holds scopes outside your grantable catalog (
            <code className="font-mono">{ungrantableSelected.join(', ')}</code>). Remove them before
            saving.
          </span>
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={disabled}
            className="h-7 text-xs"
            onClick={() =>
              onChange(
                normalizeScopeSelection(
                  selectedScopes.filter((code) => grantableCodeSet.has(code)),
                ),
              )
            }
          >
            Remove unavailable scopes
          </Button>
        </div>
      ) : null}

      <div className="space-y-4">
        {groups.map((group) => (
          <fieldset
            key={group.id}
            className="space-y-2 rounded-lg border border-border bg-muted/20 p-3.5"
          >
            <legend className="px-1 text-xs font-semibold text-foreground">{group.label}</legend>
            <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
              {group.scopes.map((scope) => {
                const checked = selectedSet.has(scope.code);
                return (
                  <label
                    key={scope.code}
                    className={`flex cursor-pointer items-start gap-2.5 rounded-md border px-3 py-2 text-left transition-colors ${
                      checked
                        ? 'border-foreground/30 bg-background'
                        : 'border-border/60 bg-background/50 hover:bg-background'
                    } ${disabled ? 'cursor-not-allowed opacity-60' : ''}`}
                  >
                    <input
                      type="checkbox"
                      checked={checked}
                      disabled={disabled}
                      onChange={() => toggleScope(scope.code)}
                      className="mt-0.5 h-3.5 w-3.5 rounded border-border accent-primary"
                    />
                    <div className="min-w-0 space-y-0.5">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="text-xs font-medium text-foreground">
                          {scope.display_name}
                        </span>
                        <code className="rounded bg-muted px-1 py-0.5 font-mono text-[10px] text-muted-foreground">
                          {scope.code}
                        </code>
                        {scope.is_sensitive ? (
                          <Badge
                            variant="outline"
                            className="border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] px-1 py-0 text-[10px] font-normal text-[var(--status-warning-fg)]"
                          >
                            Sensitive
                          </Badge>
                        ) : null}
                      </div>
                      <p className="text-[11px] text-muted-foreground">{scope.description}</p>
                    </div>
                  </label>
                );
              })}
            </div>
          </fieldset>
        ))}
      </div>
    </div>
  );
}

// ─── Create API Token Full-Page View ─────────────────────────────────────────

export interface CreateApiTokenViewProps {
  readonly config: ApiTokenHookConfig;
  readonly onBack: () => void;
  readonly onCreated: (created: ApiTokenCreated) => void;
}

export function CreateApiTokenView({ config, onBack, onCreated }: CreateApiTokenViewProps) {
  const [name, setName] = useState('');
  const [scopes, setScopes] = useState<string[]>([]);
  const hasUserEditedScopesRef = useRef(false);
  const [problemMessage, setProblemMessage] = useState<string | null>(null);
  const scopesQuery = useApiTokenScopesQuery(config);
  const createMutation = useCreateApiTokenMutation(config);

  const scopeOptions = scopesQuery.data ?? [];

  useEffect(() => {
    if (!hasUserEditedScopesRef.current && scopeOptions.length > 0 && scopes.length === 0) {
      setScopes(resolveDefaultScopesForCatalog(scopeOptions));
    }
  }, [scopeOptions, scopes.length]);

  const handleScopesChange = (nextScopes: string[]) => {
    hasUserEditedScopesRef.current = true;
    setScopes(nextScopes);
  };

  const canSubmit =
    name.trim().length > 0 &&
    scopes.length > 0 &&
    !scopesQuery.isLoading &&
    !createMutation.isPending;

  const handleSubmit = async (e: React.FormEvent<HTMLFormElement>): Promise<void> => {
    e.preventDefault();
    const trimmed = name.trim();
    if (!trimmed) {
      setProblemMessage('Token name is required.');
      return;
    }
    if (scopes.length === 0) {
      setProblemMessage('Select at least one capability scope for this token.');
      return;
    }

    setProblemMessage(null);
    const result = await createMutation.mutateAsync({ name: trimmed, scopes });
    if (!result.ok) {
      setProblemMessage(result.error.message);
      return;
    }

    onCreated(result.value);
  };

  return (
    <div className="flex w-full flex-col gap-6 pb-12">
      <PageHeader
        title="Generate API Token"
        backButton={{ label: 'API Tokens', onClick: onBack }}
        actions={
          <div className="flex items-center gap-2">
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={createMutation.isPending}
              onClick={onBack}
            >
              Cancel
            </Button>
            <Button type="submit" form="create-api-token-form" size="sm" disabled={!canSubmit}>
              {createMutation.isPending ? (
                <Loader2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5 animate-spin" />
              ) : null}
              Generate Token
            </Button>
          </div>
        }
      />

      <form
        id="create-api-token-form"
        noValidate
        onSubmit={(e) => void handleSubmit(e)}
        className="space-y-6"
      >
        <FormSection
          title="Token Details"
          description="Create programmatic credentials for authenticating automated requests to your workspace."
        >
          <div className="max-w-lg space-y-1.5">
            <Label htmlFor="create-token-name" className="text-xs font-medium">
              Token Name *
            </Label>
            <Input
              id="create-token-name"
              autoFocus
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g. ERP Production Sync"
              disabled={createMutation.isPending}
              required
              className="h-9 text-sm"
            />
          </div>
        </FormSection>

        <FormSection
          title="Capability Scopes"
          description="Grant only the least-privilege API scopes required by this integration. Administrative IAM permissions are never granted to machine tokens."
          footer={
            <>
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={createMutation.isPending}
                onClick={onBack}
              >
                Cancel
              </Button>
              <Button type="submit" size="sm" disabled={!canSubmit}>
                {createMutation.isPending ? (
                  <Loader2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5 animate-spin" />
                ) : null}
                Generate Token
              </Button>
            </>
          }
        >
          <TokenScopesSelector
            scopeOptions={scopeOptions}
            isLoading={scopesQuery.isLoading}
            errorMessage={scopesQuery.error?.message ?? null}
            onRetry={() => void scopesQuery.refetch()}
            selectedScopes={scopes}
            onChange={handleScopesChange}
            disabled={createMutation.isPending}
          />

          {problemMessage ? (
            <div
              role="alert"
              className="rounded-md border border-destructive/30 bg-destructive/10 px-3 py-2 text-xs text-destructive"
            >
              {problemMessage}
            </div>
          ) : null}
        </FormSection>
      </form>
    </div>
  );
}

// ─── One-Time Token Credentials Full-Page View ───────────────────────────────

export interface TokenCredentialsViewProps {
  readonly token: ApiTokenCreated;
  readonly onDone: () => void;
}

export function TokenCredentialsView({ token, onDone }: TokenCredentialsViewProps) {
  const secretSegment = extractTokenSecretSegment(token.token);
  const authHeaderValue = `Authorization: Bearer ${token.token}`;
  const { copied: headerCopied, copyText: copyHeader } = useClipboardCopy(2_000);

  const handleCopyHeader = async () => {
    const ok = await copyHeader(authHeaderValue);
    if (ok) {
      toast.success('Authorization header copied');
    } else {
      toast.error('Failed to copy Authorization header');
    }
  };

  return (
    <div className="flex w-full flex-col gap-6 pb-12">
      <PageHeader
        title="Token Generated"
        description={token.name}
        backButton={{ label: 'API Tokens', onClick: onDone }}
        actions={
          <Button type="button" size="sm" onClick={onDone}>
            Done — Back to API Tokens
          </Button>
        }
      />

      <FormSection
        title="One-Time Credentials"
        description="Copy your client secret now. For your security, it will never be displayed again."
        footer={
          <Button type="button" size="sm" onClick={onDone}>
            Done — I have saved my secret
          </Button>
        }
      >
        <div
          role="alert"
          className="flex items-start gap-2.5 rounded-lg border border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] p-3.5 text-xs text-[var(--status-warning-fg)]"
        >
          <AlertTriangle aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" />
          <div className="space-y-0.5">
            <p className="font-semibold">Store this secret securely</p>
            <p className="opacity-90">
              If you lose this secret, you will need to generate a new token. Raw secrets are never
              stored on the server.
            </p>
          </div>
        </div>

        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <CopyableReadOnlyField label="Client ID" value={token.client_id} />
          <CopyableReadOnlyField label="Client Secret" value={secretSegment} />
        </div>

        <CopyableReadOnlyField label="Combined Bearer Token" value={token.token} />

        {(token.scopes ?? []).length > 0 ? (
          <div className="space-y-1.5">
            <p className="text-xs font-medium text-foreground">Granted Capability Scopes</p>
            <div className="flex flex-wrap gap-1.5">
              {token.scopes.map((scope) => (
                <Badge key={scope} variant="outline" className="font-mono text-[11px] font-normal">
                  {scope}
                </Badge>
              ))}
            </div>
          </div>
        ) : null}

        <div className="space-y-2 rounded-lg border border-border bg-muted/40 p-4 text-xs">
          <div className="flex items-center justify-between gap-2">
            <p className="font-medium text-foreground">How to authenticate</p>
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="h-7 text-xs"
              onClick={() => void handleCopyHeader()}
            >
              {headerCopied ? (
                <Check
                  aria-hidden="true"
                  className="mr-1.5 h-3.5 w-3.5 text-[var(--status-healthy-fg)]"
                />
              ) : (
                <Copy aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
              )}
              Copy Header
            </Button>
          </div>
          <p className="text-muted-foreground">
            Include the Combined Bearer Token in your HTTP requests using the{' '}
            <code className="rounded bg-muted px-1 py-0.5 font-mono text-[11px] text-foreground">
              Authorization
            </code>{' '}
            header:
          </p>
          <pre className="overflow-x-auto rounded-md border border-border bg-background px-3 py-2 font-mono text-[11px] text-foreground">
            {authHeaderValue}
          </pre>
        </div>
      </FormSection>
    </div>
  );
}

// ─── Edit API Token Full-Page View ───────────────────────────────────────────

export interface EditApiTokenViewProps {
  readonly config: ApiTokenHookConfig;
  readonly token: ApiToken;
  readonly onBack: () => void;
}

export function EditApiTokenView({ config, token, onBack }: EditApiTokenViewProps) {
  const [name, setName] = useState(token.name);
  const [scopes, setScopes] = useState<string[]>(() => normalizeScopeSelection(token.scopes ?? []));
  const [problemMessage, setProblemMessage] = useState<string | null>(null);
  const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false);

  const scopesQuery = useApiTokenScopesQuery(config);
  const saveMutation = useUpdateApiTokenMutation(config);
  const statusMutation = useUpdateApiTokenMutation(config);
  const scopeOptions = scopesQuery.data ?? [];

  const nameChanged = name.trim().length > 0 && name.trim() !== token.name;
  const scopesChanged = !areScopeListsEqual(scopes, token.scopes ?? []);
  const isDirty = (nameChanged || scopesChanged) && name.trim().length > 0 && scopes.length > 0;
  const created = formatRelativeUtc(token.created_at);
  const lastUsed = formatRelativeUtc(token.last_used_at);

  const handleToggleActive = (nextActive: boolean) => {
    statusMutation.mutate(
      { id: token.id, data: { active: nextActive } },
      {
        onSuccess: (result) => {
          if (!result.ok) {
            toast.error(`Failed to update "${token.name}": ${result.error.message}`);
          }
        },
        onError: () => {
          toast.error(`Failed to update "${token.name}"`);
        },
      },
    );
  };

  const handleSubmit = async (e: React.FormEvent<HTMLFormElement>): Promise<void> => {
    e.preventDefault();
    const trimmed = name.trim();
    if (!trimmed) {
      setProblemMessage('Token name is required.');
      return;
    }
    if (scopes.length === 0) {
      setProblemMessage('Select at least one capability scope for this token.');
      return;
    }

    setProblemMessage(null);
    const patch: { name?: string; scopes?: string[] } = {};
    if (trimmed !== token.name) patch.name = trimmed;
    if (scopesChanged) patch.scopes = normalizeScopeSelection(scopes);

    const result = await saveMutation.mutateAsync({ id: token.id, data: patch });
    if (!result.ok) {
      setProblemMessage(result.error.message);
      return;
    }
    setName(trimmed);
    toast.success(`Updated token "${trimmed}"`);
  };

  return (
    <div className="flex w-full flex-col gap-6 pb-12">
      <PageHeader
        title={token.name}
        description={<span className="font-mono text-xs">Client ID · {token.client_id}</span>}
        backButton={{ label: 'API Tokens', onClick: onBack }}
        actions={
          <div className="rounded-full border border-border bg-card px-3 py-1">
            <StatusSwitchCell
              checked={token.active}
              disabled={statusMutation.isPending}
              label={`Toggle active status for ${token.name}`}
              onToggle={handleToggleActive}
            />
          </div>
        }
      />

      <form
        id="edit-api-token-form"
        noValidate
        onSubmit={(e) => void handleSubmit(e)}
        className="space-y-6"
      >
        <FormSection
          title="Token Details"
          description="Update the display name for this token. Its Client ID and secret cannot be changed after generation."
        >
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="edit-token-name" className="text-xs font-medium">
                Token Name *
              </Label>
              <Input
                id="edit-token-name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                disabled={saveMutation.isPending}
                required
                className="h-9 text-sm"
              />
            </div>

            <CopyableReadOnlyField label="Client ID" value={token.client_id} />
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div className="rounded-md border border-border bg-muted/30 px-3.5 py-2.5">
              <p className="text-[11px] font-medium text-muted-foreground">Created</p>
              <p
                className="mt-0.5 text-xs font-medium text-foreground tabular-nums"
                title={created.exactUtc}
              >
                {created.label}
                {created.exactUtc ? (
                  <span className="ml-2 font-mono text-[11px] font-normal text-muted-foreground">
                    ({created.exactUtc})
                  </span>
                ) : null}
              </p>
            </div>
            <div className="rounded-md border border-border bg-muted/30 px-3.5 py-2.5">
              <p className="text-[11px] font-medium text-muted-foreground">Last Used</p>
              <p
                className="mt-0.5 text-xs font-medium text-foreground tabular-nums"
                title={lastUsed.exactUtc}
              >
                {lastUsed.label}
                {lastUsed.exactUtc ? (
                  <span className="ml-2 font-mono text-[11px] font-normal text-muted-foreground">
                    ({lastUsed.exactUtc})
                  </span>
                ) : null}
              </p>
            </div>
          </div>
        </FormSection>

        <FormSection
          title="Capability Scopes"
          description="Control which machine API capabilities this token can invoke. Changes take effect immediately on the next request."
          footer={
            <Button type="submit" size="sm" disabled={!isDirty || saveMutation.isPending}>
              {saveMutation.isPending ? (
                <Loader2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5 animate-spin" />
              ) : null}
              Save Changes
            </Button>
          }
        >
          <TokenScopesSelector
            scopeOptions={scopeOptions}
            isLoading={scopesQuery.isLoading}
            errorMessage={scopesQuery.error?.message ?? null}
            onRetry={() => void scopesQuery.refetch()}
            selectedScopes={scopes}
            onChange={setScopes}
            disabled={saveMutation.isPending}
          />

          {problemMessage ? (
            <div
              role="alert"
              className="rounded-md border border-destructive/30 bg-destructive/10 px-3 py-2 text-xs text-destructive"
            >
              {problemMessage}
            </div>
          ) : null}
        </FormSection>
      </form>

      <FormSection title="Danger Zone">
        <div className="flex flex-wrap items-center justify-between gap-4 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3.5">
          <div>
            <p className="text-sm font-medium text-foreground">Delete API Token</p>
            <p className="text-xs text-muted-foreground">
              Permanently revokes this credential. Any integrations using it will fail immediately.
            </p>
          </div>
          <Button
            type="button"
            variant="destructive"
            size="sm"
            onClick={() => setConfirmDeleteOpen(true)}
          >
            <Trash2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
            Delete Token
          </Button>
        </div>
      </FormSection>

      {confirmDeleteOpen ? (
        <DeleteTokenDialog
          config={config}
          token={token}
          onClose={() => setConfirmDeleteOpen(false)}
          onDeleted={onBack}
        />
      ) : null}
    </div>
  );
}

// ─── Destructive Delete Confirmation Dialog ──────────────────────────────────

export interface DeleteTokenDialogProps {
  readonly config: ApiTokenHookConfig;
  readonly token: ApiToken;
  readonly onClose: () => void;
  readonly onDeleted?: () => void;
}

export function DeleteTokenDialog({ config, token, onClose, onDeleted }: DeleteTokenDialogProps) {
  const [problemMessage, setProblemMessage] = useState<string | null>(null);
  const deleteMutation = useDeleteApiTokenMutation(config);

  const handleConfirm = async (): Promise<void> => {
    setProblemMessage(null);
    const result = await deleteMutation.mutateAsync(token.id);
    if (!result.ok) {
      setProblemMessage(result.error.message);
      return;
    }
    toast.success(`Deleted "${token.name}"`);
    onClose();
    onDeleted?.();
  };

  return (
    <ConfirmActionDialog
      open={true}
      onOpenChange={(next) => {
        if (!next) onClose();
      }}
      title="Delete API Token"
      description={
        <>
          Are you sure you want to permanently revoke{' '}
          <strong className="text-foreground">{token.name}</strong>? Any integrations using this
          credential will fail immediately.
        </>
      }
      confirmLabel="Delete Token"
      isPending={deleteMutation.isPending}
      errorMessage={problemMessage}
      onConfirm={() => void handleConfirm()}
    >
      <div className="rounded-md border border-border bg-muted/40 px-3 py-2 font-mono text-xs text-muted-foreground">
        Client ID: <span className="text-foreground">{token.client_id}</span>
      </div>
    </ConfirmActionDialog>
  );
}
