from __future__ import annotations

from syncherp.config import DEFAULT_ACCOUNT_GROUP_MAPPING
from syncherp.sync.gst import (
    SyncContext,
    append_gst_voucher_header,
    append_inventory_gst,
    build_party_ledger_gst_tags,
    get_field,
)
from syncherp.tally.xml_utils import el, sub, tally_amount, tally_date, tostring


def map_account_group(ctx: SyncContext, account: dict) -> str:
    account_type = get_field(account, "account_type")
    mapped = ctx.settings.account_group_mapping.get(account_type)
    if mapped:
        return mapped

    parent = get_field(account, "parent_account")
    if parent and ctx.erp:
        try:
            parent_doc = ctx.erp.get_doc("Account", parent)
            parent_type = get_field(parent_doc, "account_type")
            mapped = ctx.settings.account_group_mapping.get(parent_type)
            if mapped:
                return mapped
        except Exception:
            pass

    return DEFAULT_ACCOUNT_GROUP_MAPPING.get(account_type or "", "Current Assets")


def map_party_group(doctype: str) -> str:
    if doctype == "Customer":
        return "Sundry Debtors"
    if doctype == "Supplier":
        return "Sundry Creditors"
    return "Current Assets"


def resolve_party_ledger(doc: dict, party_doctype: str) -> str:
    if party_doctype == "Customer":
        return get_field(doc, "customer_name") or get_field(doc, "customer") or ""
    return get_field(doc, "supplier_name") or get_field(doc, "supplier") or ""


def build_ledger_xml(
    ctx: SyncContext,
    name: str,
    parent_group: str,
    opening_balance: float = 0,
    party_doc: dict | None = None,
    party_doctype: str | None = None,
) -> str:
    ledger = el("LEDGER", NAME=name, ACTION="Create")
    sub(ledger, "NAME", name)
    sub(ledger, "PARENT", parent_group)
    if opening_balance:
        sub(ledger, "OPENINGBALANCE", f"{opening_balance:.2f}")
    if party_doc and party_doctype:
        build_party_ledger_gst_tags(ledger, ctx, party_doc, party_doctype)
    return tostring(ledger)


def build_stock_item_xml(item: dict) -> str:
    stock_group = get_field(item, "item_group") or "Primary"
    item_name = get_field(item, "item_name") or get_field(item, "name")
    stock_item = el("STOCKITEM", NAME=item_name, ACTION="Create")
    sub(stock_item, "NAME", item_name)
    sub(stock_item, "PARENT", stock_group)
    sub(stock_item, "BASEUNITS", get_field(item, "stock_uom") or "Nos")

    hsn = get_field(item, "gst_hsn_code") or get_field(item, "hsn_code")
    if hsn:
        sub(stock_item, "GSTHSNNAME", hsn)

    item_code = get_field(item, "item_code")
    if item_code and item_code != item_name:
        alias_list = sub(stock_item, "NAME.LIST", TYPE="String")
        sub(alias_list, "NAME", item_code)
    return tostring(stock_item)


def build_stock_group_xml(group_name: str, parent: str = "Primary") -> str:
    group = el("STOCKGROUP", NAME=group_name, ACTION="Create")
    sub(group, "NAME", group_name)
    sub(group, "PARENT", parent)
    return tostring(group)


def build_group_xml(name: str, parent_group: str) -> str:
    group = el("GROUP", NAME=name, ACTION="Create")
    sub(group, "NAME", name)
    sub(group, "PARENT", parent_group)
    return tostring(group)


def resolve_account_parent(ctx: SyncContext, doc: dict) -> str:
    parent_id = get_field(doc, "parent_account")
    if not parent_id:
        return "Primary"

    if ctx.erp:
        try:
            parent = ctx.erp.get_doc("Account", parent_id)
            return get_field(parent, "account_name") or parent_id
        except Exception:
            pass

    # Fallback: strip company suffix e.g. "Cash In Hand - FSPL" → not ideal
    if " - " in parent_id:
        return parent_id.rsplit(" - ", 1)[0]
    return parent_id


def build_godown_xml(warehouse_name: str) -> str:
    godown = el("GODOWN", NAME=warehouse_name, ACTION="Create")
    sub(godown, "NAME", warehouse_name)
    return tostring(godown)


