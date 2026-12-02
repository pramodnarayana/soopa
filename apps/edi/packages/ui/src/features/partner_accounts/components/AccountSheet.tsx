import { Button } from '@soopa/ui/components/ui/button';
import { Input } from '@soopa/ui/components/ui/input';
import { Label } from '@soopa/ui/components/ui/label';
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from '@soopa/ui/components/ui/sheet';
import { Loader2 } from 'lucide-react';
import type React from 'react';
import { useState } from 'react';
import { useToast } from '../../../hooks/use-toast';
import type { PartnerAccountItem } from '../types';
import { useSavePartnerAccount, validatePartnerAccountInput } from '../utils/partnerAccountForm';

export interface AccountSheetProps {
  readonly open: boolean;
  readonly onOpenChange: (open: boolean) => void;
  readonly tradingPartnerId: string;
  readonly partnerName?: string;
  readonly account?: PartnerAccountItem | null;
  readonly onSaved: (saved: PartnerAccountItem) => void;
}

export function AccountSheet({
  open,
  onOpenChange,
  tradingPartnerId,
  partnerName,
  account = null,
  onSaved,
}: AccountSheetProps) {
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="right" className="flex w-full flex-col gap-0 p-0 sm:max-w-md">
        {open ? (
          <AccountSheetBody
            key={account?.id ?? `new-account-${tradingPartnerId}`}
            tradingPartnerId={tradingPartnerId}
            partnerName={partnerName}
            account={account}
            onClose={() => onOpenChange(false)}
            onSaved={onSaved}
          />
        ) : null}
      </SheetContent>
    </Sheet>
  );
}

interface AccountSheetBodyProps {
  readonly tradingPartnerId: string;
  readonly partnerName?: string;
  readonly account: PartnerAccountItem | null;
  readonly onClose: () => void;
  readonly onSaved: (saved: PartnerAccountItem) => void;
}

function AccountSheetBody({
  tradingPartnerId,
  partnerName,
  account,
  onClose,
  onSaved,
}: AccountSheetBodyProps) {
  const { toast } = useToast();
  const { saveAccount, isPending: isSaving } = useSavePartnerAccount();

  const [name, setName] = useState(account?.name ?? '');
  const [accountCode, setAccountCode] = useState(account?.account_id ?? '');
  const [formError, setFormError] = useState<string | null>(null);

  const isEdit = account !== null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    e.stopPropagation();

    const validated = validatePartnerAccountInput(name, accountCode);
    if (!validated.ok) {
      setFormError(validated.error);
      return;
    }

    setFormError(null);
    try {
      const saved = await saveAccount({
        tradingPartnerId,
        account,
        name: validated.name,
        accountId: validated.accountId,
        status: account?.status ?? 'ACTIVE',
      });
      toast({
        title: isEdit ? `Updated account "${saved.name}"` : `Created account "${saved.name}"`,
        variant: 'success',
      });
      onSaved(saved);
      onClose();
    } catch (err) {
      setFormError(err instanceof Error ? err.message : 'Failed to save partner account.');
    }
  };

  return (
    <form onSubmit={(e) => void handleSubmit(e)} className="flex min-h-0 flex-1 flex-col">
      <SheetHeader className="border-b border-border px-6 py-4 pr-12 text-left">
        <SheetTitle>{isEdit ? `Edit "${account.name}"` : 'Create Partner Account'}</SheetTitle>
        <SheetDescription>
          {isEdit
            ? `Update the business account name or TMS account identifier for ${partnerName ?? 'this trading partner'}.`
            : `Add a business account under ${partnerName ?? 'this trading partner'} and select it immediately.`}
        </SheetDescription>
      </SheetHeader>

      <div className="flex-1 space-y-4 overflow-y-auto px-6 py-5">
        <div className="space-y-1.5">
          <Label htmlFor="sheet_acct_name">Account Name *</Label>
          <Input
            id="sheet_acct_name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="e.g. Walmart West DC"
            disabled={isSaving}
            autoFocus={!isEdit}
            required
          />
        </div>

        <div className="space-y-1.5">
          <Label htmlFor="sheet_acct_code">Account ID *</Label>
          <Input
            id="sheet_acct_code"
            value={accountCode}
            onChange={(e) => setAccountCode(e.target.value)}
            placeholder="e.g. WM-WEST-01"
            className="font-mono text-xs"
            disabled={isSaving}
            required
          />
          <p className="text-[11px] text-muted-foreground">
            Delivered in <span className="font-mono">metadata.account_id</span> on transformed
            inbound webhooks.
          </p>
        </div>

        {formError ? (
          <p role="alert" className="text-xs font-medium text-destructive">
            {formError}
          </p>
        ) : null}
      </div>

      <SheetFooter className="border-t border-border bg-muted/20 px-6 py-4">
        <Button type="button" variant="outline" size="sm" onClick={onClose} disabled={isSaving}>
          Cancel
        </Button>
        <Button type="submit" size="sm" disabled={isSaving}>
          {isSaving ? (
            <Loader2 aria-hidden="true" className="mr-1.5 h-3.5 w-3.5 animate-spin" />
          ) : null}
          {isEdit ? 'Save Account' : 'Create Account'}
        </Button>
      </SheetFooter>
    </form>
  );
}
