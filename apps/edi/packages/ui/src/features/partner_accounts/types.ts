export type PartnerAccountStatus = 'ACTIVE' | 'INACTIVE';

export interface PartnerAccountItem {
  readonly id: string;
  readonly tenant_id: string;
  readonly trading_partner_id: string;
  readonly account_id: string;
  readonly name: string;
  readonly status: PartnerAccountStatus;
  readonly created_at?: string | null;
  readonly updated_at?: string | null;
}

export interface CreatePartnerAccountPayload {
  readonly trading_partner_id: string;
  readonly account_id: string;
  readonly name: string;
  readonly status?: PartnerAccountStatus;
}

export interface UpdatePartnerAccountPayload {
  readonly account_id?: string;
  readonly name?: string;
  readonly status?: PartnerAccountStatus;
}
