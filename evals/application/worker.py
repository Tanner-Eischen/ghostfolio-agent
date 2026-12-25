"""One-shot dashboard worker. Only the scripted adapter is available here."""

import asyncio
import json
import os
import sys
from pathlib import Path


def main():
    from src.utils import config

    # Never inherit server .env values, even when run from a developer checkout.
    target = Path(os.environ["DATA_DIR"])
    config._ENV_FILE = target / "unused"
    config.Settings.model_config["env_file"] = None
    config.get_settings.cache_clear()
    from evals.application.cases import cases
    from evals.application.runner import run

    report = asyncio.run(run(cases(), verification=json.load(sys.stdin)))
    (target / "report.json").write_text(json.dumps(report, allow_nan=False), encoding="utf-8")


if __name__ == "__main__":
    main()
