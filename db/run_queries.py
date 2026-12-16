"""Run the ten analytical and provenance SQL queries against the SQLite knowledge base."""
from __future__ import annotations

import argparse, json, pathlib, sqlite3, time

ROOT = pathlib.Path(__file__).resolve().parent.parent
DB = ROOT / "db" / "dump" / "agriagent.db"
SQL = ROOT / "db" / "queries" / "phase3_queries.sql"
EXPECTED = ROOT / "db" / "queries" / "expected_results.json"

def load_queries() -> dict[str, str]:
    statements = [s.strip() for s in SQL.read_text(encoding="utf-8").split(";") if s.strip() and "SELECT" in s.upper()]
    return {f"Q{i:02d}": s[s.upper().find("SELECT"):] for i, s in enumerate(statements, 1)}

def run(query_id: str, sql: str, conn: sqlite3.Connection) -> list[dict]:
    started = time.perf_counter()
    cur = conn.execute(sql)
    rows = [dict(r) for r in cur.fetchall()]
    print(f"{query_id}: {len(rows)} rows ({(time.perf_counter()-started)*1000:.1f} ms)")
    for row in rows[:5]:
        print("  ", json.dumps(row, ensure_ascii=False, default=str))
    return rows

def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--id", choices=[f"Q{i:02d}" for i in range(1, 11)])
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--provenance", action="store_true")
    parser.add_argument("--table", default="crop_production")
    parser.add_argument("--crop", default="Apple")
    parser.add_argument("--district", default="Kinnaur")
    parser.add_argument("--year", default="2024-25")
    args = parser.parse_args()
    queries = load_queries()
    if args.provenance:
        conn = sqlite3.connect(DB); conn.row_factory = sqlite3.Row
        rows = conn.execute("SELECT p.crop_name,p.district_name,p.year,p.production_mt,s.name AS source_name,s.url,d.local_copy_path,d.sha256,p.source_page,p.sheet_name,p.row_index,p.raw_cell_text,p.run_id,r.tool_chain_json FROM crop_production p JOIN documents d ON d.document_id=p.document_id JOIN sources s ON s.source_id=p.source_id JOIN extraction_runs r ON r.run_id=p.run_id WHERE lower(p.crop_name)=lower(?) AND lower(p.district_name)=lower(?) AND p.year=?", (args.crop,args.district,args.year)).fetchall()
        for row in rows: print(json.dumps(dict(row), ensure_ascii=False, indent=2))
        return 0 if rows else 1
    selected = list(queries) if args.all or not args.id else [args.id]
    if args.id: selected = [args.id]
    conn = sqlite3.connect(DB); conn.row_factory = sqlite3.Row
    expected = json.loads(EXPECTED.read_text(encoding="utf-8"))
    failed = False
    for qid in selected:
        try:
            rows = run(qid, queries[qid], conn)
            if args.verify and len(rows) < int(expected[qid].get("min_rows", 1)):
                print(f"  VERIFY FAILED: expected at least {expected[qid]['min_rows']} rows")
                failed = True
        except sqlite3.Error as exc:
            print(f"{qid}: SQL ERROR: {exc}"); failed = True
    return 1 if failed else 0

if __name__ == "__main__":
    raise SystemExit(main())
