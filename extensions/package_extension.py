"""Build the downloadable extension, optionally including an Android CRX package."""

import argparse
import os
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

root = Path(__file__).resolve().parent.parent
source = root / "extensions" / "mercado-livre"
destination = (
    root / "frontend" / "public" / "extensions" / "ofertabot-mercado-livre.zip"
)
destination.parent.mkdir(parents=True, exist_ok=True)
with ZipFile(destination, "w", compression=ZIP_DEFLATED) as archive:
    for name in (
        "manifest.json",
        "collector.js",
        "shopee-collector.js",
        "aliexpress-collector.js",
        "shein-collector.js",
    "shein-earn.js",
        "csv.js",
        "popup.html",
        "popup.css",
        "popup.js",
    ):
        archive.write(source / name, name)
print(destination)

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument(
    "--android",
    action="store_true",
    help="Also create a signed CRX3 for Edge Android testing.",
)
args = parser.parse_args()
if args.android:
    candidates = [
        os.environ.get("CHROME_PATH"),
        "C:/Program Files/Google/Chrome/Application/chrome.exe",
        "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
        shutil.which("chromium"),
        shutil.which("google-chrome"),
    ]
    browser = next(
        (
            candidate
            for candidate in candidates
            if candidate and Path(candidate).is_file()
        ),
        None,
    )
    if not browser:
        raise SystemExit(
            "Set CHROME_PATH to an installed Chromium browser to build the Android package."
        )
    # Reuse the local signing key so updates keep the same extension ID.
    signing_key = root / ".test-deps" / "extension-signing" / "ofertabot.pem"
    signing_key.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="ofertabot-android-package-") as temporary:
        working = Path(temporary)
        staged = working / "extension"
        with ZipFile(destination) as archive:
            archive.extractall(staged)
        command = [
            browser,
            "--headless=new",
            "--no-message-box",
            f"--pack-extension={staged}",
            f"--user-data-dir={working / 'profile'}",
        ]
        if signing_key.exists():
            command.append(f"--pack-extension-key={signing_key}")
        result = subprocess.run(
            command,
            check=False,
            capture_output=True,
            timeout=60,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        packed = working / "extension.crx"
        if not packed.is_file():
            raise SystemExit(
                f"Chromium did not create the CRX. Exit code {result.returncode}."
            )
        data = packed.read_bytes()
        if (
            len(data) < 12
            or data[:4] != b"Cr24"
            or struct.unpack("<I", data[4:8])[0] != 3
        ):
            raise SystemExit("Chromium returned an invalid CRX3 package.")
        if not signing_key.exists():
            shutil.copy2(working / "extension.pem", signing_key)
        android = destination.parent / "ofertabot-android-edge.crx"
        android.write_bytes(data)
        android_zip = android.with_suffix(".zip")
        with ZipFile(android_zip, "w", compression=ZIP_DEFLATED) as archive:
            archive.write(android, android.name)
        print(android_zip)
