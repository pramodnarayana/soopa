export type EdiEnvelopeStandard = 'X12' | 'EDIFACT';
export type EdiUsageIndicator = 'P' | 'T';

export interface EdiEnvelopeItem {
  id: string;
  trading_partner_id: string;
  name: string;
  standard: EdiEnvelopeStandard;
  version: string;
  usage_indicator: EdiUsageIndicator;
  interchange_sender_qualifier: string;
  interchange_sender_id: string;
  interchange_receiver_qualifier: string;
  interchange_receiver_id: string;
  gs_sender_id?: string | null;
  gs_receiver_id?: string | null;
  syntax_identifier?: string | null;
  segment_terminator?: string | null;
  element_separator?: string | null;
  subelement_separator?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface CreateEdiEnvelopePayload {
  trading_partner_id: string;
  name: string;
  standard: EdiEnvelopeStandard;
  version?: string;
  usage_indicator?: EdiUsageIndicator;
  interchange_sender_qualifier?: string;
  interchange_sender_id: string;
  interchange_receiver_qualifier?: string;
  interchange_receiver_id: string;
  gs_sender_id?: string | null;
  gs_receiver_id?: string | null;
  syntax_identifier?: string | null;
  segment_terminator?: string | null;
  element_separator?: string | null;
  subelement_separator?: string | null;
}

export interface UpdateEdiEnvelopePayload {
  name?: string;
  standard?: EdiEnvelopeStandard;
  version?: string;
  usage_indicator?: EdiUsageIndicator;
  interchange_sender_qualifier?: string;
  interchange_sender_id?: string;
  interchange_receiver_qualifier?: string;
  interchange_receiver_id?: string;
  gs_sender_id?: string | null;
  gs_receiver_id?: string | null;
  syntax_identifier?: string | null;
  segment_terminator?: string | null;
  element_separator?: string | null;
  subelement_separator?: string | null;
}
