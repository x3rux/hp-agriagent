# Agent Card: `dynamic_portal_agent` (Agent C — Dynamic Portal Agent)

## 1. Overview & Owner
- **Agent Identifier:** `dynamic_portal_agent` (`DynamicPortalAgent`)
- **Status:** `implemented` using verified offline JSON snapshots, shared normalization, SQLite/Mongo persistence, and optional opt-in live HTTP fetching.
- **Primary Owner:** Aryan Sharma

## 2. Assigned Data Sources (4 Dynamic Portals)
1. `agmarknet_hp_prices` — Agmarknet 2.0 HP APMC Daily Mandi Prices & Arrivals (`market_prices`)
2. `enam_hp_markets` — eNAM HP Registered Online Mandis (`market_prices`)
3. `hpmc_hp_horti` — HPMC MIS Apple Procurement & Cold Storage Facilities (`storage_facilities`, `market_prices`)
4. `pmfby_hp_insurance` — PMFBY Crop Insurance HP District Summary (`insurance`)

## 3. Ingestion & Snapshot Handling
- All 4 sources are cataloged in `docs/source_agent_map.csv` and `data/manifest.csv` with `status = pending` / `implementation_status = pending_phase3`.
- When routed through `SupervisorAgent`, they are deterministically classified as `dynamic_portal_agent`, escalated via `fallback_node`, and logged with `status = manual_required` in `extraction_runs` and `logs/automation_log.csv` without crashing the pipeline.