def _ledger_entry(parent, ledger_name, amount, is_deemed_positive, is_party=False, bill_ref=None, bill_type="New Ref"):
    entry = sub(parent, "ALLLEDGERENTRIES.LIST")
    sub(entry, "LEDGERNAME", ledger_name)
    sub(entry, "ISDEEMEDPOSITIVE", "Yes" if is_deemed_positive else "No")
    sub(entry, "ISPARTYLEDGER", "Yes" if is_party else "No")
    sub(entry, "AMOUNT", tally_amount(amount, is_deemed_positive))
    if is_party and bill_ref:
        bill = sub(entry, "BILLALLOCATIONS.LIST")
        sub(bill, "NAME", bill_ref)
        sub(bill, "BILLTYPE", bill_type)
        sub(bill, "AMOUNT", tally_amount(amount, is_deemed_positive))


def _inventory_entry(
    ctx: SyncContext,
    parent,
    item_name,
    qty,
    rate,
    amount,
    uom="Nos",
    is_inward=False,
    godown=None,
    item_row=None,
    doc=None,
    party_type="Customer",
    is_purchase=False,
):
    entry = sub(parent, "ALLINVENTORYENTRIES.LIST")
    sub(entry, "STOCKITEMNAME", item_name)
    sub(entry, "ISDEEMEDPOSITIVE", "Yes" if is_inward else "No")
    sub(entry, "ACTUALQTY", f"{qty} {uom}")
    sub(entry, "BILLEDQTY", f"{qty} {uom}")
    sub(entry, "RATE", f"{float(rate):.2f}/{uom}")
    sub(entry, "AMOUNT", tally_amount(amount, is_inward))
    batch = sub(entry, "BATCHALLOCATIONS.LIST")
    sub(batch, "GODOWNNAME", godown or ctx.settings.default_godown)
    sub(batch, "BATCHNAME", "Primary Batch")
    sub(batch, "AMOUNT", tally_amount(amount, is_inward))
    if item_row is not None and doc is not None:
        append_inventory_gst(entry, item_row, ctx, doc, party_type, is_purchase)


def _resolve_voucher_meta(doctype: str, doc: dict, is_sales: bool) -> tuple[str, str, bool]:
    if doctype == "Sales Invoice":
        return ("Credit Note" if get_field(doc, "is_return") else "Sales", "Invoice Voucher View", True)
    if doctype == "Purchase Invoice":
        return ("Debit Note" if get_field(doc, "is_return") else "Purchase", "Invoice Voucher View", True)
    if doctype == "Delivery Note":
        return "Delivery Note", "Invoice Voucher View", True
    if doctype == "Purchase Receipt":
        return "Receipt Note", "Invoice Voucher View", True
    return ("Sales" if is_sales else "Purchase", "Invoice Voucher View", True)


def build_invoice_voucher_xml(ctx: SyncContext, doc: dict, *, is_sales: bool) -> str:
    doctype = get_field(doc, "doctype") or ("Sales Invoice" if is_sales else "Purchase Invoice")
    party_type = "Customer" if is_sales else "Supplier"
    party_ledger = resolve_party_ledger(doc, party_type)
    is_return = bool(get_field(doc, "is_return"))
    vchtype, objview, is_invoice = _resolve_voucher_meta(doctype, doc, is_sales)

    voucher = el("VOUCHER", VCHTYPE=vchtype, ACTION="Create", OBJVIEW=objview)
    sub(voucher, "DATE", tally_date(get_field(doc, "posting_date")))
    sub(voucher, "VOUCHERTYPENAME", vchtype)
    sub(voucher, "VOUCHERNUMBER", get_field(doc, "name"))
    sub(voucher, "REFERENCE", get_field(doc, "bill_no") or get_field(doc, "name"))
    sub(voucher, "PERSISTEDVIEW", objview)
    if is_invoice:
        sub(voucher, "ISINVOICE", "Yes")

    append_gst_voucher_header(voucher, ctx, doc, party_type, party_ledger)

    party_amount = float(get_field(doc, "grand_total") or 0)
    party_debit = (not is_return) if is_sales else is_return
    bill_ref = get_field(doc, "return_against") or get_field(doc, "name") if is_return else get_field(doc, "name")

    _ledger_entry(
        voucher,
        party_ledger,
        party_amount,
        party_debit,
        is_party=True,
        bill_ref=bill_ref,
        bill_type="Agst Ref" if is_return and get_field(doc, "return_against") else "New Ref",
    )

    for row in doc.get("taxes") or []:
        tax_amount = float(row.get("tax_amount") or 0)
        if not tax_amount:
            continue
        tax_debit = is_return if is_sales else (not is_return)
        _ledger_entry(voucher, row.get("account_head"), tax_amount, tax_debit)

    income_or_expense = None
    update_stock = get_field(doc, "update_stock")
    for row in doc.get("items") or []:
        amount = float(row.get("amount") or 0)
        uom = row.get("uom") or row.get("stock_uom") or "Nos"
        item_name = row.get("item_name") or row.get("item_code")
        warehouse = get_field(row, "warehouse") or ctx.settings.default_godown

        if update_stock or doctype in ("Delivery Note", "Purchase Receipt"):
            inward = is_return if is_sales else (not is_return)
            _inventory_entry(
                ctx,
                voucher,
                item_name,
                row.get("qty") or 0,
                row.get("rate") or 0,
                amount,
                uom,
                is_inward=inward,
                godown=warehouse,
                item_row=row,
                doc=doc,
                party_type=party_type,
                is_purchase=not is_sales,
            )

        acct = row.get("income_account") if is_sales else row.get("expense_account")
        if acct and not income_or_expense:
            income_or_expense = acct

    if income_or_expense:
        taxable = float(get_field(doc, "net_total") or get_field(doc, "grand_total") or 0)
        acct_debit = is_return if is_sales else (not is_return)
        _ledger_entry(voucher, income_or_expense, taxable, acct_debit)

    return tostring(voucher)


