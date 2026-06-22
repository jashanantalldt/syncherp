from __future__ import annotations

import requests

from syncherp.config import Settings
from syncherp.tally.xml_utils import build_import_envelope, parse_response_status


class TallyClient:
    """HTTP client for Tally Prime — must run on the same LAN as Tally (localhost:9000)."""

    def __init__(self, settings: Settings):
        self.settings = settings

    @property
    def url(self) -> str:
        return self.settings.tally_url

    def post(self, body_xml: str, report_name: str = "All Masters") -> tuple[bool, str, str]:
        envelope = build_import_envelope(body_xml, report_name)
        company = self.settings.tally_company
        if company:
            envelope = envelope.replace(
                "<SVCURRENTCOMPANY></SVCURRENTCOMPANY>",
                f"<SVCURRENTCOMPANY>{company}</SVCURRENTCOMPANY>",
            )

        try:
            response = requests.post(
                self.url,
                data=envelope.encode("utf-8"),
                headers={"Content-Type": "text/xml"},
                timeout=self.settings.request_timeout,
            )
            response.raise_for_status()
        except requests.RequestException as exc:
            return False, str(exc), ""

        success, message = parse_response_status(response.text)
        return success, message, response.text

    def test_connection(self) -> tuple[bool, str]:
        envelope = """<ENVELOPE>
  <HEADER>
    <VERSION>1</VERSION>
    <TALLYREQUEST>Export</TALLYREQUEST>
    <TYPE>Collection</TYPE>
    <ID>List of Companies</ID>
  </HEADER>
  <BODY>
    <DESC>
      <STATICVARIABLES>
        <SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT>
      </STATICVARIABLES>
      <TDL>
        <TDLMESSAGE>
          <COLLECTION NAME="List of Companies">
            <TYPE>Company</TYPE>
            <FETCH>NAME</FETCH>
          </COLLECTION>
        </TDLMESSAGE>
      </TDL>
    </DESC>
  </BODY>
</ENVELOPE>"""
        try:
            response = requests.post(
                self.url,
                data=envelope.encode("utf-8"),
                headers={"Content-Type": "text/xml"},
                timeout=self.settings.request_timeout,
            )
            response.raise_for_status()
        except requests.RequestException as exc:
            return False, str(exc)

        if "COMPANY" in response.text.upper() or "NAME" in response.text.upper():
            return True, "Connected to Tally successfully"
        return False, response.text[:300]
