"""Unpack the official competition dataset into data/raw/.

    python src/ingestion/download_raw.py path/to/dataset.zip      # the zip you downloaded from the competition page

The data belongs to the organisers. It is not in this repository, and this script does not contain a link to it.
"""
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from src.config import RAW_DIR  # noqa: E402
from src.ingestion.load_raw import RAW_FILES  # noqa: E402

if __name__ == "__main__":
    if len(sys.argv) != 2 or not Path(sys.argv[1]).is_file():
        sys.exit(__doc__)
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    found = set()
    with zipfile.ZipFile(sys.argv[1]) as z:
        for m in z.namelist():
            name = Path(m).name
            if name in RAW_FILES:                       # only the known file names, so nothing can be written elsewhere
                (RAW_DIR / name).write_bytes(z.read(m))
                found.add(name)
                print("  ->", RAW_DIR / name)
    missing = sorted(set(RAW_FILES) - found)
    sys.exit(f"missing in the zip: {', '.join(missing)}" if missing else 0)
