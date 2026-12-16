"""In-app replay: run the benchmark cases through the real analysis engine and report accuracy (the same check `omni replay` does)."""
from __future__ import annotations

import json
import sys

from manthan_api.cli import main

if __name__ == "__main__":
    sys.exit(main(["replay"]))
_ = json
