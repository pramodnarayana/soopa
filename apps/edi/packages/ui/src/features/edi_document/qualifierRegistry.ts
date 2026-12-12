import type { EdiDocumentStandard } from './types';

type CodeTable = Readonly<Record<string, string>>;

/** Canonical X12 standard element-level code tables keyed by X12 element ref (e.g., F98). */
const X12_ELEMENT_CODES: Readonly<Record<string, CodeTable>> = {
  // Entity Identifier Code (N101, NM101)
  F98: {
    BT: 'Bill-To Party',
    BY: 'Buying Party (Purchaser)',
    CA: 'Carrier',
    CN: 'Consignee',
    CO: 'Corporate Office',
    DA: 'Delivery Address',
    DE: 'Depositor',
    DP: 'Party to Receive Test Results',
    EM: 'Electronic Mail',
    FR: 'Message From',
    OB: 'Ordered By',
    OW: 'Owner',
    PA: 'Party to Receive Inspection Report',
    PE: 'Payee',
    PF: 'Party to Receive Freight Bill',
    PL: 'Party to Receive Purchase Order',
    PR: 'Payer',
    RE: 'Party to Receive Commercial Invoice Remittance',
    RI: 'Remit To',
    RT: 'Returned To',
    SE: 'Selling Party',
    SF: 'Ship From',
    SH: 'Shipper',
    SO: 'Sold To',
    ST: 'Ship To',
    SU: 'Supplier / Manufacturer',
    TO: 'Message To',
    VN: 'Vendor',
    WH: 'Warehouse',
  },
  // Stop Reason Code (S502)
  F163: {
    CL: 'Complete Load',
    CU: 'Complete Unload',
    LD: 'Load',
    PA: 'Partial Load',
    PL: 'Part Load',
    PU: 'Partial Unload',
    UL: 'Unload',
  },
  // Transaction Set Purpose Code (B2A01, BEG01, BSN01, BHT02)
  F353: {
    '00': 'Original',
    '01': 'Cancellation',
    '02': 'Add',
    '03': 'Delete',
    '04': 'Change',
    '05': 'Replace',
    '06': 'Confirmation',
    '07': 'Duplicate',
    '11': 'Response',
    '18': 'Reissue',
    '22': 'Information Copy',
  },
  // Application Type (B2A02)
  F346: {
    LT: 'Load Tender',
    PC: 'Primary Carrier',
    RC: 'Response to Request',
  },
  // Shipment Method of Payment (B206 / FOB01)
  F146: {
    CC: 'Collect',
    DF: 'Defined by Buyer & Seller',
    MX: 'Mixed',
    PB: 'Customer Pickup / Backhaul',
    PO: 'Prepaid Only',
    PP: 'Prepaid (by Seller)',
    TP: 'Third Party Pay',
  },
  // Weight Qualifier / Unit (S504, AT802, L302)
  F188: {
    E: 'Metric Ton',
    K: 'Kilograms',
    L: 'Pounds',
    S: 'Short Ton',
  },
  // Weight Qualifier (L302 / AT801)
  F187: {
    B: 'Billed Weight',
    E: 'Estimated Net Weight',
    G: 'Gross Weight',
    N: 'Actual Net Weight',
  },
  // Date/Time Qualifier (G6201, DTM01)
  F374: {
    '002': 'Delivery Requested',
    '010': 'Requested Ship Date',
    '011': 'Shipped',
    '017': 'Estimated Delivery',
    '037': 'Ship Not Before',
    '038': 'Ship Not Later',
    '064': 'Must Respond By',
    '068': 'Requested Delivery Date',
    '069': 'Scheduled Pick-Up Date',
    '097': 'Transaction Creation',
    '10': 'Requested Ship Date',
    '11': 'Shipped',
    '17': 'Estimated Delivery',
    '2': 'Delivery Requested',
    '37': 'Ship Not Before',
    '38': 'Ship Not Later',
    '53': 'Deliver Not Before Date',
    '54': 'Deliver Not Later Date',
    '64': 'Must Respond By',
    '68': 'Requested Delivery Date',
    '69': 'Scheduled Pick-Up Date',
    '70': 'Scheduled Delivery Date',
    BB: 'Transaction Control Date',
    EP: 'Earliest Pickup Date',
    LP: 'Latest Pickup Date',
  },
  // Reference Identification Qualifier (N901, L1102, REF01)
  F128: {
    AAO: 'Carrier Assigned ID',
    BM: 'Bill of Lading Number',
    CN: 'Carrier PRO Number',
    CO: 'Customer Order Number',
    CR: 'Customer Reference Number',
    CUS: 'Customer Number',
    DO: 'Delivery Order Number',
    EMM: 'Equipment Number / Trailer',
    F9: 'Freight Payor Reference',
    IV: 'Invoice Number',
    MB: 'Master Bill of Lading',
    MBX: 'Mailbox / Email Address',
    ON: 'Dealer Order Number',
    PO: 'Purchase Order Number',
    QN: 'Stop Sequence Reference',
    SI: 'Shipper Identifying Number',
    TN: 'Transaction Reference Number',
    ZZ: 'Mutually Defined',
  },
  // Communication Number Qualifier (G6103, PER03/05)
  F365: {
    EM: 'Email',
    FX: 'Fax',
    TE: 'Telephone',
  },
  // Contact Function Code (G6101, PER01)
  F366: {
    AA: 'Authorized Representative',
    CN: 'General Contact',
    IC: 'Information Contact',
    OC: 'Order Contact',
    SC: 'Schedule Contact',
    SH: 'Shipper Contact',
  },
  // Unit of Measure / Packaging Code (S506, PO103, LAD01)
  F355: {
    BX: 'Box',
    CA: 'Case',
    CAS: 'Cases',
    CS: 'Case',
    CT: 'Carton',
    DZ: 'Dozen',
    EA: 'Each',
    KG: 'Kilogram',
    LB: 'Pound',
    PC: 'Piece',
    PL: 'Pallet',
    PLT: 'Pallet',
    UN: 'Unit',
    UNT: 'Units',
  },
  // Functional Group Acknowledge Code (AK901, IK501, AK501)
  F715: {
    A: 'Accepted',
    E: 'Accepted with Errors',
    M: 'Rejected (Message Auth Failed)',
    P: 'Partially Accepted',
    R: 'Rejected',
    W: 'Rejected (Assurance Failed)',
    X: 'Rejected (Content Error)',
  },
  F717: {
    A: 'Accepted',
    E: 'Accepted with Errors',
    R: 'Rejected',
  },
  // Interchange Usage Indicator (ISA15)
  FI14: {
    I: 'Information',
    P: 'Production',
    T: 'Test',
  },
  // Identification Code Qualifier (N103)
  F66: {
    '1': 'D-U-N-S Number',
    '9': 'D-U-N-S+4',
    '91': 'Assigned by Seller',
    '92': 'Assigned by Buyer',
    FA: 'Facility Identification',
    ZZ: 'Mutually Defined',
  },
};

