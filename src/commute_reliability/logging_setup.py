from __future__ import annotations

import logging
import logging.config
from pathlib import Path

from commute_reliability.config import Settings


def configure_logging(settings: Settings) -> None:
    log_path = Path(settings.logging.file_path)
    log_path.parent.mkdir(parents=True, exist_ok=True)

    logging.config.dictConfig(
        {
            "version": 1,
            "disable_existing_loggers": False,
            "formatters": {
                "default": {"format": settings.logging.format},
            },
            "handlers": {
                "console": {
                    "class": "logging.StreamHandler",
                    "formatter": "default",
                    "level": settings.logging.level,
                },
                "file": {
                    "class": "logging.FileHandler",
                    "formatter": "default",
                    "level": settings.logging.level,
                    "filename": str(log_path),
                    "encoding": "utf-8",
                },
            },
            "root": {
                "handlers": ["console", "file"],
                "level": settings.logging.level,
            },
        }
    )

