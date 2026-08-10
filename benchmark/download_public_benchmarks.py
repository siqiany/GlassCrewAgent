from __future__ import annotations

import json
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RAW = ROOT / "data" / "raw"
MASCQA = "https://raw.githubusercontent.com/M3RG-IITD/MaScQA/main/mascqa-eval.json"
MATTOOLS_API = "https://datasets-server.huggingface.co/parquet?dataset=SiyuLiu%2FMatTools"


def get(url: str, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(url, headers={"User-Agent": "GlassCrewAgent/benchmark"})
    with urllib.request.urlopen(request, timeout=120) as response:
        path.write_bytes(response.read())


def main() -> None:
    get(MASCQA, RAW / "mascqa-eval.json")
    metadata_path = RAW / "mattools-parquet.json"
    get(MATTOOLS_API, metadata_path)
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    for item in metadata.get("parquet_files", []):
        split = item["split"]
        url = item["url"]
        get(url, RAW / "mattools" / f"{split}.parquet")
    print(RAW)


if __name__ == "__main__":
    main()