def build_sales_invoice_xml(ctx: SyncContext, doc: dict) -> str:
    return build_invoice_voucher_xml(ctx, doc, is_sales=True)


def build_purchase_invoice_xml(ctx: SyncContext, doc: dict) -> str:
    return build_invoice_voucher_xml(ctx, doc, is_sales=False)


def build_delivery_note_xml(ctx: SyncContext, doc: dict) -> str:
    party_ledger = resolve_party_ledger(doc, "Customer")
    voucher = el("VOUCHER", VCHTYPE="Delivery Note", ACTION="Create", OBJVIEW="Invoice Voucher View")
    sub(voucher, "DATE", tally_date(get_field(doc, "posting_date")))
    sub(voucher, "VOUCHERTYPENAME", "Delivery Note")
    sub(voucher, "VOUCHERNUMBER", get_field(doc, "name"))
    sub(voucher, "REFERENCE", get_field(doc, "name"))
    sub(voucher, "PERSISTEDVIEW", "Invoice Voucher View")
    append_gst_voucher_header(voucher, ctx, doc, "Customer", party_ledger)

    for row in doc.get("items") or []:
        _inventory_entry(
            ctx,
            voucher,
            row.get("item_name") or row.get("item_code"),
            row.get("qty") or 0,
            row.get("rate") or 0,
            float(row.get("amount") or 0),
            row.get("uom") or row.get("stock_uom") or "Nos",
            is_inward=False,
            godown=get_field(row, "warehouse") or ctx.settings.default_godown,
            item_row=row,
            doc=doc,
            party_type="Customer",
            is_purchase=False,
        )
    return tostring(voucher)


def build_purchase_receipt_xml(ctx: SyncContext, doc: dict) -> str:
    party_ledger = resolve_party_ledger(doc, "Supplier")
    voucher = el("VOUCHER", VCHTYPE="Receipt Note", ACTION="Create", OBJVIEW="Invoice Voucher View")
    sub(voucher, "DATE", tally_date(get_field(doc, "posting_date")))
    sub(voucher, "VOUCHERTYPENAME", "Receipt Note")
    sub(voucher, "VOUCHERNUMBER", get_field(doc, "name"))
    sub(voucher, "REFERENCE", get_field(doc, "name"))
    sub(voucher, "PERSISTEDVIEW", "Invoice Voucher View")
    append_gst_voucher_header(voucher, ctx, doc, "Supplier", party_ledger)

    for row in doc.get("items") or []:
        _inventory_entry(
            ctx,
            voucher,
            row.get("item_name") or row.get("item_code"),
            row.get("qty") or 0,
            row.get("rate") or 0,
            float(row.get("amount") or 0),
            row.get("uom") or row.get("stock_uom") or "Nos",
            is_inward=True,
            godown=get_field(row, "warehouse") or ctx.settings.default_godown,
            item_row=row,
            doc=doc,
            party_type="Supplier",
            is_purchase=True,
        )
    return tostring(voucher)


