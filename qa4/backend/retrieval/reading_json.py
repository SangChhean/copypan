# -*- coding: utf-8 -*-
"""主站 reading_json 加载器：按 id 读篇、现算 level、节期 (年,码) 索引。

目录：QA4_READING_JSON_DIR，默认 {data_dir}/reading_json（含 life/、feasts/、cwwl/、cwwn/）。
不依赖 ES；目录或文件缺失时抛 ReadingJsonError（明确文案），不崩溃。
"""
from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

from retrieval.reading_dujing import block_level


class ReadingJsonError(RuntimeError):
    """reading_json 目录/文件/索引问题。"""


@dataclass
class FeastConferenceInfo:
    year: int
    conference_code: str
    conference_name: str
    message_numbers: set[int] = field(default_factory=set)

    @property
    def is_ftta(self) -> bool:
        c = (self.conference_code or "").lower()
        return c == "ftta" or c.startswith("ftta-")


_CACHE_LOCK = threading.RLock()
_DOC_CACHE: dict[str, dict[str, Any]] = {}
_INDEX_LOCK = threading.RLock()
_FEAST_INDEX: Optional[dict[tuple[int, str], FeastConferenceInfo]] = None
_FEAST_INDEX_KEY: Optional[tuple[str, str]] = None  # (main, supplement)


def default_reading_json_dir(data_dir: Optional[Path] = None) -> Path:
    if data_dir is None:
        from config.settings import get_settings

        data_dir = get_settings().data_dir
    return Path(data_dir) / "reading_json"


def default_reading_supplement_dir(data_dir: Optional[Path] = None) -> Path:
    if data_dir is None:
        from config.settings import get_settings

        data_dir = get_settings().data_dir
    return Path(data_dir) / "reading_json_supplement"


def resolve_reading_json_dir(
    *,
    reading_json_dir: Optional[Path] = None,
    data_dir: Optional[Path] = None,
) -> Path:
    if reading_json_dir is not None:
        return Path(reading_json_dir)
    try:
        from config.settings import get_settings

        s = get_settings()
        override = getattr(s, "reading_json_dir", None)
        if override:
            return Path(override)
        return default_reading_json_dir(Path(s.data_dir))
    except Exception:
        return default_reading_json_dir(data_dir)


def resolve_reading_supplement_dir(
    *,
    supplement_dir: Optional[Path] = None,
    data_dir: Optional[Path] = None,
) -> Optional[Path]:
    """补充目录；不存在则返回 None（不算错误）。"""
    if supplement_dir is not None:
        p = Path(supplement_dir)
        return p if p.is_dir() else None
    try:
        from config.settings import get_settings

        s = get_settings()
        override = getattr(s, "reading_json_supplement_dir", None)
        if override:
            p = Path(override)
            return p if p.is_dir() else None
        p = default_reading_supplement_dir(Path(s.data_dir))
        return p if p.is_dir() else None
    except Exception:
        p = default_reading_supplement_dir(data_dir)
        return p if p.is_dir() else None


def _kind_from_id(msg_id: str) -> str:
    mid = str(msg_id or "").strip()
    if mid.startswith("life_"):
        return "life"
    if mid.startswith("feasts_"):
        return "feasts"
    if mid.startswith("cwwl_"):
        return "cwwl"
    if mid.startswith("cwwn_"):
        return "cwwn"
    return "feasts"


def _subdir_for_id(msg_id: str) -> str:
    return _kind_from_id(msg_id)


def message_filename(msg_id: str) -> str:
    """磁盘文件名：id 中的 # 换成 _（Windows 合法；与汇集 build 约定一致）。"""
    mid = str(msg_id or "").strip().replace("#", "_")
    return f"{mid}.json"


def message_path(root: Path, msg_id: str) -> Path:
    mid = str(msg_id or "").strip()
    return Path(root) / _subdir_for_id(mid) / message_filename(mid)


def _attach_levels(doc: dict[str, Any]) -> dict[str, Any]:
    """读取时定 level：优先块上 src_level（cwwl 源 heading_N），否则现算。

    同一下标的 en 沿用 zh 的 level（写入块上，不改磁盘）。
    """
    kind = str(doc.get("kind") or _kind_from_id(str(doc.get("id") or "")))
    # 文集正文层级算法与生命读经相同（按中文行首编号）
    level_kind = "life" if kind in {"life", "cwwl", "cwwn"} else "feast"
    blocks = doc.get("blocks")
    if not isinstance(blocks, list):
        return doc
    for b in blocks:
        if not isinstance(b, dict):
            continue
        src = b.get("src_level")
        if src is not None and str(src).strip() != "":
            try:
                lv = int(src)
            except (TypeError, ValueError):
                lv = None
        else:
            lv = None
        if lv is None:
            zh = str(b.get("zh") or "")
            en = str(b.get("en") or "")
            es_type = str(b.get("type") or "") or None
            lv = int(block_level(zh=zh, en=en, es_type=es_type, kind=level_kind))
        b["level"] = lv
        # 明示：en 与 zh 同级（便于后续渲染；值相同）
        b["level_en"] = lv
    return doc


