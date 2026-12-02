import {
  useCreatePartnerAccountMutation,
  useUpdatePartnerAccountMutation,
} from '../api/partnerAccountsApi';
import type { PartnerAccountItem, PartnerAccountStatus } from '../types';

export interface PartnerAccountValidationResult {
  readonly ok: true;
  readonly name: string;
  readonly accountId: string;
}

export interface PartnerAccountValidationError {
  readonly ok: false;
  readonly error: string;
}

export function validatePartnerAccountInput(
  name: string,
  accountId: string,
): PartnerAccountValidationResult | PartnerAccountValidationError {
  const trimmedName = name.trim();
  const trimmedAccountId = accountId.trim();
  if (!trimmedName || !trimmedAccountId) {
    return { ok: false, error: 'Account Name and Account ID are required.' };
  }
  return { ok: true, name: trimmedName, accountId: trimmedAccountId };
}

export interface SavePartnerAccountParams {
  readonly tradingPartnerId: string;
  readonly account: PartnerAccountItem | null;
  readonly name: string;
  readonly accountId: string;
  readonly status: PartnerAccountStatus;
}

export function useSavePartnerAccount() {
  const createAccount = useCreatePartnerAccountMutation();
  const updateAccount = useUpdatePartnerAccountMutation();

  const saveAccount = async ({
    tradingPartnerId,
    account,
    name,
    accountId,
    status,
  }: SavePartnerAccountParams): Promise<PartnerAccountItem> => {
    if (account) {
      return updateAccount.mutateAsync({
        partnerAccountId: account.id,
        payload: { name, account_id: accountId, status },
      });
    }
    return createAccount.mutateAsync({
      trading_partner_id: tradingPartnerId,
      name,
      account_id: accountId,
      status,
    });
  };

  return {
    saveAccount,
    isPending: createAccount.isPending || updateAccount.isPending,
  };
}