def build_payment_entry_xml(ctx: SyncContext, doc: dict) -> str:
    is_receipt = get_field(doc, "payment_type") == "Receive"
    vchtype = "Receipt" if is_receipt else "Payment"
    voucher = el("VOUCHER", VCHTYPE=vchtype, ACTION="Create", OBJVIEW="Accounting Voucher View")
    sub(voucher, "DATE", tally_date(get_field(doc, "posting_date")))
    sub(voucher, "VOUCHERTYPENAME", vchtype)
    sub(voucher, "VOUCHERNUMBER", get_field(doc, "name"))
    sub(voucher, "REFERENCE", get_field(doc, "name"))
    sub(voucher, "PERSISTEDVIEW", "Accounting Voucher View")

    party_type = get_field(doc, "party_type") or "Customer"
    party = get_field(doc, "party")
    party_ledger = party
    if ctx.erp and party:
        if party_type == "Customer":
            party_ledger = ctx.erp.get_party_field("Customer", party, "customer_name") or party
        elif party_type == "Supplier":
            party_ledger = ctx.erp.get_party_field("Supplier", party, "supplier_name") or party

    append_gst_voucher_header(voucher, ctx, doc, party_type, party_ledger)

    references = list(doc.get("references") or [])
    if references:
        bank_ledger = get_field(doc, "paid_to") if is_receipt else get_field(doc, "paid_from")
        for ref in references:
            amount = float(ref.get("allocated_amount") or 0)
            if not amount:
                continue
            if is_receipt:
                _ledger_entry(voucher, bank_ledger, amount, False)
                _ledger_entry(voucher, party_ledger, amount, True, is_party=True, bill_ref=ref.get("reference_name"), bill_type="Agst Ref")
            else:
                _ledger_entry(voucher, bank_ledger, amount, True)
                _ledger_entry(voucher, party_ledger, amount, False, is_party=True, bill_ref=ref.get("reference_name"), bill_type="Agst Ref")
    else:
        amount = float(get_field(doc, "paid_amount") or get_field(doc, "received_amount") or 0)
        if is_receipt:
            _ledger_entry(voucher, get_field(doc, "paid_to"), amount, False)
            _ledger_entry(voucher, party_ledger, amount, True, is_party=True, bill_ref=get_field(doc, "name"))
        else:
            _ledger_entry(voucher, get_field(doc, "paid_from"), amount, True)
            _ledger_entry(voucher, party_ledger, amount, False, is_party=True, bill_ref=get_field(doc, "name"))

    return tostring(voucher)


def build_journal_entry_xml(ctx: SyncContext, doc: dict) -> str:
    voucher = el("VOUCHER", VCHTYPE="Journal", ACTION="Create", OBJVIEW="Accounting Voucher View")
    sub(voucher, "DATE", tally_date(get_field(doc, "posting_date")))
    sub(voucher, "VOUCHERTYPENAME", "Journal")
    sub(voucher, "VOUCHERNUMBER", get_field(doc, "name"))
    sub(voucher, "REFERENCE", get_field(doc, "name"))
    sub(voucher, "PERSISTEDVIEW", "Accounting Voucher View")

    for row in doc.get("accounts") or []:
        debit = float(row.get("debit_in_account_currency") or 0)
        credit = float(row.get("credit_in_account_currency") or 0)
        if debit:
            _ledger_entry(voucher, row.get("account"), debit, True)
        elif credit:
            _ledger_entry(voucher, row.get("account"), credit, False)

    return tostring(voucher)


def build_stock_entry_xml(ctx: SyncContext, doc: dict) -> str:
    purpose = get_field(doc, "purpose") or "Material Transfer"
    voucher = el("VOUCHER", VCHTYPE="Stock Journal", ACTION="Create", OBJVIEW="Inventory Voucher View")
    sub(voucher, "DATE", tally_date(get_field(doc, "posting_date")))
    sub(voucher, "VOUCHERTYPENAME", "Stock Journal")
    sub(voucher, "VOUCHERNUMBER", get_field(doc, "name"))
    sub(voucher, "REFERENCE", get_field(doc, "name"))
    sub(voucher, "PERSISTEDVIEW", "Inventory Voucher View")
    sub(voucher, "NARRATION", purpose)

    for row in doc.get("items") or []:
        amount = float(row.get("amount") or row.get("basic_amount") or 0)
        qty = float(row.get("qty") or 0)
        uom = row.get("uom") or row.get("stock_uom") or "Nos"
        item_name = row.get("item_name") or row.get("item_code")
        rate = float(row.get("basic_rate") or row.get("valuation_rate") or (amount / qty if qty else 0))

        if row.get("t_warehouse"):
            _inventory_entry(ctx, voucher, item_name, qty, rate, amount, uom, is_inward=True, godown=row.get("t_warehouse"))
        if row.get("s_warehouse"):
            _inventory_entry(ctx, voucher, item_name, qty, rate, amount, uom, is_inward=False, godown=row.get("s_warehouse"))

    return tostring(voucher)


