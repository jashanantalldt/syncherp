# SynchERP — Standalone ERPNext → Tally Agent

A **standalone Python agent** that runs on the **same machine or LAN as Tally Prime**. It pulls data from ERPNext via the **REST API** (cloud-accessible) and pushes vouchers to Tally over **localhost XML** — no public Tally access required.

```
┌─────────────────────┐         HTTPS API          ┌──────────────────────┐
│  ERPNext (cloud)    │ ◄────────────────────────── │  SynchERP Agent      │
│  v16 + India GST    │                             │  (Windows/Linux PC   │
└─────────────────────┘                             │   next to Tally)     │
                                                    └──────────┬───────────┘
                                                               │ localhost:9000
                                                               ▼
                                                    ┌──────────────────────┐
                                                    │  Tally Prime         │
                                                    │  (no public access)  │
                                                    └──────────────────────┘
```

## Why standalone?

Tally Prime only exposes HTTP on the **local network** (port 9000). It cannot be reached from the cloud. This agent:

- Runs **on-premises** beside Tally (`127.0.0.1:9000`)
- Fetches ERPNext data over **HTTPS** using API keys
- Tracks sync state locally in **SQLite** (no ERPNext app install needed)

## Requirements

- Python 3.10+
- ERPNext v16 site with **India Compliance** (GST fields in API responses)
- Tally Prime with **HTTP Server** enabled (F1 → Settings → Advanced → port 9000)
- ERPNext **API key + secret** (User → API Access)

## Quick start

```bash
# 1. Install on the Tally PC (or any machine on the same LAN as Tally)
cd /path/to/syncherp
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e .

# 2. Configure
cp config.example.yaml config.yaml
# Edit config.yaml — ERPNext URL, API keys, Tally company name

# 3. Test connections
syncherp test

# 4. Initial sync
syncherp sync-masters
syncherp sync-transactions --from-date 2025-04-01

# 5. Run continuously (polls every 15 min)
syncherp run
```

## Configuration

Copy `config.example.yaml` → `config.yaml`. Environment variables override YAML values.

| Setting | Description |
|---------|-------------|
| `erpnext_url` | Your ERPNext site URL |
| `erpnext_api_key` / `erpnext_api_secret` | From ERPNext → User → API Access |
| `tally_host` | `127.0.0.1` if Tally is on same PC |
| `tally_company` | Exact company name in Tally |
| `company_gstin` | Must match Tally company GSTIN |
| `sync_interval_minutes` | Poll interval for `syncherp run` |

### ERPNext API key setup

1. ERPNext → User (System Manager) → **Settings** → **API Access**
2. Generate key + secret
3. Ensure the user can read submitted vouchers

## CLI commands

| Command | Purpose |
|---------|---------|
| `syncherp test` | Test ERPNext API + Tally connections |
| `syncherp sync-masters` | Push Accounts, Customers, Suppliers, Items, Warehouses |
| `syncherp sync-transactions` | Push all submitted vouchers since last sync |
| `syncherp sync-transactions --doctype "Sales Invoice" --from-date 2025-01-01` | Filtered bulk sync |
| `syncherp sync-one "Sales Invoice" SINV-00001` | Sync one document |
| `syncherp run` | Background polling agent |

## What syncs

**Masters:** Account, Customer, Supplier, Item, Warehouse

**Transactions:** Sales/Purchase Invoice (incl. returns → Credit/Debit Note), Payment Entry, Journal Entry, Delivery Note, Purchase Receipt, Stock Entry

**GST (India Compliance):** CMPGSTIN, PARTYGSTIN, HSN, CGST/SGST/IGST rate details

## Run as a Windows service / Linux systemd

Run on the Tally machine so it always has local access:

```bash
# Linux systemd example
syncherp run --interval 900
```

On Windows, use Task Scheduler to run `syncherp run` at login, or install as a service with NSSM.

## Deployment topology

| Scenario | Where to install agent |
|----------|------------------------|
| Tally on office PC | Same PC as Tally (`tally_host: 127.0.0.1`) |
| Tally on office server | Same server, or LAN IP (`192.168.x.x`) |
| ERPNext on Frappe Cloud | Agent only needs outbound HTTPS to your site |

Tally never needs inbound internet access.

## Troubleshooting

| Issue | Fix |
|-------|-----|
| ERPNext 403/401 | Check API key/secret; user permissions |
| Tally connection refused | Enable HTTP server in Tally; check port 9000 |
| Ledger does not exist | Run `sync-masters` first |
| Duplicate voucher | Document already in Tally — check `data/syncherp.db` |
| GST rejected | Verify `company_gstin` matches Tally; tax ledger names must match ERPNext accounts |

## Project structure

```
syncherp/
├── cli.py              # CLI entry point
├── config.py           # YAML + env config
├── erpnext/client.py   # ERPNext REST API client
├── tally/              # Tally XML client
├── sync/
│   ├── engine.py       # Orchestration
│   ├── mappers.py      # ERPNext JSON → Tally XML
│   └── gst.py          # India Compliance GST tags
└── store/sqlite.py     # Local sync state + logs
```

## License

MIT
# syncherp
