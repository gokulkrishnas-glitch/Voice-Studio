"""Run the read-only provider health probe. Disclose only allowlisted fields."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.provider import ProviderFailure, VoiceDirector

try:
    print(json.dumps(VoiceDirector().health(), indent=2))
except (ValueError, ProviderFailure) as exc:
    print(str(exc), file=sys.stderr)
    raise SystemExit(1)
