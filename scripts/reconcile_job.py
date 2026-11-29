"""Acknowledge an uncertain dispatch after checking its provider history."""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.store import ROOT, Store

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("job_id")
parser.add_argument(
    "--note", required=True, help="What the operator verified with the provider"
)
args = parser.parse_args()
if not args.note.strip() or len(args.note) > 300:
    parser.error("Supply a brief reconciliation note, up to 300 characters.")
store = Store(os.getenv("STUDIO_DATA_DIR", ROOT / ".data"))
with store.connection(True) as db:
    changed = db.execute(
        "UPDATE jobs SET state='reconciled',message=? WHERE id=? AND state='uncertain'",
        ("Operator verified: " + args.note.strip(), args.job_id),
    )
    if changed.rowcount != 1:
        parser.error("No uncertain job matched this ID.")
print("Reconciled. A new take requires a new render request.")
