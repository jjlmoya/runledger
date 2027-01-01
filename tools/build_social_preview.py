"""Render the social preview using Chrome and the checked-in dashboard screenshot."""

import argparse
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "tools/social-preview.html"
DESTINATION = ROOT / "docs/visuals/social-preview.png"


def png_dimensions(path: Path) -> tuple[int, int]:
    with path.open("rb") as stream:
        header = stream.read(24)
    if len(header) != 24 or header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
        raise ValueError("Expected a PNG image.")
    return struct.unpack(">II", header[16:24])


def find_chrome() -> str:
    candidates = [os.environ.get("CHROME_BIN"),
                  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                  shutil.which("google-chrome"), shutil.which("chromium"), shutil.which("chrome")]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    raise SystemExit("Install Chrome or set CHROME_BIN to its executable.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DESTINATION)
    args = parser.parse_args()
    destination = args.output.resolve()
    with tempfile.TemporaryDirectory(prefix="runledger-social-") as directory:
        scratch = Path(directory)
        image = scratch / "preview.png"
        subprocess.run([find_chrome(), "--headless=new", "--disable-gpu", "--hide-scrollbars",
                        "--no-first-run", "--no-default-browser-check",
                        f"--user-data-dir={scratch / 'profile'}", "--window-size=1280,640",
                        f"--screenshot={image}", SOURCE.as_uri()], check=True, capture_output=True, timeout=60)
        if png_dimensions(image) != (1280, 640):
            raise ValueError("Chrome did not render the expected 1280 × 640 image.")
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(image, destination)
    print(destination)


if __name__ == "__main__":
    main()
