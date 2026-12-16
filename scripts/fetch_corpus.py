"""Download real Himachal Pradesh statistical corpus files for Agent A."""

import hashlib
import pathlib
import requests

BASE_DIR = pathlib.Path(__file__).resolve().parent.parent / "data" / "corpus"

FILES_TO_FETCH = [
    # eUdyan District-wise Fruit Area & Production PDFs
    ("eudyan/area-2024-25.pdf", "https://eudyan.hp.gov.in/cms/media/pmjloiqp/area-2024-25.pdf"),
    ("eudyan/production-2024-25-1.pdf", "https://eudyan.hp.gov.in/cms/media/1sokzc45/production-2024-25-1.pdf"),
    ("eudyan/districtwise-area-2021-22.pdf", "https://eudyan.hp.gov.in/cms/media/vu5psuwi/districtwise-area-2021-22.pdf"),
    ("eudyan/a-2023.pdf", "https://eudyan.hp.gov.in/cms/media/njjlx2rc/a-2023.pdf"),
    ("eudyan/p-2022.pdf", "https://eudyan.hp.gov.in/cms/media/11akev0j/p-2022.pdf"),
    ("eudyan/p-2023.pdf", "https://eudyan.hp.gov.in/cms/media/grecsbp3/p-2023.pdf"),
    ("eudyan/eudyan-data-2025-26.pdf", "https://eudyan.hp.gov.in/cms/media/v15dqs1c/eudyan-data.pdf"),
    # eUdyan Multi-year & District Excel Workbooks
    ("eudyan/dw-area-1991-to-2025.xlsx", "https://eudyan.hp.gov.in/cms/media/ksnfb220/dw-area-1991-to-2025.xlsx"),
    ("eudyan/data-eudyan-production.xlsx", "https://eudyan.hp.gov.in/cms/media/cwrnb5nc/data-eudyan-production.xlsx"),
    ("eudyan/data-eudyan-mushroom.xlsx", "https://eudyan.hp.gov.in/cms/media/dxskww01/data-eudyan-mushroom.xlsx"),
    ("eudyan/group-wise-data.xlsx", "https://eudyan.hp.gov.in/cms/media/qoofesgd/group-wise-data.xlsx"),
    ("eudyan/shimla.xlsx", "https://eudyan.hp.gov.in/cms/media/kz1ax0bs/shimla.xlsx"),
    ("eudyan/kullu.xlsx", "https://eudyan.hp.gov.in/cms/media/zaahs2nt/kullu.xlsx"),
    ("eudyan/kinnaur.xlsx", "https://eudyan.hp.gov.in/cms/media/325ojier/kinnaur.xlsx"),
    # HP Agriculture Department HTML (Hindi tables) + Annual Report PDF
    ("hpagri/production_hi.html", "https://agriculture.hp.gov.in/production"),
    ("hpagri/AAR-2024-25.pdf", "https://agriculture.hp.gov.in/wp-content/uploads/2025/11/AAR-2024-25.pdf"),
]


def main() -> None:
    headers = {"User-Agent": "Mozilla/5.0 (compatible; AgriAgentHP/2.0)"}
    for rel_path, url in FILES_TO_FETCH:
        dest = BASE_DIR / rel_path
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            r = requests.get(url, headers=headers, timeout=45)
            r.raise_for_status()
            dest.write_bytes(r.content)
            sha = hashlib.sha256(r.content).hexdigest()[:12]
            print(f"OK  {rel_path:38s} size={len(r.content):8d} sha={sha}")
        except Exception as e:
            print(f"ERR {rel_path:38s} -> {e}")


if __name__ == "__main__":
    main()
