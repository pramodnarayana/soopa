"""Registry for all transaction-specific metadata extractors."""

from edi.domain.transaction.enums import EdiTransactionType

X12_850_MAPPING: dict[str, str] = {
    "po_number": "$..BEG.BEG03",
    "po_date": "$..BEG.BEG05",
    "business_reference": "$..BEG.BEG03",
}

X12_810_MAPPING: dict[str, str] = {
    "invoice_number": "$..BIG.BIG02",
    "po_number": "$..BIG.BIG04",
    "business_reference": "$..BIG.BIG02",
}

X12_204_MAPPING: dict[str, str] = {
    "load_number": "$..B2.B204",
    "business_reference": "$..B2.B204",
    "carrier_scac": "$..B2.B202",
}

X12_990_MAPPING: dict[str, str] = {
    "load_number": "$..B1.B102",
    "business_reference": "$..B1.B102",
    "carrier_scac": "$..B1.B101",
    "tender_decision": "$..B1.B104",
}

X12_214_MAPPING: dict[str, str] = {
    "load_number": "$..B10.B1002",
    "business_reference": "$..B10.B1002",
    "carrier_scac": "$..B10.B1003",
}

IFTSTA_MAPPING: dict[str, str] = {
    "load_number": "$..CNI.C503.1004",
    "business_reference": "$..CNI.C503.1004",
}

X12_210_MAPPING: dict[str, str] = {
    "invoice_number": "$..B3.B302",
    "business_reference": "$..B3.B302",
    "carrier_scac": "$..B3.B311",
    "load_number": "$..B3.B303",
}

X12_997_MAPPING: dict[str, str] = {
    "group_control_number": "$..AK1.AK102",
    "business_reference": "$..AK1.AK102",
}

CONTRL_MAPPING: dict[str, str] = {
    "control_number": "$..UCI.UCI01",
    "business_reference": "$..UCI.UCI01",
}

X12_856_MAPPING: dict[str, str] = {
    "asn_id": "$..BSN.BSN02",
    "business_reference": "$..BSN.BSN02",
    "po_number": "$..PRF.PRF01",
}

DESADV_MAPPING: dict[str, str] = {
    "asn_id": "$..BGM.C106.1004",
    "business_reference": "$..BGM.C106.1004",
}

X12_940_MAPPING: dict[str, str] = {
    "depositor_order_number": "$..W05.W0502",
    "business_reference": "$..W05.W0502",
    "po_number": "$..W05.W0503",
}

X12_945_MAPPING: dict[str, str] = {
    "depositor_order_number": "$..W06.W0602",
    "business_reference": "$..W06.W0602",
    "shipment_id": "$..W06.W0604",
    "po_number": "$..W06.W0606",
}

X12_304_MAPPING: dict[str, str] = {
    "shipment_id": "$..B2.B204",
    "business_reference": "$..B2.B204",
    "carrier_scac": "$..B2.B202",
}

X12_315_MAPPING: dict[str, str] = {
    "equipment_number": "$..B4.B408",
    "business_reference": "$..B4.B408",
}

IFTMIN_MAPPING: dict[str, str] = {
    "shipment_id": "$..BGM.C106.1004",
    "business_reference": "$..BGM.C106.1004",
}

EXTRACTOR_CONFIG: dict[str, dict[str, str]] = {
    EdiTransactionType.X12_850: X12_850_MAPPING,
    EdiTransactionType.X12_810: X12_810_MAPPING,
    EdiTransactionType.X12_204: X12_204_MAPPING,
    EdiTransactionType.X12_990: X12_990_MAPPING,
    EdiTransactionType.X12_214: X12_214_MAPPING,
    EdiTransactionType.IFTSTA: IFTSTA_MAPPING,
    EdiTransactionType.X12_210: X12_210_MAPPING,
    EdiTransactionType.X12_997: X12_997_MAPPING,
    EdiTransactionType.X12_999: X12_997_MAPPING,
    EdiTransactionType.CONTRL: CONTRL_MAPPING,
    EdiTransactionType.X12_856: X12_856_MAPPING,
    EdiTransactionType.DESADV: DESADV_MAPPING,
    EdiTransactionType.X12_940: X12_940_MAPPING,
    EdiTransactionType.X12_945: X12_945_MAPPING,
    EdiTransactionType.X12_304: X12_304_MAPPING,
    EdiTransactionType.X12_315: X12_315_MAPPING,
    EdiTransactionType.IFTMIN: IFTMIN_MAPPING,
}

__all__ = [
    "CONTRL_MAPPING",
    "EXTRACTOR_CONFIG",
    "X12_204_MAPPING",
    "X12_210_MAPPING",
    "X12_214_MAPPING",
    "X12_810_MAPPING",
    "X12_850_MAPPING",
    "X12_990_MAPPING",
    "X12_997_MAPPING",
]
