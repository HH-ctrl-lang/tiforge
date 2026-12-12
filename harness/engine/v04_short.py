"""Budgeted online capture for the v04 requirements-routing presentation."""

import os
from pathlib import Path
from subprocess import TimeoutExpired
from time import monotonic
from urllib.parse import parse_qs, urlsplit

from . import v01, v02
from ..core.common import read_object


DEVELOPMENT = v02.CASES / "online-short-v17.jsonl"
TARGET = "HOLD-AUTO-01"
STAGE_SECONDS = 9 * 60
CASE_SECONDS = 360


def runtime_version():
    url = os.environ.get("AGENTARTS_API_URL", "").strip()
    if not url:
        settings = v02.CASES.parents[1] / "logging" / "config" / "runtime.local.json"
        if settings.is_file():
            url = read_object(settings).get("api_url", "")
    versions = parse_qs(urlsplit(url).query).get("version", [])
    return versions[0] if len(versions) == 1 and versions[0].isdecimal() else None


def capture_with_deadline():
    deadline = monotonic() + STAGE_SECONDS

    def capture(archive, case_file, case_id, version, *, harness_version):
        ids = list(v02.load_cases(case_file))

        def one(key):
            remaining = deadline - monotonic()
            if remaining <= 0:
                return 2
            try:
                return v01.capture(archive, case_file, key, version,
                                   harness_version=harness_version, timeout=remaining,
                                   capture_seconds=CASE_SECONDS)
            except TimeoutExpired:
                return 2

        statuses = [one(key) for key in ids]
        if monotonic() >= deadline:
            raise ValueError(f"精简线上阶段达到 9 分钟采集上限。已完成的运行保留在 {archive.resolve()}。")
        return max(statuses)

    return capture
