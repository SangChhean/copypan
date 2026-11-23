# -*- coding: utf-8 -*-
"""从 BOOK_MAP + life_books 重新生成 config/life_book_aliases.json。"""
from __future__ import annotations

import sys
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[1] / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from retrieval.life_alias_table import write_life_alias_json  # noqa: E402


def main() -> int:
    path = write_life_alias_json()
    print("WROTE", path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