def clear_reading_json_caches() -> None:
    with _CACHE_LOCK:
        _DOC_CACHE.clear()
    with _INDEX_LOCK:
        global _FEAST_INDEX, _FEAST_INDEX_KEY
        _FEAST_INDEX = None
        _FEAST_INDEX_KEY = None
    try:
        from retrieval.reading_corrections import clear_correction_caches

        clear_correction_caches()
    except Exception:
        pass


def _read_message_file(path: Path, mid: str) -> dict[str, Any]:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        raise ReadingJsonError(f"reading_json 无法解析 {path.name}：{type(e).__name__}") from e
    if not isinstance(doc, dict):
        raise ReadingJsonError(f"reading_json {path.name} 根节点不是对象")
    if not doc.get("id"):
        doc["id"] = mid
    return _attach_levels(doc)


def _corrections_plan_for_main(main: Path):
    from retrieval.reading_corrections import evaluate_corrections, log_correction_plan

    plan = evaluate_corrections(main)
    log_correction_plan(plan)
    return plan


def load_message(
    msg_id: str,
    *,
    root: Optional[Path] = None,
    supplement_dir: Optional[Path] = None,
    include_supplement: bool = True,
    use_cache: bool = True,
    apply_corrections: bool = True,
) -> dict[str, Any]:
    """按 id 读取一篇 JSON，现算 level。

    先读 root（默认主站 reading_json），再读补充目录；同 id 主站优先。
    修正表先于补充合并应用（见 reading_corrections）。
    include_supplement=False：只读 root（单目录夹具）。
    补充目录不存在：忽略，不报错。
    """
    mid = str(msg_id or "").strip()
    if not mid:
        raise ReadingJsonError("reading_json：消息 id 为空")

    main = Path(root) if root is not None else resolve_reading_json_dir()
    if not main.is_dir():
        raise ReadingJsonError(
            f"reading_json 目录不存在：{main}（可用 QA4_READING_JSON_DIR 配置）"
        )
    supp = None
    if include_supplement:
        if supplement_dir is not None:
            supp = resolve_reading_supplement_dir(supplement_dir=supplement_dir)
        else:
            # 仅当 root 为主站默认目录（或未指定）时自动挂补充；测试夹具 root 不自动挂
            try:
                configured = resolve_reading_json_dir()
                if root is None or Path(main).resolve() == Path(configured).resolve():
                    supp = resolve_reading_supplement_dir()
            except Exception:
                supp = resolve_reading_supplement_dir()
    supp_path = message_path(supp, mid) if supp is not None else None

    plan = None
    physical_mid: Optional[str] = None
    rewrite_meta: Optional[dict[str, Any]] = None
    discard_main = False
    if apply_corrections and mid.startswith("feasts_"):
        from retrieval.reading_corrections import resolve_load_source, rewrite_feast_identity

        plan = _corrections_plan_for_main(main)
        physical_mid, rewrite_meta = resolve_load_source(plan, mid, main=main)
        if physical_mid == "__missing__":
            raise ReadingJsonError(f"reading_json 缺少文件：{mid}.json")
        if physical_mid == "__discard_main__":
            discard_main = True
            physical_mid = None
        elif physical_mid:
            # 从物理文件读，再改挂身份
            pass

    main_path = (
        message_path(main, physical_mid)
        if physical_mid
        else (None if discard_main else message_path(main, mid))
    )
    corr_fp = plan.fingerprint() if plan is not None else "none"
    if main_path is not None and main_path.is_file():
        cache_key = f"corr:{corr_fp}|{mid}|main:{main_path.resolve()}"
    elif supp_path is not None and supp_path.is_file():
        cache_key = f"corr:{corr_fp}|{mid}|supp:{supp_path.resolve()}"
    else:
        cache_key = f"corr:{corr_fp}|miss:{mid}"

    if use_cache:
        with _CACHE_LOCK:
            hit = _DOC_CACHE.get(cache_key)
            if hit is not None:
                return hit

    doc: Optional[dict[str, Any]] = None
    if main_path is not None and main_path.is_file():
        doc = _read_message_file(main_path, physical_mid or mid)
        if rewrite_meta:
            from retrieval.reading_corrections import rewrite_feast_identity

            doc = rewrite_feast_identity(doc, rewrite_meta)
            doc = _attach_levels(doc)
    elif supp_path is not None and supp_path.is_file():
        doc = _read_message_file(supp_path, mid)
    else:
        raise ReadingJsonError(f"reading_json 缺少文件：{mid}.json")
    if use_cache:
        with _CACHE_LOCK:
            _DOC_CACHE[cache_key] = doc
    return doc


