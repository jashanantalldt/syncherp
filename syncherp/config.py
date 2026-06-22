from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


DEFAULT_ACCOUNT_GROUP_MAPPING = {
    "Asset": "Current Assets",
    "Liability": "Current Liabilities",
    "Equity": "Capital Account",
    "Income": "Sales Accounts",
    "Expense": "Indirect Expenses",
}

MASTER_DOCTYPES = ["Account", "Customer", "Supplier", "Item", "Warehouse"]

TRANSACTION_DOCTYPES = [
    "Sales Invoice",
    "Purchase Invoice",
    "Payment Entry",
    "Journal Entry",
    "Delivery Note",
    "Purchase Receipt",
    "Stock Entry",
]


@dataclass
class Settings:
    erpnext_url: str
    erpnext_api_key: str
    erpnext_api_secret: str
    tally_host: str = "127.0.0.1"
    tally_port: int = 9000
    tally_company: str = ""
    company_gstin: str = ""
    default_godown: str = "Main Location"
    enable_gst: bool = True
    request_timeout: int = 60
    sync_interval_minutes: int = 15
    db_path: str = "data/syncherp.db"
    master_doctypes: list[str] = field(default_factory=lambda: list(MASTER_DOCTYPES))
    transaction_doctypes: list[str] = field(default_factory=lambda: list(TRANSACTION_DOCTYPES))
    account_group_mapping: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_ACCOUNT_GROUP_MAPPING))

    @property
    def tally_url(self) -> str:
        return f"http://{self.tally_host}:{self.tally_port}"


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


def load_settings(config_path: str | None = None) -> Settings:
    path = Path(config_path or os.environ.get("SYNCHERP_CONFIG", "config.yaml"))
    data = _load_yaml(path)

    def pick(key: str, env_key: str, default: Any = "") -> Any:
        if env_key in os.environ and os.environ[env_key]:
            return os.environ[env_key]
        return data.get(key, default)

    mapping = data.get("account_group_mapping") or DEFAULT_ACCOUNT_GROUP_MAPPING
    if isinstance(mapping, list):
        mapping = {row["erpnext_group"]: row["tally_group"] for row in mapping}

    return Settings(
        erpnext_url=str(pick("erpnext_url", "ERPNEXT_URL")).rstrip("/"),
        erpnext_api_key=str(pick("erpnext_api_key", "ERPNEXT_API_KEY")),
        erpnext_api_secret=str(pick("erpnext_api_secret", "ERPNEXT_API_SECRET")),
        tally_host=str(pick("tally_host", "TALLY_HOST", "127.0.0.1")),
        tally_port=int(pick("tally_port", "TALLY_PORT", 9000)),
        tally_company=str(pick("tally_company", "TALLY_COMPANY")),
        company_gstin=str(pick("company_gstin", "COMPANY_GSTIN")),
        default_godown=str(pick("default_godown", "DEFAULT_GODOWN", "Main Location")),
        enable_gst=str(pick("enable_gst", "ENABLE_GST", "true")).lower() in ("1", "true", "yes"),
        request_timeout=int(pick("request_timeout", "REQUEST_TIMEOUT", 60)),
        sync_interval_minutes=int(pick("sync_interval_minutes", "SYNC_INTERVAL_MINUTES", 15)),
        db_path=str(pick("db_path", "DB_PATH", "data/syncherp.db")),
        master_doctypes=list(data.get("master_doctypes") or MASTER_DOCTYPES),
        transaction_doctypes=list(data.get("transaction_doctypes") or TRANSACTION_DOCTYPES),
        account_group_mapping=dict(mapping),
    )