def build_cancel_voucher_xml(doc: dict, vchtype: str) -> str:
    voucher = el("VOUCHER", VCHTYPE=vchtype, ACTION="Cancel")
    sub(voucher, "DATE", tally_date(get_field(doc, "posting_date")))
    sub(voucher, "VOUCHERTYPENAME", vchtype)
    sub(voucher, "VOUCHERNUMBER", get_field(doc, "name"))
    return tostring(voucher)


def resolve_cancel_vchtype(doc: dict) -> str:
    doctype = get_field(doc, "doctype")
    if doctype == "Sales Invoice":
        return "Credit Note" if get_field(doc, "is_return") else "Sales"
    if doctype == "Purchase Invoice":
        return "Debit Note" if get_field(doc, "is_return") else "Purchase"
    if doctype == "Payment Entry":
        return "Receipt" if get_field(doc, "payment_type") == "Receive" else "Payment"
    return VOUCHER_TYPE_MAP.get(doctype, "Journal")


VOUCHER_TYPE_MAP = {
    "Sales Invoice": "Sales",
    "Purchase Invoice": "Purchase",
    "Payment Entry": None,
    "Journal Entry": "Journal",
    "Delivery Note": "Delivery Note",
    "Purchase Receipt": "Receipt Note",
    "Stock Entry": "Stock Journal",
}


def build_master_xml(ctx: SyncContext, doctype: str, doc: dict) -> str:
    if doctype == "Account":
        account_name = get_field(doc, "account_name") or get_field(doc, "name")
        parent_name = resolve_account_parent(ctx, doc)
        if get_field(doc, "is_group"):
            return build_group_xml(account_name, parent_name)
        parent_group = parent_name
        if not get_field(doc, "is_group") and parent_name:
            parent_group = parent_name
        elif get_field(doc, "account_type"):
            parent_group = map_account_group(ctx, doc)
        return build_ledger_xml(ctx, account_name, parent_group)

    if doctype == "Customer":
        name = get_field(doc, "customer_name") or get_field(doc, "name")
        return build_ledger_xml(ctx, name, map_party_group(doctype), party_doc=doc, party_doctype=doctype)

    if doctype == "Supplier":
        name = get_field(doc, "supplier_name") or get_field(doc, "name")
        return build_ledger_xml(ctx, name, map_party_group(doctype), party_doc=doc, party_doctype=doctype)

    if doctype == "Item":
        parts = []
        if get_field(doc, "item_group"):
            parts.append(build_stock_group_xml(get_field(doc, "item_group")))
        parts.append(build_stock_item_xml(doc))
        return "\n".join(parts)

    if doctype == "Warehouse":
        return build_godown_xml(get_field(doc, "warehouse_name") or get_field(doc, "name"))

    raise ValueError(f"Unsupported master doctype: {doctype}")


def build_voucher_xml(ctx: SyncContext, doctype: str, doc: dict) -> str:
    builders = {
        "Sales Invoice": lambda: build_sales_invoice_xml(ctx, doc),
        "Purchase Invoice": lambda: build_purchase_invoice_xml(ctx, doc),
        "Payment Entry": lambda: build_payment_entry_xml(ctx, doc),
        "Journal Entry": lambda: build_journal_entry_xml(ctx, doc),
        "Delivery Note": lambda: build_delivery_note_xml(ctx, doc),
        "Purchase Receipt": lambda: build_purchase_receipt_xml(ctx, doc),
        "Stock Entry": lambda: build_stock_entry_xml(ctx, doc),
    }
    builder = builders.get(doctype)
    if not builder:
        raise ValueError(f"Unsupported transaction doctype: {doctype}")
    return builder()
