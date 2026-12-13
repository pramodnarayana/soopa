"""Canonical X12 business-label code tables aligned with Document viewer qualifiers."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

__all__ = [
    "APPLICATION_TYPES",
    "CONTACT_CHANNELS",
    "CONTACT_ROLES",
    "DATE_EVENTS",
    "EQUIPMENT_TYPES",
    "LOCATION_ID_TYPES",
    "PACKAGING_TYPES",
    "PALLET_EXCHANGE_TYPES",
    "PARTY_ROLES",
    "PAYMENT_METHODS",
    "PRODUCT_ID_TYPES",
    "PURPOSE_TYPES",
    "REFERENCE_TYPES",
    "STOP_TYPES",
    "TIMEZONES",
    "TIME_QUALIFIERS",
    "TRANSPORT_METHODS",
    "VOLUME_UNITS",
    "WEIGHT_TYPES",
    "WEIGHT_UNITS",
    "CodeLookup",
]


@dataclass(frozen=True)
class CodeLookup:
    """Bidirectional lookup between X12 wire codes and human-readable business names."""

    code_to_label: Mapping[str, str]
    label_to_code: Mapping[str, str]

    @classmethod
    def build(
        cls,
        mapping: Mapping[str, str],
        *,
        aliases: Mapping[str, str] | None = None,
    ) -> CodeLookup:
        normalized_map = {k.strip().upper(): v for k, v in mapping.items()}
        reverse: dict[str, str] = {}
        for code, label in normalized_map.items():
            reverse.setdefault(label.strip().upper(), code)
            reverse.setdefault(code, code)
        if aliases:
            for alias, code in aliases.items():
                reverse[alias.strip().upper()] = code.strip().upper()
        return cls(code_to_label=normalized_map, label_to_code=reverse)

    def to_label(self, code: str) -> str:
        """Return business label for a wire code, falling back to the raw code."""
        cleaned = code.strip()
        return self.code_to_label.get(cleaned.upper(), cleaned)

    def to_code(self, label_or_code: str) -> str:
        """Return wire code for a business label/alias, falling back to input."""
        cleaned = label_or_code.strip()
        return self.label_to_code.get(cleaned.upper(), cleaned)


PURPOSE_TYPES = CodeLookup.build(
    {
        "00": "Original",
        "01": "Cancellation",
        "02": "Add",
        "03": "Delete",
        "04": "Change",
        "05": "Replace",
        "06": "Confirmation",
        "07": "Duplicate",
        "11": "Response",
        "18": "Reissue",
        "22": "Information Copy",
    }
)

APPLICATION_TYPES = CodeLookup.build(
    {
        "LT": "Load Tender",
        "MB": "Motor Bill of Lading",
        "PC": "Primary Carrier",
        "RC": "Response to Request",
    },
    aliases={
        "LOAD_TENDER": "LT",
        "MOTOR_BILL_OF_LADING": "MB",
    },
)

PAYMENT_METHODS = CodeLookup.build(
    {
        "CC": "Collect",
        "DF": "Defined by Buyer & Seller",
        "MX": "Mixed",
        "PB": "Customer Pickup / Backhaul",
        "PC": "Prepaid Charged to Customer",
        "PO": "Prepaid Only",
        "PP": "Prepaid (by Seller)",
        "TP": "Third Party Pay",
    },
    aliases={
        "PREPAID": "PP",
        "PREPAID_CHARGED_TO_CUSTOMER": "PC",
        "THIRD_PARTY": "TP",
    },
)

STOP_TYPES = CodeLookup.build(
    {
        "CL": "Complete Load",
        "CU": "Complete Unload",
        "LD": "Load",
        "PA": "Partial Load",
        "PL": "Part Load",
        "PU": "Partial Unload",
        "UL": "Unload",
    },
    aliases={
        "COMPLETE_LOAD": "CL",
        "COMPLETE_UNLOAD": "CU",
        "PARTIAL_LOAD": "PL",
        "PARTIAL_UNLOAD": "PU",
    },
)

DATE_EVENTS = CodeLookup.build(
    {
        "10": "Requested Ship Date",
        "11": "Shipped",
        "17": "Estimated Delivery",
        "37": "Ship Not Before",
        "38": "Ship Not Later",
        "53": "Deliver Not Before Date",
        "54": "Deliver Not Later Date",
        "64": "Must Respond By",
        "68": "Requested Delivery Date",
        "69": "Scheduled Pick-Up Date",
        "70": "Scheduled Delivery Date",
        "86": "Actual Pickup",
    },
    aliases={
        "ACTUAL_PICKUP": "86",
        "DELIVER_NOT_BEFORE": "53",
        "DELIVER_NOT_LATER_THAN": "54",
        "ESTIMATED_DELIVERY_DATE": "17",
        "MUST_RESPOND_BY": "64",
        "REQUESTED_DELIVERY_DATE": "68",
        "REQUESTED_SHIP_DATE": "10",
        "SCHEDULED_DELIVERY": "70",
        "SCHEDULED_PICKUP": "69",
        "SHIP_NOT_BEFORE": "37",
        "SHIP_NOT_LATER_THAN": "38",
    },
)

TIME_QUALIFIERS = CodeLookup.build(
    {
        "1": "Pickup Requested",
        "I": "Scheduled Arrival",
        "K": "Scheduled Pickup",
        "U": "Scheduled Delivery",
        "W": "Transaction Control",
        "Z": "Mutually Defined",
        "EP": "Earliest Pickup",
        "LP": "Latest Pickup",
    }
)

TIMEZONES = CodeLookup.build(
    {
        "CT": "Central Time",
        "ET": "Eastern Time",
        "LT": "Local Time",
        "MT": "Mountain Time",
        "PT": "Pacific Time",
        "UT": "UTC",
    }
)

PARTY_ROLES = CodeLookup.build(
    {
        "BT": "Bill-To Party",
        "BY": "Buying Party (Purchaser)",
        "CA": "Carrier",
        "CN": "Consignee",
        "CO": "Corporate Office",
        "DA": "Delivery Address",
        "DE": "Depositor",
        "OB": "Ordered By",
        "OW": "Owner",
        "PE": "Payee",
        "PF": "Party to Receive Freight Bill",
        "PL": "Party to Receive Purchase Order",
        "PR": "Payer",
        "RI": "Remit To",
        "RT": "Returned To",
        "SE": "Selling Party",
        "SF": "Ship From",
        "SH": "Shipper",
        "SO": "Sold To",
        "ST": "Ship To",
        "SU": "Supplier / Manufacturer",
        "VN": "Vendor",
        "WH": "Warehouse",
    },
    aliases={
        "BILL_TO": "BT",
        "SHIP_FROM": "SF",
        "SHIP_TO": "ST",
    },
)

LOCATION_ID_TYPES = CodeLookup.build(
    {
        "1": "D-U-N-S Number",
        "9": "D-U-N-S+4",
        "91": "Assigned by Seller",
        "92": "Assigned by Buyer",
        "FA": "Facility Identification",
        "ZZ": "Mutually Defined",
    }
)

CONTACT_ROLES = CodeLookup.build(
    {
        "AA": "Authorized Representative",
        "CN": "General Contact",
        "IC": "Information Contact",
        "OC": "Order Contact",
        "SC": "Schedule Contact",
        "SH": "Shipper Contact",
    }
)

CONTACT_CHANNELS = CodeLookup.build(
    {
        "EM": "Email",
        "FX": "Fax",
        "TE": "Telephone",
    },
    aliases={"PHONE": "TE"},
)

REFERENCE_TYPES = CodeLookup.build(
    {
        "AAO": "Carrier Assigned ID",
        "BM": "Bill of Lading Number",
        "CN": "Carrier PRO Number",
        "CO": "Customer Order Number",
        "CR": "Customer Reference Number",
        "CUS": "Customer Number",
        "DO": "Delivery Order Number",
        "EMM": "Equipment Number / Trailer",
        "F9": "Freight Payor Reference",
        "IV": "Invoice Number",
        "MB": "Master Bill of Lading",
        "ON": "Dealer Order Number",
        "PO": "Purchase Order Number",
        "QN": "Stop Sequence Reference",
        "SI": "Shipper Identifying Number",
        "TN": "Transaction Reference Number",
        "ZZ": "Mutually Defined",
    },
    aliases={
        "BILL_OF_LADING": "BM",
        "BOL": "BM",
        "CUSTOMER_ID": "CUS",
        "CUSTOMER_ORDER": "CO",
        "CUSTOMER_REF": "CUS",
        "CUSTOMER_REFERENCE": "CR",
        "FREIGHT_FORWARDER_REF": "F9",
        "PURCHASE_ORDER": "PO",
        "SHIPMENT_ID": "SI",
        "TRANSACTION_REF": "TN",
    },
)

WEIGHT_UNITS = CodeLookup.build(
    {
        "E": "Metric Ton",
        "K": "Kilograms",
        "L": "Pounds",
        "S": "Short Ton",
    },
    aliases={
        "KG": "K",
        "KGS": "K",
        "KILOGRAM": "K",
        "LB": "L",
        "LBS": "L",
        "POUND": "L",
        "TON": "S",
        "TONS": "S",
    },
)

WEIGHT_TYPES = CodeLookup.build(
    {
        "B": "Billed Weight",
        "E": "Estimated Net Weight",
        "G": "Gross Weight",
        "N": "Actual Net Weight",
    }
)

PACKAGING_TYPES = CodeLookup.build(
    {
        "BX": "Box",
        "CA": "Case",
        "CAS": "Cases",
        "CR": "Crate",
        "CRT": "Crate",
        "CRATE": "Crate",
        "CS": "Case",
        "CT": "Carton",
        "CTN": "Carton",
        "DZ": "Dozen",
        "EA": "Each",
        "KG": "Kilogram",
        "LB": "Pound",
        "PC": "Piece",
        "PCS": "Pieces",
        "PL": "Pallet",
        "PLT": "Pallet",
        "UN": "Unit",
        "UNT": "Units",
    },
    aliases={
        "BOX": "BX",
        "CARTON": "CTN",
        "CASE": "CA",
        "CASES": "CAS",
        "CRATE": "CRT",
        "PALLET": "PLT",
        "PIECE": "PC",
        "PIECES": "PCS",
    },
)

PRODUCT_ID_TYPES = CodeLookup.build(
    {
        "BP": "Buyer Part Number",
        "LT": "Lot Number",
        "SK": "SKU",
        "UK": "GTIN",
        "UP": "UPC",
        "VN": "Vendor Item Number",
    }
)

PALLET_EXCHANGE_TYPES = CodeLookup.build(
    {
        "1": "Carrier Return",
        "2": "Customer Exchange",
        "3": "No Exchange",
        "4": "Pallet Pool",
    }
)

EQUIPMENT_TYPES = CodeLookup.build(
    {
        "CN": "Container",
        "FT": "Flatbed Trailer",
        "RT": "Refrigerated Trailer",
        "TL": "Trailer",
        "TV": "Tractor and Trailer",
        "VN": "Van",
    }
)

TRANSPORT_METHODS = CodeLookup.build(
    {
        "A": "Air",
        "C": "Consolidation",
        "J": "Motor (Specialized)",
        "LT": "Less Than Truckload",
        "M": "Motor (Common Carrier)",
        "R": "Rail",
        "S": "Ocean",
        "U": "Private Parcel Service",
    }
)

VOLUME_UNITS = CodeLookup.build(
    {
        "C": "Cubic Meters",
        "E": "Cubic Feet",
        "L": "Liters",
        "X": "Cubic Yards",
    }
)
