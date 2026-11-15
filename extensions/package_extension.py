"""Build the downloadable extension from the reviewed source files."""

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

root = Path(__file__).resolve().parent.parent
source = root / "extensions" / "mercado-livre"
destination = root / "frontend" / "public" / "extensions" / "ofertabot-mercado-livre.zip"
destination.parent.mkdir(parents=True, exist_ok=True)
with ZipFile(destination, "w", compression=ZIP_DEFLATED) as archive:
    for name in ("manifest.json", "collector.js", "shopee-collector.js", "aliexpress-collector.js", "csv.js", "popup.html", "popup.css", "popup.js"):
        archive.write(source / name, name)
print(destination)
