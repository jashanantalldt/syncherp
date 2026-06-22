from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from syncherp.config import Settings
    from syncherp.erpnext.client import ERPNextClient


def get_field(doc: dict | Any, fieldname: str, default=None):
    if isinstance(doc, dict):
        value = doc.get(fieldname)
    else:
        value = getattr(doc, fieldname, None)
    return value if value not in (None, "") else default


@dataclass
class SyncContext:
    settings: Settings
    erp: ERPNextClient | None = None


_STATE_CODE_TO_NAME = {
    "01": "Jammu & Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh",
    "05": "Uttarakhand", "06": "Haryana", "07": "Delhi", "08": "Rajasthan", "09": "Uttar Pradesh",
    "10": "Bihar", "11": "Sikkim", "12": "Arunachal Pradesh", "13": "Nagaland", "14": "Manipur",
    "15": "Mizoram", "16": "Tripura", "17": "Meghalaya", "18": "Assam", "19": "West Bengal",
    "20": "Jharkhand", "21": "Odisha", "22": "Chhattisgarh", "23": "Madhya Pradesh",
    "24": "Gujarat", "25": "Daman & Diu", "26": "Dadra & Nagar Haveli", "27": "Maharashtra",
    "28": "Andhra Pradesh", "29": "Karnataka", "30": "Goa", "31": "Lakshadweep", "32": "Kerala",
    "33": "Tamil Nadu", "34": "Puducherry", "35": "Andaman & Nicobar Islands", "36": "Telangana",
    "37": "Andhra Pradesh (New)", "38": "Ladakh",
}


def _state_name_from_code(code: str) -> str:
    code = str(code).zfill(2)
    return _STATE_CODE_TO_NAME.get(code, code)


def get_company_gstin(ctx: SyncContext, doc: dict) -> str:
    if get_field(doc, "company_gstin"):
        return get_field(doc, "company_gstin")
    if ctx.settings.company_gstin:
        return ctx.settings.company_gstin
    company = get_field(doc, "company")
    if ctx.erp and company:
        return ctx.erp.get_company_gstin(company)
    return ""


def get_party_gstin(doc: dict, party_type: str) -> str:
    if party_type == "Customer":
        return (
            get_field(doc, "billing_address_gstin")
            or get_field(doc, "customer_gstin")
            or get_field(doc, "party_gstin")
            or ""
        )
    return (
        get_field(doc, "supplier_gstin")
        or get_field(doc, "party_gstin")
        or get_field(doc, "billing_address_gstin")
        or ""
    )


def get_place_of_supply(doc: dict) -> str:
    pos = get_field(doc, "place_of_supply")
    if not pos:
        return ""
    if str(pos).isdigit():
        return _state_name_from_code(pos)
    return str(pos)


def get_gst_category(ctx: SyncContext, doc: dict, party_doctype: str) -> str:
    category = get_field(doc, "gst_category")
    if category:
        return category

    party = get_field(doc, "customer") if party_doctype == "Customer" else get_field(doc, "supplier")
    if ctx.erp and party:
        return ctx.erp.get_party_field(party_doctype, party, "gst_category") or "Unregistered"
    return "Unregistered"


TALLY_GST_REGISTRATION_TYPE = {
    "Registered Regular": "Regular",
    "Registered Composition": "Composition",
    "Unregistered": "Unregistered",
    "SEZ": "SEZ",
    "Overseas": "Overseas",
    "Deemed Export": "Deemed Export",
    "UIN Holders": "UIN Holders",
    "Tax Deductor": "Tax Deductor",
    "Tax Collector": "Tax Collector",
    "Input Service Distributor": "Input Service Distributor",
    "Consumer": "Consumer",
}


def tally_gst_registration_type(gst_category: str) -> str:
    return TALLY_GST_REGISTRATION_TYPE.get(gst_category, "Regular")


def get_item_hsn(item_row: dict) -> str:
    return get_field(item_row, "gst_hsn_code") or get_field(item_row, "hsn_code") or ""


def is_inter_state(ctx: SyncContext, doc: dict, party_type: str) -> bool:
    if get_field(doc, "is_inter_state"):
        return True

    company_gstin = get_company_gstin(ctx, doc)
    party_gstin = get_party_gstin(doc, party_type)
    if company_gstin and party_gstin and len(company_gstin) >= 2 and len(party_gstin) >= 2:
        return company_gstin[:2] != party_gstin[:2]

    pos = get_field(doc, "place_of_supply")
    if company_gstin and pos and str(pos).isdigit():
        return company_gstin[:2] != str(pos).zfill(2)
    return False


