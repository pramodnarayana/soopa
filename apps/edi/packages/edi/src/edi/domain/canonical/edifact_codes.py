"""Canonical EDIFACT business-label code tables built on CodeLookup."""

from __future__ import annotations

from edi.domain.canonical.x12_codes import CodeLookup

__all__ = [
    "EDIFACT_CONTACT_CHANNELS",
    "EDIFACT_CONTACT_ROLES",
    "EDIFACT_CONTROL_ACK_CODES",
    "EDIFACT_DATE_EVENTS",
    "EDIFACT_EQUIPMENT_QUALIFIERS",
    "EDIFACT_LOCATION_ROLES",
    "EDIFACT_MESSAGE_FUNCTIONS",
    "EDIFACT_PARTY_ROLES",
    "EDIFACT_REFERENCE_TYPES",
    "EDIFACT_STATUS_EVENTS",
    "EDIFACT_STATUS_REASONS",
    "EDIFACT_TEXT_SUBJECTS",
    "EDIFACT_TRANSPORT_MODES",
    "EDIFACT_UNIT_CODES",
]

EDIFACT_MESSAGE_FUNCTIONS = CodeLookup.build(
    {
        "1": "Cancellation",
        "4": "Change",
        "5": "Replace",
        "7": "Duplicate",
        "9": "Original",
        "29": "Confirmation",
    }
)

EDIFACT_PARTY_ROLES = CodeLookup.build(
    {
        "BT": "Bill-To Party",
        "BY": "Buyer",
        "CA": "Carrier",
        "CN": "Consignee",
        "CZ": "Consignor",
        "DP": "Delivery Party",
        "FW": "Freight Forwarder",
        "IV": "Invoicee",
        "OB": "Ordered By",
        "SE": "Seller",
        "SF": "Ship From",
        "ST": "Ship To",
        "SU": "Supplier",
    }
)

EDIFACT_REFERENCE_TYPES = CodeLookup.build(
    {
        "AAK": "Despatch Advice Number",
        "AWB": "Air Waybill",
        "BM": "Bill of Lading",
        "CN": "Carrier PRO Number",
        "CU": "Consignment Reference",
        "DQ": "Delivery Note Number",
        "IV": "Invoice Number",
        "MA": "Manifest Number",
        "ON": "Order Number",
        "PK": "Packing List Number",
        "PO": "Purchase Order",
        "UC": "Ultimate Consignee Reference",
    }
)

EDIFACT_DATE_EVENTS = CodeLookup.build(
    {
        "2": "Requested Delivery Date",
        "7": "Effective Date",
        "11": "Despatch Date",
        "17": "Estimated Delivery Date",
        "63": "Delivery Latest Date",
        "64": "Delivery Earliest Date",
        "69": "Scheduled Pick-Up Date",
        "132": "Estimated Arrival Date",
        "133": "Estimated Departure Date",
        "137": "Document Date",
        "171": "Reference Date",
        "334": "Status Event Date",
    }
)

EDIFACT_CONTACT_ROLES = CodeLookup.build(
    {
        "CN": "Consignee Contact",
        "DL": "Delivery Contact",
        "GR": "Goods Receiving Contact",
        "IC": "Information Contact",
        "PD": "Purchasing Contact",
    }
)

EDIFACT_CONTACT_CHANNELS = CodeLookup.build(
    {
        "EM": "Email",
        "FX": "Fax",
        "TE": "Telephone",
    }
)

EDIFACT_LOCATION_ROLES = CodeLookup.build(
    {
        "5": "Place of Departure",
        "7": "Place of Delivery",
        "8": "Place of Destination",
        "9": "Place/Port of Loading",
        "11": "Place/Port of Discharge",
        "20": "Final Destination",
        "88": "Place of Receipt",
    }
)

EDIFACT_TEXT_SUBJECTS = CodeLookup.build(
    {
        "AAI": "General Information",
        "CUS": "Customs Declaration Information",
        "DEL": "Delivery Information",
        "DIN": "Delivery Instructions",
    }
)

EDIFACT_STATUS_EVENTS = CodeLookup.build(
    {
        "1": "Cancellation",
        "3": "Delivered",
        "13": "Collection / Pick-up",
        "21": "Arrived",
        "24": "Departed",
        "27": "Damaged",
        "31": "En Route",
        "48": "Loading Completed",
        "71": "Ready for Pickup",
        "97": "Cleared Customs",
    }
)

EDIFACT_STATUS_REASONS = CodeLookup.build(
    {
        "12": "Customs Clearance",
        "14": "Delay",
        "26": "Inspection",
        "50": "Normal Status",
    }
)

EDIFACT_TRANSPORT_MODES = CodeLookup.build(
    {
        "1": "Maritime Transport",
        "2": "Rail Transport",
        "3": "Road Transport",
        "4": "Air Transport",
        "6": "Multimodal Transport",
    }
)

EDIFACT_EQUIPMENT_QUALIFIERS = CodeLookup.build(
    {
        "CN": "Container",
        "RR": "Rail Car",
        "TE": "Trailer",
        "UL": "Unit Load Device",
    }
)

EDIFACT_UNIT_CODES = CodeLookup.build(
    {
        "CT": "Cartons",
        "FTQ": "Cubic Feet",
        "KGM": "Kilograms",
        "LBR": "Pounds",
        "MTQ": "Cubic Meters",
        "PCE": "Pieces",
        "PK": "Packages",
    },
    aliases={
        "KG": "KGM",
        "LB": "LBR",
        "LBS": "LBR",
    },
)

EDIFACT_CONTROL_ACK_CODES = CodeLookup.build(
    {
        "4": "Rejected",
        "7": "Accepted",
        "8": "Accepted with Errors",
    },
    aliases={
        "ACCEPTED": "7",
        "ACCEPTED_WITH_ERRORS": "8",
        "REJECTED": "4",
    },
)
