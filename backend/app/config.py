from __future__ import annotations
import os
from pathlib import Path

PROJECT_NAME = "印程"
DB_PATH = Path(os.environ.get("INKRUN_DB", "data/inkrun.db"))

# 剔除收口落点：两档各一目录，剔除/召回必须把状态写进去（接线），
# 目录内容与暂存匣、可开打集合一一对得上。
BASE_DIR = Path(__file__).resolve().parents[2]
ERASE_DROP_DIR = Path(
    os.environ.get("INKRUN_ERASE_DROP", str(BASE_DIR / "queue_erase_drop"))
)
ERASE_PARK_DIR = Path(
    os.environ.get("INKRUN_ERASE_PARK", str(BASE_DIR / "queue_erase_park"))
)
