"""Konstanten für das Dashboard."""

import os
from pathlib import Path
from zoneinfo import ZoneInfo

BERLIN = ZoneInfo("Europe/Berlin")


def _read_version() -> str:
    """Liest die Version aus der vom Deploy geschriebenen VERSION-Datei.

    Gibt einen leeren String zurück, wenn die Datei fehlt (z. B. in der
    Entwicklungsumgebung). Im Betrieb schreibt ``install.sh`` die Datei und
    bricht ab, wenn sie nicht ermittelbar ist.
    """
    path = Path(os.environ.get("SMARTHOME_VERSION_FILE", "/opt/otterpi-smarthome/VERSION"))
    try:
        raw = path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    return f"v{raw}" if raw else ""


VERSION = _read_version()

TIME_RANGES = {
    "24h": 24,
    "48h": 48,
    "7d": 7 * 24,
    "14d": 14 * 24,
    "30d": 30 * 24,
    "90d": 90 * 24,
    "365d": 365 * 24,  # Funktionalität bleibt, Button wird ausgeblendet
}

VISIBLE_TIME_RANGES = (
    ("24h", "24h"),
    ("48h", "48h"),
    ("7d", "7d"),
    ("14d", "14d"),
    ("30d", "30d"),
    ("90d", "90d"),
)

SENSOR_COLORS = [
    "#fb923c",  # Orange
    "#38bdf8",  # Hellblau
    "#a78bfa",  # Violett
    "#34d399",  # Grün
    "#f472b6",  # Pink
    "#fbbf24",  # Gelb
    "#22d3ee",  # Cyan
    "#f87171",  # Rot
    "#a3e635",  # Limette
    "#c084fc",  # Lila
]

HUMIDITY_COLORS = [
    "#38bdf8",  # Hellblau (Standard)
    "#a78bfa",  # Violett
    "#34d399",  # Grün
    "#f472b6",  # Pink
    "#22d3ee",  # Cyan
    "#fbbf24",  # Gelb
    "#f87171",  # Rot
    "#a3e635",  # Limette
    "#c084fc",  # Lila
    "#fb923c",  # Orange
]
