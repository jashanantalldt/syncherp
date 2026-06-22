from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlencode

import requests

from syncherp.config import Settings


class ERPNextClient:
    """Fetch documents from ERPNext REST API (works against cloud or self-hosted sites)."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.session = requests.Session()
        self.session.headers.update(
            {
                "Authorization": f"token {settings.erpnext_api_key}:{settings.erpnext_api_secret}",
                "Accept": "application/json",
            }
        )

    def _url(self, path: str) -> str:
        return f"{self.settings.erpnext_url}{path}"

    def get(self, path: str, params: dict | None = None) -> Any:
        response = self.session.get(
            self._url(path),
            params=params,
            timeout=self.settings.request_timeout,
        )
        response.raise_for_status()
        payload = response.json()
        if isinstance(payload, dict) and payload.get("exc_type"):
            raise RuntimeError(payload.get("exception") or payload.get("message") or str(payload))
        return payload

    def test_connection(self) -> tuple[bool, str]:
        try:
            data = self.get("/api/method/frappe.auth.get_logged_user")
            user = data.get("message") if isinstance(data, dict) else data
            return True, f"Connected to ERPNext as {user}"
        except requests.RequestException as exc:
            return False, str(exc)

    def list_docs(
        self,
        doctype: str,
        *,
        filters: list | None = None,
        fields: list[str] | None = None,
        order_by: str = "modified asc",
        limit: int = 500,
        start: int = 0,
    ) -> list[dict]:
        params: dict[str, str] = {
            "limit_page_length": str(limit),
            "limit_start": str(start),
            "order_by": order_by,
        }
        if filters is not None:
            params["filters"] = json.dumps(filters)
        if fields is not None:
            params["fields"] = json.dumps(fields)

        data = self.get(f"/api/resource/{doctype}", params=params)
        return data.get("data") or []

    def get_doc(self, doctype: str, name: str) -> dict:
        data = self.get(f"/api/resource/{doctype}/{name}")
        doc = data.get("data")
        if not doc:
            raise RuntimeError(f"Document not found: {doctype} {name}")
        return doc

    def iter_submitted(
        self,
        doctype: str,
        *,
        modified_after: str | None = None,
        from_date: str | None = None,
        to_date: str | None = None,
    ):
        filters: list[list[Any]] = [["docstatus", "=", 1]]
        if modified_after:
            filters.append(["modified", ">", modified_after])
        if from_date:
            filters.append(["posting_date", ">=", from_date])
        if to_date:
            filters.append(["posting_date", "<=", to_date])

        start = 0
        page_size = 100
        while True:
            rows = self.list_docs(
                doctype,
                filters=filters,
                fields=["name", "modified"],
                start=start,
                limit=page_size,
            )
            if not rows:
                break
            for row in rows:
                yield self.get_doc(doctype, row["name"])
            if len(rows) < page_size:
                break
            start += page_size

    def count_docs(self, doctype: str, *, filters: list | None = None) -> int:
        total = 0
        start = 0
        page_size = 100
        while True:
            batch = self.list_docs(
                doctype,
                filters=filters,
                fields=["name"],
                start=start,
                limit=page_size,
            )
            if not batch:
                break
            total += len(batch)
            if len(batch) < page_size:
                break
            start += page_size
        return total

    def iter_masters(self, doctype: str, *, modified_after: str | None = None, order_by: str = "modified asc"):
        filters: list[list[Any]] = []
        if modified_after:
            filters.append(["modified", ">", modified_after])

        start = 0
        page_size = 100
        while True:
            rows = self.list_docs(
                doctype,
                filters=filters or None,
                fields=["name", "modified"],
                order_by=order_by,
                start=start,
                limit=page_size,
            )
            if not rows:
                break
            for row in rows:
                yield self.get_doc(doctype, row["name"])
            if len(rows) < page_size:
                break
            start += page_size

    def iter_accounts(self, *, modified_after: str | None = None):
        """Accounts in tree order (parents before children) for Tally."""
        yield from self.iter_masters("Account", modified_after=modified_after, order_by="lft asc")

    def get_company_gstin(self, company: str) -> str:
        if not company:
            return ""
        try:
            doc = self.get_doc("Company", company)
            return doc.get("gstin") or ""
        except Exception:
            return ""

    def get_party_field(self, party_type: str, party: str, fieldname: str) -> str:
        if not party:
            return ""
        try:
            doc = self.get_doc(party_type, party)
            return doc.get(fieldname) or ""
        except Exception:
            return ""
