# -*- coding: utf-8 -*-
"""生命读经书名别名表：以 scripture BOOK_MAP / STD_ORDER 为唯一书卷来源，对齐 66 标准简称。

合卷：撒上/撒下→撒母耳记生命读经；王上/下→列王纪；代上/下→历代志。
歧义裸名（约翰/哥林多/…）不入 aliases，列入 ambiguous。
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

# 用户给定 66 简称 → 英文简称（报告/覆盖用）
STD66_ABBR_EN: list[tuple[str, str]] = [
    ("创", "Gen."),
    ("出", "Exo."),
    ("利", "Lev."),
    ("民", "Num."),
    ("申", "Deut."),
    ("书", "Josh."),
    ("士", "Judg."),
    ("得", "Ruth."),
    ("撒上", "1Sam."),
    ("撒下", "2Sam."),
    ("王上", "1Kings"),
    ("王下", "2Kings"),
    ("代上", "1Chron."),
    ("代下", "2Chron."),
    ("拉", "Ezra"),
    ("尼", "Neh."),
    ("斯", "Esth."),
    ("伯", "Job"),
    ("诗", "Psa."),
    ("箴", "Prov."),
    ("传", "Eccl."),
    ("歌", "S.S."),
    ("赛", "Isa."),
    ("耶", "Jer."),
    ("哀", "Lam."),
    ("结", "Ezek."),
    ("但", "Dan."),
    ("何", "Hosea"),
    ("珥", "Joel"),
    ("摩", "Amos"),
    ("俄", "Obad."),
    ("拿", "Jonah"),
    ("弥", "Micah"),
    ("鸿", "Nahum"),
    ("哈", "Hab."),
    ("番", "Zeph."),
    ("该", "Hag."),
    ("亚", "Zech."),
    ("玛", "Mal."),
    ("太", "Matt."),
    ("可", "Mark"),
    ("路", "Luke"),
    ("约", "John"),
    ("徒", "Acts"),
    ("罗", "Rom."),
    ("林前", "1Cor."),
    ("林后", "2Cor."),
    ("加", "Gal."),
    ("弗", "Eph."),
    ("腓", "Phil."),
    ("西", "Col."),
    ("帖前", "1Thes."),
    ("帖后", "2Thes."),
    ("提前", "1Tim."),
    ("提后", "2Tim."),
    ("多", "Titus"),
    ("门", "Philem."),
    ("来", "Heb."),
    ("雅", "James"),
    ("彼前", "1Pet."),
    ("彼后", "2Pet."),
    ("约壹", "1John"),
    ("约贰", "2John"),
    ("约叁", "3John"),
    ("犹", "Jude"),
    ("启", "Rev."),
]

# 合卷：圣经上下卷简称 → 已有生命读经合卷名
_COMBINED_STD_TO_LIFE: dict[str, str] = {
    "撒上": "撒母耳记生命读经",
    "撒下": "撒母耳记生命读经",
    "王上": "列王纪生命读经",
    "王下": "列王纪生命读经",
    "代上": "历代志生命读经",
    "代下": "历代志生命读经",
}

# 合卷全称写法 → 合卷生命读经
_COMBINED_FULL_TO_LIFE: dict[str, str] = {
    "撒母耳记上": "撒母耳记生命读经",
    "撒母耳记下": "撒母耳记生命读经",
    "列王纪上": "列王纪生命读经",
    "列王纪下": "列王纪生命读经",
    "列王记上": "列王纪生命读经",
    "列王记下": "列王纪生命读经",
    "历代志上": "历代志生命读经",
    "历代志下": "历代志生命读经",
}

# 一个简称/裸名对应多本书 → 不入 aliases（现有 ambiguous 机制）
DEFAULT_AMBIGUOUS: list[str] = [
    "约翰",  # 福音 / 一二三书
    "哥林多",  # 前后
    "帖撒罗尼迦",  # 前后
    "提摩太",  # 前后
    "彼得",  # 前后
    "耶利米",  # 书 / 哀歌
    "林",  # 林前 / 林后
]

# 约翰书信卷号异体（仅 life；经文侧刻意不把「约一」当书名）
_JOHN_EPISTLE_EXTRA: dict[str, list[str]] = {
    "约壹": ["约一", "约翰一书", "约翰壹书", "约一书"],
    "约贰": ["约二", "约翰二书", "约翰贰书", "约二书"],
    "约叁": ["约三", "约翰三书", "约翰叁书", "约三书", "约参"],
}

# 哥林多前/后书「一书/二书」写法（避免「…一书」只吃到「书」→约书亚）
_CORINTHIAN_EXTRA: dict[str, list[str]] = {
    "林前": ["哥林多一书", "哥前"],
    "林后": ["哥林多二书", "哥后"],
}

# 3.0 无「弗所书」——明确排除
_EXCLUDED_ALIASES = frozenset({"弗所书", "弗所"})


def _backend_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _life_books_path() -> Path:
    return _backend_root().parents[0] / "data" / "lookups" / "life_books.json"


def _aliases_json_path() -> Path:
    return _backend_root() / "config" / "life_book_aliases.json"


def _strip_book_suffix(name: str) -> list[str]:
    """全称去掉末尾 书/记/纪/福音/录（单字结果不要；约翰一 类不要）。"""
    out: list[str] = []
    for suf in ("福音", "行传", "书", "记", "纪", "录"):
        if name.endswith(suf) and len(name) > len(suf):
            bare = name[: -len(suf)]
            if len(bare) < 2:
                continue
            if bare[-1] in "一二三壹贰叁参上下":
                continue
            if bare not in out:
                out.append(bare)
    return out


def _longest_full_for_std(std: str) -> str:
    from scripture.vendor_get_vers_v21 import BOOK_MAP

    cands = [k for k, v in BOOK_MAP.items() if v == std and len(k) > len(std)]
    if not cands:
        cands = [k for k, v in BOOK_MAP.items() if v == std]
    if not cands:
        return std
    # 优先带书/记/福音的全称
    cands.sort(key=lambda x: (0 if any(x.endswith(s) for s in ("书", "记", "纪", "福音", "传", "篇", "歌", "言")) else 1, -len(x)))
    return cands[0]


def life_canonical_for_std(std: str, life_titles: set[str]) -> Optional[str]:
    """标准简称 → 已有 life_books 全称；无则 None。"""
    if std in _COMBINED_STD_TO_LIFE:
        c = _COMBINED_STD_TO_LIFE[std]
        return c if c in life_titles else None
    full = _longest_full_for_std(std)
    if full in _COMBINED_FULL_TO_LIFE:
        c = _COMBINED_FULL_TO_LIFE[full]
        return c if c in life_titles else None
    # 雅歌
    if full == "雅歌" or std == "歌":
        c = "雅歌生命读经"
        return c if c in life_titles else None
    # 箴言/诗篇 无「书」
    for cand in (f"{full}生命读经", f"{full}书生命读经"):
        if cand in life_titles:
            return cand
    # 列王记 vs 列王纪
    if "列王记" in full:
        alt = full.replace("列王记", "列王纪") + ("生命读经" if not full.endswith("生命读经") else "")
        if not alt.endswith("生命读经"):
            alt = f"{full.replace('列王记', '列王纪')}生命读经"
        if alt in life_titles:
            return alt
    return None


def _load_life_titles() -> set[str]:
    path = _life_books_path()
    if not path.is_file():
        return set()
    rows = json.loads(path.read_text(encoding="utf-8"))
    return {str(r.get("book_title") or "").strip() for r in rows if r.get("book_title")}


def build_life_alias_table() -> dict[str, Any]:
    """从 BOOK_MAP + life_books 生成别名表（不手写第二套书卷）。"""
    from scripture.vendor_get_vers_v21 import BOOK_MAP, STD_ORDER

    life_titles = _load_life_titles()
    ambiguous = set(DEFAULT_AMBIGUOUS)

    # canon → aliases
    by_canon: dict[str, set[str]] = {t: {t} for t in life_titles}
    base_of: dict[str, str] = {}
    for t in life_titles:
        base = t[: -len("生命读经")] if t.endswith("生命读经") else t
        base_of[t] = base
        by_canon[t].add(base)
        for bare in _strip_book_suffix(base):
            if bare not in ambiguous:
                by_canon[t].add(bare)

    # 每个标准简称挂到对应 life canon
    for std in STD_ORDER:
        canon = life_canonical_for_std(std, life_titles)
        if not canon:
            continue
        by_canon.setdefault(canon, set()).add(std)
        # BOOK_MAP 中指向该 std 的写法（排除歧义裸名与禁写）
        for alias, s2 in BOOK_MAP.items():
            if s2 != std:
                continue
            if alias in ambiguous or alias in _EXCLUDED_ALIASES:
                continue
            # 上下卷全称改挂合卷
            if alias in _COMBINED_FULL_TO_LIFE:
                c2 = _COMBINED_FULL_TO_LIFE[alias]
                by_canon.setdefault(c2, set()).add(alias)
                continue
            by_canon[canon].add(alias)
            for bare in _strip_book_suffix(alias):
                if bare not in ambiguous and bare not in _EXCLUDED_ALIASES:
                    by_canon[canon].add(bare)

    # 约翰书信异体
    for std, extras in _JOHN_EPISTLE_EXTRA.items():
        canon = life_canonical_for_std(std, life_titles)
        if not canon:
            continue
        for a in extras:
            if a not in ambiguous:
                by_canon[canon].add(a)

    # 哥林多一书/二书
    for std, extras in _CORINTHIAN_EXTRA.items():
        canon = life_canonical_for_std(std, life_titles)
        if not canon:
            continue
        for a in extras:
            if a not in ambiguous:
                by_canon[canon].add(a)

    # 合卷额外：撒上/王上… 已在 std 循环；补 列王记 等同形
    for full, canon in _COMBINED_FULL_TO_LIFE.items():
        if canon in by_canon:
            by_canon[canon].add(full)

    # 常见 记/纪
    if "列王纪生命读经" in by_canon:
        by_canon["列王纪生命读经"].update({"列王记", "列王纪", "列王"})

    books: list[dict[str, Any]] = []
    for canon in sorted(by_canon.keys()):
        aliases = sorted(
            {a for a in by_canon[canon] if a and a not in _EXCLUDED_ALIASES and a not in ambiguous},
            key=lambda x: (-len(x), x),
        )
        books.append(
            {
                "canonical": canon,
                "base": base_of.get(canon) or canon.replace("生命读经", ""),
                "aliases": aliases,
            }
        )

    return {
        "_comment": "生命读经书卷别名：由 retrieval.life_alias_table 自 BOOK_MAP+life_books 生成；歧义裸名不入表。",
        "ambiguous": sorted(ambiguous),
        "books": books,
    }


def write_life_alias_json(path: Optional[Path] = None) -> Path:
    path = path or _aliases_json_path()
    data = build_life_alias_table()
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


@lru_cache(maxsize=1)
def load_built_pairs() -> tuple[list[tuple[str, str]], frozenset[str]]:
    """别名→canonical；长度降序。优先读 JSON（生成物），结构与 build 一致。"""
    path = _aliases_json_path()
    raw = json.loads(path.read_text(encoding="utf-8"))
    pairs: list[tuple[str, str]] = []
    for row in raw.get("books") or []:
        canon = str(row.get("canonical") or "").strip()
        if not canon:
            continue
        for a in row.get("aliases") or []:
            al = str(a or "").strip()
            if al:
                pairs.append((al, canon))
    pairs.sort(key=lambda kv: (-len(kv[0]), kv[0]))
    ambiguous = frozenset(str(x).strip() for x in (raw.get("ambiguous") or []) if str(x).strip())
    return pairs, ambiguous
