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
    fetched: int = 0
    errors: list[str] = field(default_factory=list)
    details: dict[str, dict[str, int]] = field(default_factory=dict)

    def note(self, doctype: str, *, fetched: int = 0, success: int = 0, failed: int = 0, skipped: int = 0):
        bucket = self.details.setdefault(doctype, {"fetched": 0, "success": 0, "failed": 0, "skipped": 0})
        bucket["fetched"] += fetched
        bucket["success"] += success
        bucket["failed"] += failed
        bucket["skipped"] += skipped
        self.fetched += fetched
        self.success += success
        self.failed += failed
        self.skipped += skipped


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

    def sync_master_doc(self, doctype: str, doc: dict, *, force: bool = False) -> tuple[bool, str]:
        name = doc.get("name", "")
        modified = doc.get("modified", "")
        if not force and self.store.is_already_synced(doctype, name, modified):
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

    def sync_masters(self, doctypes: list[str] | None = None, *, full: bool = False, force: bool = False) -> SyncResult:
        result = SyncResult()
        for doctype in doctypes or self.settings.master_doctypes:
            last_modified = None if full else self.store.get_last_modified(doctype)
            max_modified_success = last_modified

            try:
                iterator = (
                    self.erp.iter_accounts(modified_after=last_modified)
                    if doctype == "Account"
                    else self.erp.iter_masters(doctype, modified_after=last_modified)
                )
            except Exception as exc:
                result.errors.append(f"{doctype}: cannot fetch from ERPNext — {exc}")
                result.note(doctype, failed=1)
                continue

            for doc in iterator:
                name = doc.get("name", "")
                try:
                    ok, msg = self.sync_master_doc(doctype, doc, force=force or full)
                    if msg == "Already synced":
                        result.note(doctype, fetched=1, skipped=1)
                    elif ok:
                        result.note(doctype, fetched=1, success=1)
                        doc_modified = doc.get("modified")
                        if doc_modified and (not max_modified_success or doc_modified > max_modified_success):
                            max_modified_success = doc_modified
                    else:
                        result.note(doctype, fetched=1, failed=1)
                        result.errors.append(f"{doctype} {name}: {msg}")
                except Exception as exc:
                    result.note(doctype, fetched=1, failed=1)
                    result.errors.append(f"{doctype} {name}: {exc}")

            if max_modified_success and max_modified_success != last_modified:
                self.store.set_last_modified(doctype, max_modified_success)

            bucket = result.details.get(doctype, {})
            if bucket.get("fetched", 0) == 0:
                try:
                    total = self.erp.count_docs(doctype)
                    if total == 0:
                        result.errors.append(f"{doctype}: no records in ERPNext")
                    elif not full and last_modified:
                        result.errors.append(
                            f"{doctype}: 0 changed since last sync ({total} total in ERPNext). "
                            f"Use --full to re-sync all."
                        )
                except Exception as exc:
                    result.errors.append(f"{doctype}: {exc}")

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

    def sync_one(self, doctype: str, name: str, *, force: bool = False) -> tuple[bool, str]:
        doc = self.erp.get_doc(doctype, name)
        if doctype in self.settings.master_doctypes:
            return self.sync_master_doc(doctype, doc, force=force)
        return self.sync_voucher_doc(doctype, doc)

    def get_status(self) -> dict:
        status = {"cursors": {}, "synced_counts": {}, "recent_errors": []}
        for doctype in self.settings.master_doctypes + self.settings.transaction_doctypes:
            status["cursors"][doctype] = self.store.get_last_modified(doctype)
        status["synced_counts"] = self.store.count_synced_by_doctype()
        status["recent_errors"] = self.store.recent_failures(limit=10)
        return status

    def reset_cursors(self, doctypes: list[str] | None = None) -> None:
        self.store.reset_state(doctypes)

    def run_once(self, *, masters: bool = True, transactions: bool = True) -> dict[str, SyncResult]:
        output: dict[str, SyncResult] = {}
        if masters:
            output["masters"] = self.sync_masters()
        if transactions:
            output["transactions"] = self.sync_transactions()
        return output