def try_load_message(
    msg_id: str,
    *,
    root: Optional[Path] = None,
    use_cache: bool = True,
) -> Optional[dict[str, Any]]:
    try:
        return load_message(msg_id, root=root, use_cache=use_cache)
    except ReadingJsonError:
        return None


def _ingest_feast_dir(
    feast_dir: Path,
    out: dict[tuple[int, str], FeastConferenceInfo],
    *,
    prefer_existing_name: bool = True,
) -> None:
    if not feast_dir.is_dir():
        return
    for p in sorted(feast_dir.glob("*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(d, dict):
            continue
        y = d.get("year")
        code = str(d.get("conference_code") or "").strip()
        if y is None or not code:
            continue
        year = int(y)
        key = (year, code)
        info = out.get(key)
        if info is None:
            info = FeastConferenceInfo(
                year=year,
                conference_code=code,
                conference_name=str(d.get("conference_name") or ""),
            )
            out[key] = info
        elif not prefer_existing_name or not info.conference_name:
            if d.get("conference_name"):
                info.conference_name = str(d.get("conference_name") or "")
        mn = d.get("message_number")
        if mn is not None:
            try:
                info.message_numbers.add(int(mn))
            except (TypeError, ValueError):
                pass


def _supplement_dir_for_root(
    main: Path,
    *,
    root: Optional[Path],
    supplement_dir: Optional[Path],
    include_supplement: bool,
) -> Optional[Path]:
    """与 load_message 一致：仅主站默认 root（或未指定）时自动挂补充；测试夹具不挂。"""
    if not include_supplement:
        return None
    if supplement_dir is not None:
        return resolve_reading_supplement_dir(supplement_dir=supplement_dir)
    try:
        configured = resolve_reading_json_dir()
        if root is None or Path(main).resolve() == Path(configured).resolve():
            return resolve_reading_supplement_dir()
    except Exception:
        return resolve_reading_supplement_dir()
    return None


def build_feast_index(
    root: Optional[Path] = None,
    *,
    supplement_dir: Optional[Path] = None,
    include_supplement: bool = True,
    apply_corrections: bool = True,
) -> dict[tuple[int, str], FeastConferenceInfo]:
    """扫描 feasts/（主站 + 可选补充），建立 (年份, 场次码) → {场名, 篇号集合}。

    修正先于补充合并；篇号集合为并集：主站缺的篇号可由补充补上；
    同 id 读篇时仍主站优先（见 load_message；丢弃主站的场次除外）。
    """
    from retrieval.reading_corrections import apply_corrections_to_index

    out: dict[tuple[int, str], FeastConferenceInfo] = {}
    main = Path(root) if root is not None else resolve_reading_json_dir()
    if not main.is_dir():
        raise ReadingJsonError(
            f"reading_json 目录不存在：{main}（可用 QA4_READING_JSON_DIR 配置）"
        )
    feast_dir = main / "feasts"
    if not feast_dir.is_dir():
        raise ReadingJsonError(f"reading_json 缺少 feasts 子目录：{feast_dir}")
    _ingest_feast_dir(feast_dir, out, prefer_existing_name=True)
    if apply_corrections:
        plan = _corrections_plan_for_main(main)
        apply_corrections_to_index(out, plan)
    supp = _supplement_dir_for_root(
        main,
        root=root,
        supplement_dir=supplement_dir,
        include_supplement=include_supplement,
    )
    if supp is not None:
        _ingest_feast_dir(supp / "feasts", out, prefer_existing_name=True)
    return out


def get_feast_index(
    *,
    root: Optional[Path] = None,
    supplement_dir: Optional[Path] = None,
    include_supplement: bool = True,
    apply_corrections: bool = True,
    force: bool = False,
) -> dict[tuple[int, str], FeastConferenceInfo]:
    main = Path(root) if root is not None else resolve_reading_json_dir()
    supp = _supplement_dir_for_root(
        main,
        root=root,
        supplement_dir=supplement_dir,
        include_supplement=include_supplement,
    )
    corr_fp = "none"
    if apply_corrections:
        try:
            corr_fp = _corrections_plan_for_main(main).fingerprint()
        except Exception:
            corr_fp = "err"
    key = (
        str(main.resolve()) if main.is_dir() else str(main),
        str(supp.resolve()) if supp else "",
        "1" if include_supplement else "0",
        "1" if apply_corrections else "0",
        corr_fp,
    )
    with _INDEX_LOCK:
        global _FEAST_INDEX, _FEAST_INDEX_KEY
        if not force and _FEAST_INDEX is not None and _FEAST_INDEX_KEY == key:
            return _FEAST_INDEX
        _FEAST_INDEX = build_feast_index(
            root,
            supplement_dir=supplement_dir,
            include_supplement=include_supplement,
            apply_corrections=apply_corrections,
        )
        _FEAST_INDEX_KEY = key
        return _FEAST_INDEX


def feast_conferences_for_year(year: int, *, root: Optional[Path] = None) -> list[FeastConferenceInfo]:
    idx = get_feast_index(root=root)
    return [v for (y, _c), v in sorted(idx.items()) if y == int(year)]


def ftta_conferences_for_year(year: int, *, root: Optional[Path] = None) -> list[FeastConferenceInfo]:
    """该年全时间相关场（conference_code 为 ftta / ftta-s / ftta-f）。"""
    return [c for c in feast_conferences_for_year(year, root=root) if c.is_ftta]


def feast_info(year: int, conference_code: str, *, root: Optional[Path] = None) -> Optional[FeastConferenceInfo]:
    return get_feast_index(root=root).get((int(year), str(conference_code)))


@lru_cache(maxsize=1)
def load_feast_code_map() -> dict[str, Any]:
    from config.settings import load_config_json

    return load_config_json("feast_code_map.json")


def month_code_to_conference_codes(month_code: str) -> list[str]:
    mc = str(month_code or "").zfill(2)
    raw = load_feast_code_map().get("month_to_codes") or {}
    codes = raw.get(mc) or []
    return [str(c) for c in codes]


def conference_code_to_month_code(conference_code: str) -> Optional[str]:
    raw = load_feast_code_map().get("code_to_month") or {}
    v = raw.get(str(conference_code or ""))
    return str(v).zfill(2) if v is not None else None


def resolve_feast_message_id(
    year: int,
    month_code: str,
    message_number: int,
    *,
    feast_name: Optional[str] = None,
    root: Optional[Path] = None,
    supplement_dir: Optional[Path] = None,
    include_supplement: bool = True,
) -> tuple[Optional[str], Optional[str]]:
    """月码 → 主站场次码 → id。返回 (id, error_message)。

    优先：year+code 命中且篇号在集合内；多候选时用场名辅助。
    场次不在数据中 → error 文案（由调用方决定是否「当前数据中没有这一场」）。
    """
    codes = month_code_to_conference_codes(month_code)
    if not codes:
        return None, f"month_code {str(month_code).zfill(2)} 无主站场次码映射"
    idx = get_feast_index(
        root=root,
        supplement_dir=supplement_dir,
        include_supplement=include_supplement,
    )
    candidates: list[FeastConferenceInfo] = []
    for code in codes:
        info = idx.get((int(year), code))
        if info:
            candidates.append(info)
    if not candidates:
        # 同月码列表都未命中：该年可能完全无此类型场
        return None, f"当前数据中没有这一场（{year} / {str(month_code).zfill(2)}）"
    chosen = candidates[0]
    if feast_name and len(candidates) > 1:
        want = str(feast_name).strip()
        for c in candidates:
            if c.conference_name == want or want in c.conference_name or c.conference_name in want:
                chosen = c
                break
        # 1998 月码对调：用场名里的春/秋与导出场名对齐
        if "春" in want or "秋" in want:
            for c in candidates:
                if ("春" in want and "春" in c.conference_name) or (
                    "秋" in want and "秋" in c.conference_name
                ):
                    chosen = c
                    break
    mn = int(message_number)
    if chosen.message_numbers and mn not in chosen.message_numbers:
        n = len(chosen.message_numbers)
        return None, f"没有这一篇（只有{n}篇）"
    mid = f"feasts_{int(year)}-{chosen.conference_code}_{mn}"
    return mid, None
