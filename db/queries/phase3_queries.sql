-- Q01: spatial crop specialization by district and agro-climatic zone
-- Q02: cold-chain capacity coverage against perishable output
-- Q03: mandi price spread by district and commodity
-- Q04: rolling apple production trajectory
-- Q05: seasonal production and harvest/off-season prices
-- Q06: cross-source state-total reconciliation
-- Q07: integrated climate/advisory/seed decision context
-- Q08: production, export and insurance chain
-- Q09: exact source/page/sheet provenance
-- Q10: Hindi/OCR/translation lineage audit

SELECT d.name_en AS district, d.agro_climatic_zone,
       SUM(CASE WHEN c.name_en IN ('Apple','Pear','Walnut') THEN COALESCE(p.production_mt,0) ELSE 0 END) AS temperate_mt,
       SUM(CASE WHEN c.name_en IN ('Mango','Citrus','Litchi') THEN COALESCE(p.production_mt,0) ELSE 0 END) AS subtropical_mt
FROM crop_production p JOIN districts d ON d.district_id=p.district_id JOIN crops c ON c.crop_id=p.crop_id
WHERE p.year='2024-25' GROUP BY d.district_id ORDER BY temperate_mt DESC;

SELECT d.name_en AS district, COALESCE(SUM(s.capacity_mt),0) AS capacity_mt,
       COALESCE(SUM(p.production_mt),0) AS perishable_output_mt,
       ROUND(100.0*COALESCE(SUM(s.capacity_mt),0)/NULLIF(SUM(p.production_mt),0),2) AS coverage_pct
FROM districts d LEFT JOIN storage_facilities s ON s.district_id=d.district_id
LEFT JOIN crop_production p ON p.district_id=d.district_id AND p.year='2024-25'
GROUP BY d.district_id ORDER BY coverage_pct;

SELECT d.name_en AS district, c.name_en AS crop, ROUND(AVG(m.modal_price_inr_per_qtl),2) AS avg_modal_price,
       MIN(m.min_price_inr_per_qtl) AS min_price, MAX(m.max_price_inr_per_qtl) AS max_price,
       SUM(m.arrival_qty_mt) AS arrivals_mt
FROM market_prices m JOIN districts d ON d.district_id=m.district_id JOIN crops c ON c.crop_id=m.crop_id
WHERE c.name_en IN ('Apple','Tomato','Potato') GROUP BY d.district_id,c.crop_id ORDER BY d.name_en,c.name_en;

SELECT year, district_name, ROUND(AVG(area_ha),2) AS area_ha, ROUND(AVG(production_mt),2) AS production_mt,
       ROUND(AVG(yield_mt_per_ha),4) AS yield_mt_per_ha,
       ROUND(AVG(production_mt) OVER (PARTITION BY district_id ORDER BY year ROWS BETWEEN 4 PRECEDING AND CURRENT ROW),2) AS production_5yr_ma
FROM crop_production WHERE crop_id='CROP_APPLE' AND source_id='eudyan_hp_stats' AND year BETWEEN '1990-91' AND '2024-25'
GROUP BY year,district_id ORDER BY year,district_name;

SELECT season, SUM(production_mt) AS production_mt FROM crop_production
WHERE year BETWEEN '2015-16' AND '2025-26' AND season IN ('Kharif','Rabi') GROUP BY season;

SELECT year, source_id, SUM(production_mt) AS state_production_mt FROM crop_production
WHERE district_id='HP_STATE' AND year BETWEEN '2018-19' AND '2024-25' GROUP BY year,source_id ORDER BY year,source_id;

SELECT w.district_name,w.month,w.parameter,w.rainfall_mm,w.min_temp_c,w.frost_alert,
       a.pest_disease_target,a.chemical_name,a.dosage,v.variety_name,s.price_per_qtl_inr
FROM weather w LEFT JOIN advisories a ON a.crop_id='CROP_APPLE'
LEFT JOIN variety_registry v ON v.crop_id='CROP_POTATO'
LEFT JOIN seed_catalogue s ON s.crop_id=v.crop_id WHERE w.district_id IN ('HP_SHIMLA','HP_KANGRA');

SELECT p.year,p.production_mt,t.quantity_mt,t.value_inr_lakhs,i.insured_area_ha,i.claims_paid_inr_lakhs
FROM crop_production p LEFT JOIN trade_exports t ON t.crop_id=p.crop_id AND t.year=p.year
LEFT JOIN crop_insurance i ON i.district_id=p.district_id AND i.year=p.year
WHERE p.district_id='HP_STATE' ORDER BY p.year;

SELECT p.crop_name,p.district_name,p.year,p.production_mt,s.name AS source_name,s.url,d.local_copy_path,d.sha256,
       p.source_page,p.sheet_name,p.row_index,p.raw_cell_text,p.run_id,r.tool_chain_json
FROM crop_production p JOIN documents d ON d.document_id=p.document_id JOIN sources s ON s.source_id=p.source_id
JOIN extraction_runs r ON r.run_id=p.run_id WHERE p.crop_id='CROP_APPLE' AND p.district_id='HP_KINNAUR' AND p.year='2024-25' LIMIT 10;

SELECT d.local_copy_path,d.sha256,p.crop_name,p.raw_value,p.raw_unit,p.unit,p.raw_cell_text,r.tool_chain_json
FROM crop_production p JOIN documents d ON d.document_id=p.document_id JOIN extraction_runs r ON r.run_id=p.run_id
WHERE d.language LIKE '%hi%' OR d.source_type='pdf_scanned_ocr'
UNION ALL
SELECT d.local_copy_path,d.sha256,a.crop_name,a.advisory_text,NULL,'advisory',a.raw_cell_text,r.tool_chain_json
FROM advisories a JOIN documents d ON d.document_id=a.document_id JOIN extraction_runs r ON r.run_id=a.run_id
WHERE d.language LIKE '%hi%';
