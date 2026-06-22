from __future__ import annotations

from dataclasses import dataclass, field

from syncherp.config import Settings
from syncherp.erpnext.client import ERPNextClient
from syncherp.store.sqlite import SyncStore
from syncherp.sync.gst import SyncContext
from syncherp.sync.mappers import build_master_xml, build_voucher_xml
from syncherp.tally.client import TallyClient


@dataclass
class SyncResult:
    success: int = 0
    failed: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)


class SyncEngine:
    """Pull from ERPNext API, push to local Tally."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.erp = ERPNextClient(settings)
        self.tally = TallyClient(settings)
        self.store = SyncStore(settings.db_path)
        self.ctx = SyncContext(settings=settings, erp=self.erp)

    def close(self) -> None:
        self.store.close()

    def test_connections(self) -> dict[str, tuple[bool, str]]:
        return {
            "erpnext": self.erp.test_connection(),
            "tally": self.tally.test_connection(),
        }

    def _push(self, doctype: str, name: str, body_xml: str, report_name: str, action: str = "Create") -> tuple[bool, str]:
        success, message, _ = self.tally.post(body_xml, report_name)
        status = "Success" if success else "Failed"
        self.store.log(doctype, name, action, status, message)
        return success, message

    def sync_master_doc(self, doctype: str, doc: dict) -> tuple[bool, str]:
        name = doc.get("name", "")
        modified = doc.get("modified", "")
        if self.store.is_already_synced(doctype, name, modified):
            return True, "Already synced"

        body = build_master_xml(self.ctx, doctype, doc)
        success, message = self._push(doctype, name, body, "All Masters")
        if success:
            self.store.mark_synced(doctype, name, modified)
        return success, message

    def sync_voucher_doc(self, doctype: str, doc: dict) -> tuple[bool, str]:
        name = doc.get("name", "")
        modified = doc.get("modified", "")
        if self.store.is_already_synced(doctype, name, modified):
            return True, "Already synced"

        body = build_voucher_xml(self.ctx, doctype, doc)
        success, message = self._push(doctype, name, body, "Vouchers")
        if success:
            self.store.mark_synced(doctype, name, modified)
        return success, message

    def sync_masters(self, doctypes: list[str] | None = None) -> SyncResult:
        result = SyncResult()
        for doctype in doctypes or self.settings.master_doctypes:
            last_modified = self.store.get_last_modified(doctype)
            max_modified = last_modified

            for doc in self.erp.iter_masters(doctype, modified_after=last_modified):
                name = doc.get("name", "")
                try:
                    ok, msg = self.sync_master_doc(doctype, doc)
                    if msg == "Already synced":
                        result.skipped += 1
                    elif ok:
                        result.success += 1
                    else:
                        result.failed += 1
                        result.errors.append(f"{doctype} {name}: {msg}")
                except Exception as exc:
                    result.failed += 1
                    result.errors.append(f"{doctype} {name}: {exc}")

                doc_modified = doc.get("modified")
                if doc_modified and (not max_modified or doc_modified > max_modified):
                    max_modified = doc_modified

            if max_modified and max_modified != last_modified:
                self.store.set_last_modified(doctype, max_modified)

        return result

    def sync_transactions(
        self,
        doctypes: list[str] | None = None,
        *,
        from_date: str | None = None,
        to_date: str | None = None,
        full: bool = False,
    ) -> SyncResult:
        result = SyncResult()
        for doctype in doctypes or self.settings.transaction_doctypes:
            last_modified = None if full else self.store.get_last_modified(doctype)
            max_modified = last_modified

            for doc in self.erp.iter_submitted(
                doctype,
                modified_after=last_modified,
                from_date=from_date,
                to_date=to_date,
            ):
                name = doc.get("name", "")
                try:
                    ok, msg = self.sync_voucher_doc(doctype, doc)
                    if msg == "Already synced":
                        result.skipped += 1
                    elif ok:
                        result.success += 1
                    else:
                        result.failed += 1
                        result.errors.append(f"{doctype} {name}: {msg}")
                except Exception as exc:
                    result.failed += 1
                    result.errors.append(f"{doctype} {name}: {exc}")

                doc_modified = doc.get("modified")
                if doc_modified and (not max_modified or doc_modified > max_modified):
                    max_modified = doc_modified

            if max_modified and max_modified != last_modified:
                self.store.set_last_modified(doctype, max_modified)

        return result

    def sync_one(self, doctype: str, name: str) -> tuple[bool, str]:
        doc = self.erp.get_doc(doctype, name)
        if doctype in self.settings.master_doctypes:
            return self.sync_master_doc(doctype, doc)
        return self.sync_voucher_doc(doctype, doc)

    def run_once(self, *, masters: bool = True, transactions: bool = True) -> dict[str, SyncResult]:
        output: dict[str, SyncResult] = {}
        if masters:
            output["masters"] = self.sync_masters()
        if transactions:
            output["transactions"] = self.sync_transactions()
        return output
