"""Imprime un borrador macro interno por stdout; no envía ni programa correo.

Desde data-engine: python -m scripts.preview_macro_weekly
"""

import asyncio
from datetime import datetime
from zoneinfo import ZoneInfo

from app.services.macro_weekly_preview import build_weekly_preview


def main() -> None:
    today_et = datetime.now(ZoneInfo("America/New_York")).date()
    print(asyncio.run(build_weekly_preview(today_et)), end="")


if __name__ == "__main__":
    main()