const X12_SEGMENT_KEY_OVERRIDES: Readonly<Record<string, CodeTable>> = {
  B206: X12_ELEMENT_CODES.F146,
  B208: X12_ELEMENT_CODES.F146,
  B2A01: X12_ELEMENT_CODES.F353,
  B2A02: X12_ELEMENT_CODES.F346,
  G6201: X12_ELEMENT_CODES.F374,
  G6203: {
    '1': 'Pickup Requested',
    I: 'Scheduled Arrival',
    K: 'Scheduled Pickup',
    U: 'Scheduled Delivery',
    W: 'Transaction Control',
    Z: 'Mutually Defined',
    EP: 'Earliest Pickup',
    LP: 'Latest Pickup',
  },
  G6205: {
    CT: 'Central Time',
    ET: 'Eastern Time',
    LT: 'Local Time',
    MT: 'Mountain Time',
    PT: 'Pacific Time',
    UT: 'UTC',
  },
  S502: X12_ELEMENT_CODES.F163,
  S504: X12_ELEMENT_CODES.F188,
  S506: X12_ELEMENT_CODES.F355,
  N101: X12_ELEMENT_CODES.F98,
  N103: X12_ELEMENT_CODES.F66,
  N901: X12_ELEMENT_CODES.F128,
  L1102: X12_ELEMENT_CODES.F128,
  REF01: X12_ELEMENT_CODES.F128,
  LAD01: X12_ELEMENT_CODES.F355,
  AT801: X12_ELEMENT_CODES.F187,
  AT802: X12_ELEMENT_CODES.F188,
  L302: X12_ELEMENT_CODES.F187,
  L312: X12_ELEMENT_CODES.F188,
  AK901: X12_ELEMENT_CODES.F715,
  AK501: X12_ELEMENT_CODES.F717,
  IK501: X12_ELEMENT_CODES.F717,
  ISA15: X12_ELEMENT_CODES.FI14,
};

