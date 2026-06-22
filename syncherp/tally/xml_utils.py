# Copyright (c) 2025, SyncERP and contributors
# For license information, please see license.txt

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Optional


def build_import_envelope(body_xml: str, report_name: str = "All Masters") -> str:
    """Wrap inner XML in a Tally Import Data envelope."""
    return f"""<ENVELOPE>
  <HEADER>
    <VERSION>1</VERSION>
    <TALLYREQUEST>Import</TALLYREQUEST>
    <TYPE>Data</TYPE>
    <ID>{report_name}</ID>
  </HEADER>
  <BODY>
    <DESC>
      <STATICVARIABLES>
        <SVCURRENTCOMPANY></SVCURRENTCOMPANY>
      </STATICVARIABLES>
    </DESC>
    <DATA>
      <TALLYMESSAGE xmlns:UDF="TallyUDF">
{body_xml}
      </TALLYMESSAGE>
    </DATA>
  </BODY>
</ENVELOPE>"""


def el(tag: str, text: str | None = None, **attrs) -> ET.Element:
    """Create an XML element with optional text and attributes."""
    node = ET.Element(tag, {k: str(v) for k, v in attrs.items()})
    if text is not None:
        node.text = str(text)
    return node


def sub(parent: ET.Element, tag: str, text: str | None = None, **attrs) -> ET.Element:
    child = el(tag, text, **attrs)
    parent.append(child)
    return child


def tostring(root: ET.Element) -> str:
    return ET.tostring(root, encoding="unicode")


def tally_date(dt) -> str:
    """Convert ERPNext date/datetime to Tally yyyymmdd format."""
    if not dt:
        return ""
    if hasattr(dt, "strftime"):
        return dt.strftime("%Y%m%d")
    return str(dt).replace("-", "")[:8]


def tally_amount(amount: float, is_deemed_positive: bool) -> str:
    """Format amount with Tally debit/credit sign convention."""
    value = abs(float(amount or 0))
    formatted = f"{value:.2f}"
    if is_deemed_positive:
        return formatted
    return f"-{formatted}"


def parse_response_status(response_text: str) -> tuple[bool, str]:
    """Parse Tally XML response for success/failure."""
    try:
        root = ET.fromstring(response_text)
    except ET.ParseError:
        return False, response_text[:500]

    status = root.find(".//STATUS")
    if status is not None and status.text == "1":
        return True, "Success"

    line_error = root.find(".//LINEERROR")
    if line_error is not None and line_error.text:
        return False, line_error.text

    err = root.find(".//ERRORS")
    if err is not None and err.text and err.text.strip() not in ("0", ""):
        return False, f"Tally reported {err.text} error(s)"

    return True, "Success"
