"""Reproducible Phase 3 spatial, temporal and cross-source analyses."""
from __future__ import annotations
import csv, pathlib, sqlite3

ROOT = pathlib.Path(__file__).resolve().parent.parent
DB = ROOT / "db" / "dump" / "agriagent.db"
OUT = ROOT / "analysis" / "figures"

def query(conn, sql):
    cur = conn.execute(sql)
    return [dict(r) for r in cur.fetchall()]

def write_csv(path, rows):
    if not rows: return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)

def main():
    conn = sqlite3.connect(DB); conn.row_factory = sqlite3.Row
    spatial = query(conn, """SELECT d.name_en district,d.agro_climatic_zone,
      SUM(CASE WHEN c.name_en IN ('Apple','Pear','Walnut') THEN COALESCE(p.production_mt,0) ELSE 0 END) temperate_mt,
      SUM(CASE WHEN c.name_en IN ('Mango','Citrus','Litchi') THEN COALESCE(p.production_mt,0) ELSE 0 END) subtropical_mt
      FROM crop_production p JOIN districts d USING(district_id) JOIN crops c USING(crop_id)
      WHERE p.year='2024-25' GROUP BY d.district_id ORDER BY temperate_mt DESC""")
    temporal = query(conn, """SELECT year, SUM(area_ha) area_ha, SUM(production_mt) production_mt,
      ROUND(SUM(production_mt)/NULLIF(SUM(area_ha),0),4) yield_mt_per_ha
      FROM crop_production WHERE crop_id='CROP_APPLE' GROUP BY year ORDER BY year""")
    reconciliation = query(conn, """SELECT year,source_id,SUM(production_mt) production_mt
      FROM crop_production WHERE district_id='HP_STATE' GROUP BY year,source_id ORDER BY year,source_id""")
    write_csv(OUT / "study1_spatial_specialization.csv", spatial)
    write_csv(OUT / "study2_apple_trajectory.csv", temporal)
    write_csv(OUT / "study3_source_reconciliation.csv", reconciliation)
    try:
        import matplotlib.pyplot as plt
        if temporal:
            plt.figure(figsize=(10,5)); plt.plot([r["year"] for r in temporal], [r["production_mt"] or 0 for r in temporal], marker="o"); plt.xticks(rotation=45); plt.ylabel("Production (MT)"); plt.title("HP Apple production trajectory"); plt.tight_layout(); plt.savefig(OUT / "study2_apple_trajectory.png", dpi=220); plt.close()
        if spatial:
            plt.figure(figsize=(10,5)); names=[r["district"] for r in spatial]; vals=[r["temperate_mt"] or 0 for r in spatial]; plt.bar(names, vals); plt.xticks(rotation=45, ha="right"); plt.ylabel("Temperate fruit production (MT)"); plt.tight_layout(); plt.savefig(OUT / "study1_spatial_specialization.png", dpi=220); plt.close()
    except ImportError:
        pass
    print(f"Generated analyses: spatial={len(spatial)}, temporal={len(temporal)}, reconciliation={len(reconciliation)}")

if __name__ == "__main__": main()