/** Canonical UN/EDIFACT standard element-level code tables keyed by tag/composite ID. */
const EDIFACT_ELEMENT_CODES: Readonly<Record<string, CodeTable>> = {
  '0083': {
    '4': 'Rejected',
    '7': 'Accepted (This level acknowledged)',
    '8': 'Accepted with Errors',
  },
  '1001': {
    '23': 'Status / Error Advice (APERAK)',
    '220': 'Purchase Order',
    '230': 'Purchase Order Change',
    '351': 'Despatch Advice',
    '380': 'Commercial Invoice',
    '381': 'Credit Note',
  },
  '1225': {
    '1': 'Cancellation',
    '4': 'Change',
    '5': 'Replace',
    '7': 'Duplicate',
    '9': 'Original',
  },
  '2005': {
    '2': 'Delivery Date/Time Requested',
    '10': 'Shipment Date/Time Requested',
    '11': 'Despatch Date/Time',
    '35': 'Delivery Date/Time Actual',
    '137': 'Document / Message Date',
    '171': 'Reference Date/Time',
  },
  '3035': {
    BY: 'Buyer',
    CN: 'Consignee',
    DP: 'Delivery Party',
    IV: 'Invoicee',
    SF: 'Ship From',
    SU: 'Supplier',
  },
  '1153': {
    AAK: 'Despatch Advice Number',
    CR: 'Customer Reference',
    DQ: 'Delivery Note Number',
    IV: 'Invoice Number',
    ON: 'Order Number (Purchase)',
    VN: 'Order Number (Vendor)',
  },
};

/** Decodes an X12 or EDIFACT element code into a plain-English description if known. */
export function decodeQualifierValue(
  standard: EdiDocumentStandard,
  elementRef: string | null,
  elementKey: string,
  rawValue: string,
): string | null {
  const trimmed = rawValue.trim();
  if (!trimmed) return null;

  if (standard === 'X12') {
    const keyOverride = X12_SEGMENT_KEY_OVERRIDES[elementKey.toUpperCase()]?.[trimmed];
    if (keyOverride) return keyOverride;
    if (elementRef && X12_ELEMENT_CODES[elementRef]?.[trimmed]) {
      return X12_ELEMENT_CODES[elementRef][trimmed];
    }
    return null;
  }

  const tailTag = elementKey.includes('.')
    ? (elementKey.split('.').pop() ?? elementKey)
    : elementKey;
  return (
    EDIFACT_ELEMENT_CODES[tailTag]?.[trimmed] ??
    (elementRef ? EDIFACT_ELEMENT_CODES[elementRef]?.[trimmed] : undefined) ??
    null
  );
}
