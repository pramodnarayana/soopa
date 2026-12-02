import { Button } from '@soopa/ui/components/ui/button';
import { Label } from '@soopa/ui/components/ui/label';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@soopa/ui/components/ui/select';
import { Plus } from 'lucide-react';
import { useState } from 'react';
import { AccountSheet } from '../../partner_accounts/components/AccountSheet';
import type { PartnerAccountItem } from '../../partner_accounts/types';

const CREATE_ACCOUNT_SENTINEL = '__CREATE_NEW_ACCOUNT__';

export interface PartnerAccountSelectFieldProps {
  readonly id: string;
  readonly label?: string;
  readonly tradingPartnerId: string;
  readonly partnerName?: string;
  readonly accounts: readonly PartnerAccountItem[];
  readonly value: string;
  readonly onValueChange: (nextValue: string) => void;
  readonly allowAllAccounts?: boolean;
  readonly allAccountsValue: string;
  readonly allAccountsLabel?: string;
  readonly placeholder?: string;
  readonly triggerClassName?: string;
  readonly disabled?: boolean;
}

export function PartnerAccountSelectField({
  id,
  label = 'Account',
  tradingPartnerId,
  partnerName,
  accounts,
  value,
  onValueChange,
  allowAllAccounts = true,
  allAccountsValue,
  allAccountsLabel = 'All accounts',
  placeholder = 'Select an account or create new…',
  triggerClassName,
  disabled = false,
}: PartnerAccountSelectFieldProps) {
  const [sheetOpen, setSheetOpen] = useState(false);

  const handleSelectChange = (next: string) => {
    if (next === CREATE_ACCOUNT_SENTINEL) {
      setSheetOpen(true);
      return;
    }
    onValueChange(next);
  };

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between gap-2">
        <Label htmlFor={id}>{label}</Label>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="h-6 px-2 text-xs text-muted-foreground hover:text-foreground"
          disabled={disabled}
          onClick={() => setSheetOpen(true)}
        >
          <Plus aria-hidden="true" className="mr-1 h-3 w-3" />
          New Account
        </Button>
      </div>

      <Select value={value} onValueChange={handleSelectChange} disabled={disabled}>
        <SelectTrigger id={id} className={triggerClassName}>
          <SelectValue placeholder={placeholder} />
        </SelectTrigger>
        <SelectContent>
          {allowAllAccounts ? (
            <SelectItem value={allAccountsValue}>{allAccountsLabel}</SelectItem>
          ) : null}
          {accounts.map((acct) => (
            <SelectItem key={acct.id} value={acct.id}>
              {acct.name} ({acct.account_id})
            </SelectItem>
          ))}
          <SelectItem value={CREATE_ACCOUNT_SENTINEL} className="font-medium text-primary">
            <span className="inline-flex items-center gap-1.5">
              <Plus aria-hidden="true" className="h-3.5 w-3.5" />
              Create new account…
            </span>
          </SelectItem>
        </SelectContent>
      </Select>

      <AccountSheet
        open={sheetOpen}
        onOpenChange={setSheetOpen}
        tradingPartnerId={tradingPartnerId}
        partnerName={partnerName}
        onSaved={(saved) => onValueChange(saved.id)}
      />
    </div>
  );
}
