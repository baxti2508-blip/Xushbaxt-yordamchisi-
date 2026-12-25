"""Produce an empty working register offline, never reading a live bot database."""
from pathlib import Path
import sqlite3
import sys
from registry import Store, report

if __name__ == "__main__":
    path = Path(sys.argv[1] if len(sys.argv) > 1 else "GREEN_TOWER_270.xlsx")
    db = sqlite3.connect(":memory:")
    try:
        data = report.export(Store(db, -777, 10))
    finally:
        db.close()
    with path.open("xb") as f:
        f.write(data)
    print(path)
