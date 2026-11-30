import { Button } from '@soopa/ui/components/ui/button';
import { FormSection } from '@soopa/ui/components/ui/form-section';
import { Input } from '@soopa/ui/components/ui/input';
import { Label } from '@soopa/ui/components/ui/label';
import { Skeleton } from '@soopa/ui/components/ui/skeleton';
import { AlertTriangle, Loader2 } from 'lucide-react';
import type React from 'react';
import { useMemo, useState } from 'react';
import { SubpageBreadcrumb } from '../../../components/ui/subpage-breadcrumb';
import { useToast } from '../../../hooks/use-toast';
import { useTradingPartnersQuery } from '../../trading_partners/api/tradingPartnerHooks';
import type { TradingPartner } from '../../trading_partners/types';
import {
  useCreatePartnerAccountMutation,
  usePartnerAccountsQuery,
  useUpdatePartnerAccountMutation,
} from '../api/partnerAccountsApi';
import type { PartnerAccountItem, PartnerAccountStatus } from '../types';

export interface AccountFormPageProps {
  readonly partnerId: string;
  readonly accountId?: string;
  readonly onBack: () => void;
}

export function AccountFormPage({ partnerId, accountId, onBack }: AccountFormPageProps) {
  const partnersQuery = useTradingPartnersQuery();
  const accountsQuery = usePartnerAccountsQuery(partnerId);

  const partner = useMemo(
    () => (partnersQuery.data ?? []).find((p) => p.id === partnerId) ?? null,
    [partnersQuery.data, partnerId],
  );

  const existingAccount = useMemo(
    () =>
      accountId
        ? ((accountsQuery.data ?? []).find(
            (a) => a.id === accountId && a.trading_partner_id === partnerId,
          ) ?? null)
        : null,
    [accountsQuery.data, accountId, partnerId],
  );

  const isLoading = partnersQuery.isLoading || (Boolean(accountId) && accountsQuery.isLoading);
  const loadError = partnersQuery.error ?? (accountId ? accountsQuery.error : null);

  if (isLoading) {
    return (
      <div className="flex w-full flex-col gap-6 pb-12">
        <SubpageBreadcrumb
          section="Accounts"
          title={accountId ? 'Edit Account' : 'Add Account'}
          onBack={onBack}
        />
        <Skeleton className="h-32 w-full rounded-md" />
      </div>
    );
  }

  if (loadError) {
    return (
      <div className="flex w-full flex-col gap-6 pb-12">
        <SubpageBreadcrumb
          section="Accounts"
          title={accountId ? 'Edit Account' : 'Add Account'}
          onBack={onBack}
        />
        <div role="alert" className="flex flex-col items-start gap-3">
          <div className="flex items-center gap-2 text-sm font-medium text-destructive">
            <AlertTriangle aria-hidden="true" className="h-4 w-4 shrink-0" />
            <span>{loadError instanceof Error ? loadError.message : 'Failed to load'}</span>
          </div>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => {
              void partnersQuery.refetch();
              void accountsQuery.refetch();
            }}
          >
            Retry
          </Button>
        </div>
      </div>
    );
  }

  if (!partner) {
    return null;
  }

  if (accountId && !existingAccount) {
    return (
      <div className="flex w-full flex-col gap-6 pb-12">
        <SubpageBreadcrumb section="Accounts" title="Edit Account" onBack={onBack} />
        <div className="space-y-3">
          <p className="text-sm font-medium text-foreground">Account not found</p>
          <Button type="button" variant="outline" size="sm" onClick={onBack}>
            Back
          </Button>
        </div>
      </div>
    );
  }

  return (
    <AccountFormContent
      key={existingAccount?.id ?? `new-account-${partner.id}`}
      partner={partner}
      account={existingAccount}
      onBack={onBack}
    />
  );
}

function AccountFormContent({
  partner,
  account,
  onBack,
}: {
  readonly partner: TradingPartner;
  readonly account: PartnerAccountItem | null;
  readonly onBack: () => void;
}) {
  const { toast } = useToast();
  const createAccount = useCreatePartnerAccountMutation();
  const updateAccount = useUpdatePartnerAccountMutation();

  const [name, setName] = useState(account?.name ?? '');
  const [accountId, setAccountId] = useState(account?.account_id ?? '');
  const [status, setStatus] = useState<PartnerAccountStatus>(account?.status ?? 'ACTIVE');

  const isEdit = account !== null;
  const isSubmitting = createAccount.isPending || updateAccount.isPending;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmedName = name.trim();
    const trimmedAccountId = accountId.trim();
    if (!trimmedName || !trimmedAccountId) {
      toast({ title: 'Account Name and Account ID are required', variant: 'destructive' });
      return;
    }

    try {
      if (account) {
        await updateAccount.mutateAsync({
          partnerAccountId: account.id,
          payload: {
            name: trimmedName,
            account_id: trimmedAccountId,
            status,
          },
        });
        toast({ title: `Updated "${trimmedName}"`, variant: 'success' });
      } else {
        await createAccount.mutateAsync({
          trading_partner_id: partner.id,
          name: trimmedName,
          account_id: trimmedAccountId,
          status,
        });
        toast({ title: `Created "${trimmedName}"`, variant: 'success' });
      }
      onBack();
    } catch (err) {
      toast({
        title: isEdit ? 'Update failed' : 'Create failed',
        description: err instanceof Error ? err.message : String(err),
        variant: 'destructive',
      });
    }
  };

  return (
    <div className="flex w-full flex-col gap-6 pb-12">
      <SubpageBreadcrumb
        section="Accounts"
        title={isEdit ? account.name : 'Add Account'}
        onBack={onBack}
        statusToggle={
          isEdit
            ? {
                checked: status === 'ACTIVE',
                disabled: isSubmitting,
                label: `Toggle status for ${account.name}`,
                onCheckedChange: (checked) => setStatus(checked ? 'ACTIVE' : 'INACTIVE'),
              }
            : undefined
        }
        actions={
          <div className="flex items-center gap-2">
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={onBack}
              disabled={isSubmitting}
            >
              Cancel
            </Button>
            <Button type="submit" form="partner-account-form" size="sm" disabled={isSubmitting}>
              {isSubmitting ? (
                <Loader2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5 animate-spin" />
              ) : null}
              {isEdit ? 'Save Changes' : 'Create Account'}
            </Button>
          </div>
        }
      />

      <form id="partner-account-form" onSubmit={(e) => void handleSubmit(e)} className="space-y-6">
        <FormSection title="Account Details">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="acct_name">Account Name *</Label>
              <Input
                id="acct_name"
                autoFocus={!isEdit}
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Blue Buffalo"
                disabled={isSubmitting}
                required
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="acct_id">Account ID *</Label>
              <Input
                id="acct_id"
                value={accountId}
                onChange={(e) => setAccountId(e.target.value)}
                placeholder="bluebuffalo"
                className="font-mono text-xs"
                disabled={isSubmitting}
                required
              />
            </div>
          </div>
        </FormSection>

        <div className="flex items-center justify-end gap-2.5 pt-6">
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={onBack}
            disabled={isSubmitting}
          >
            Cancel
          </Button>
          <Button type="submit" size="sm" disabled={isSubmitting}>
            {isSubmitting ? (
              <Loader2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5 animate-spin" />
            ) : null}
            {isEdit ? 'Save Changes' : 'Create Account'}
          </Button>
        </div>
      </form>
    </div>
  );
}
