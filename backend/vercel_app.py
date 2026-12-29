"""Vercel entrypoint. Always enable the fail-closed cloud protections."""
import os

os.environ["REPAIRFLOW_CLOUD"] = "true"

from .main import app  # noqa: E402