def classify_tax_account(account_head: str) -> str | None:
    name = (account_head or "").upper()
    if "IGST" in name:
        return "IGST"
    if "CGST" in name:
        return "CGST"
    if "SGST" in name or "UTGST" in name:
        return "SGST"
    if "CESS" in name:
        return "CESS"
    return None


def get_tax_rate(tax_row: dict) -> float:
    return float(get_field(tax_row, "rate") or get_field(tax_row, "tax_rate") or 0)


def append_gst_voucher_header(voucher, ctx: SyncContext, doc: dict, party_type: str, party_ledger: str):
    if not ctx.settings.enable_gst:
        return

    from syncherp.tally.xml_utils import sub

    company_gstin = get_company_gstin(ctx, doc)
    party_gstin = get_party_gstin(doc, party_type)
    gst_category = get_gst_category(ctx, doc, party_type)
    place_of_supply = get_place_of_supply(doc)

    if company_gstin:
        sub(voucher, "CMPGSTIN", company_gstin)
    if party_gstin:
        sub(voucher, "PARTYGSTIN", party_gstin)
    if gst_category:
        sub(voucher, "GSTREGISTRATIONTYPE", tally_gst_registration_type(gst_category))
    if place_of_supply:
        sub(voucher, "PLACEOFSUPPLY", place_of_supply)
    if party_ledger:
        sub(voucher, "PARTYLEDGERNAME", party_ledger)


def append_inventory_gst(parent, item_row: dict, ctx: SyncContext, doc: dict, party_type: str, is_purchase: bool):
    if not ctx.settings.enable_gst:
        return

    from syncherp.tally.xml_utils import sub

    hsn = get_item_hsn(item_row)
    if hsn:
        sub(parent, "GSTHSNNAME", hsn)

    inter_state = is_inter_state(ctx, doc, party_type)
    taxable = float(get_field(item_row, "taxable_value") or item_row.get("amount") or 0)

    for tax_type, field in (
        ("IGST", "igst_rate"),
        ("CGST", "cgst_rate"),
        ("SGST", "sgst_rate"),
        ("CESS", "cess_rate"),
    ):
        rate = float(get_field(item_row, field) or 0)
        if rate:
            _append_rate_list(parent, tax_type, rate, taxable, inter_state)

    if not any(get_field(item_row, f) for f in ("igst_rate", "cgst_rate", "sgst_rate")):
        _infer_item_tax_from_doc(parent, item_row, doc, inter_state)


def _append_rate_list(parent, tax_type, rate, taxable, inter_state):
    from syncherp.tally.xml_utils import sub

    if tax_type == "IGST" and not inter_state and rate == 0:
        return
    if tax_type in ("CGST", "SGST") and inter_state:
        return

    tax_amount = taxable * rate / 100
    rate_list = sub(parent, "RATEDETAILS.LIST")
    sub(rate_list, "GSTRATEDUTYHEAD", tax_type)
    sub(rate_list, "GSTRATE", f"{rate:.2f}")
    sub(rate_list, "GSTRATEVALUATIONTYPE", "Based on Value")
    if tax_amount:
        sub(rate_list, "GSTRATEAMOUNT", f"{tax_amount:.2f}")


def _infer_item_tax_from_doc(parent, item_row: dict, doc: dict, inter_state):
    item_taxable = float(item_row.get("amount") or 0)
    doc_net = float(doc.get("net_total") or 0) or 1.0
    share = item_taxable / doc_net

    for tax_row in doc.get("taxes") or []:
        tax_type = classify_tax_account(tax_row.get("account_head"))
        if not tax_type:
            continue
        rate = get_tax_rate(tax_row)
        tax_amount = float(tax_row.get("tax_amount") or 0) * share
        if not tax_amount:
            continue

        from syncherp.tally.xml_utils import sub

        rate_list = sub(parent, "RATEDETAILS.LIST")
        sub(rate_list, "GSTRATEDUTYHEAD", tax_type)
        if rate:
            sub(rate_list, "GSTRATE", f"{rate:.2f}")
        sub(rate_list, "GSTRATEVALUATIONTYPE", "Based on Value")
        sub(rate_list, "GSTRATEAMOUNT", f"{tax_amount:.2f}")


def build_party_ledger_gst_tags(ledger_el, ctx: SyncContext, party_doc: dict, party_doctype: str):
    if not ctx.settings.enable_gst:
        return

    from syncherp.tally.xml_utils import sub

    gstin = party_doc.get("gstin") or ""
    category = party_doc.get("gst_category") or "Unregistered"
    if gstin:
        sub(ledger_el, "PARTYGSTIN", gstin)
    sub(ledger_el, "GSTREGISTRATIONTYPE", tally_gst_registration_type(category))
