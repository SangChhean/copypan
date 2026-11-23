# -*- coding: utf-8 -*-
"""读经加载时修正：按 config/reading_corrections.json，前提不满足则跳过。

修正先于补充合并；不改 reading_json 磁盘文件。
"""
from __future__ import annotations

import copy
import json
import logging
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

_LOCK = threading.RLock()
# root_key → CorrectionPlan
_PLAN_CACHE: dict[str, "CorrectionPlan"] = {}


def clear_correction_caches() -> None:
    with _LOCK:
        _PLAN_CACHE.clear()


def _config_path() -> Path:
    return Path(__file__).resolve().parents[1] / "config" / "reading_corrections.json"


def load_corrections_config() -> dict[str, Any]:
    path = _config_path()
    if not path.is_file():
        return {"corrections": []}
    return json.loads(path.read_text(encoding="utf-8"))


def soft_title_for_corr(t: str) -> str:
    """去「第N篇」、空白标点，着/著统一为着。"""
    s = str(t or "").strip()
    s = re.sub(r"^第[0-9一二三四五六七八九十百零〇两]+篇", "", s)
    s = s.replace(" ", "").replace("\u3000", "")
    s = s.replace("著", "着")
    for a, b in (
        ("─", "—"),
        ("–", "—"),
        ("－", "—"),
        ("-", "—"),
        ("﹣", "—"),
    ):
        s = s.replace(a, b)
    s = re.sub(r"[—\-·・\.。，、；：:（）\(\)【】\[\]]", "", s)
    return s


def normalize_dash(t: str) -> str:
    s = str(t or "")
    for a in ("─", "–", "－", "-", "﹣", "—"):
        s = s.replace(a, "—")
    return s


def _title_from_doc(doc: dict[str, Any]) -> str:
    t = str(doc.get("message_title") or "").strip()
    if t:
        return t
    for b in doc.get("blocks") or []:
        if isinstance(b, dict) and b.get("type") == "title":
            return str(b.get("zh") or "").strip()
    return ""


def _read_raw_feast(main: Path, mid: str) -> Optional[dict[str, Any]]:
    path = Path(main) / "feasts" / f"{mid}.json"
    if not path.is_file():
        return None
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return d if isinstance(d, dict) else None


def _list_message_numbers(main: Path, year: int, code: str) -> list[int]:
    feast_dir = Path(main) / "feasts"
    if not feast_dir.is_dir():
        return []
    out: list[int] = []
    prefix = f"feasts_{int(year)}-{code}_"
    for p in feast_dir.glob(f"{prefix}*.json"):
        stem = p.stem  # feasts_Y-code_N
        try:
            n = int(stem.rsplit("_", 1)[-1])
        except ValueError:
            continue
        out.append(n)
    return sorted(out)


def _conference_name(main: Path, year: int, code: str) -> str:
    nums = _list_message_numbers(main, year, code)
    if not nums:
        return ""
    doc = _read_raw_feast(main, f"feasts_{year}-{code}_{nums[0]}")
    if not doc:
        return ""
    return str(doc.get("conference_name") or "")


@dataclass
class CorrectionDecision:
    id: str
    name: str
    applied: bool
    reason: str = ""


@dataclass
class CorrectionPlan:
    """某主站 root 下已评估的修正计划。"""

    root: str
    decisions: list[CorrectionDecision] = field(default_factory=list)
    # corr1
    ftta_2010_renumber: bool = False
    # corr2: discard main 2018-is (load from supplement)
    discard_main_keys: set[tuple[int, str]] = field(default_factory=set)
    logged: bool = False

    @property
    def applied_names(self) -> list[str]:
        return [d.name for d in self.decisions if d.applied]

    @property
    def skipped_pairs(self) -> list[tuple[str, str]]:
        return [(d.name, d.reason) for d in self.decisions if not d.applied]

    def fingerprint(self) -> str:
        parts = []
        for d in self.decisions:
            parts.append(f"{d.id}:{'1' if d.applied else '0'}")
        return ",".join(parts)


def _eval_ftta_2010(main: Path, params: dict[str, Any]) -> tuple[bool, str]:
    src_y = int(params.get("src_year") or 2009)
    src_c = str(params.get("src_code") or "ftta-f")
    src_n = int(params.get("src_message") or 16)
    dst_y = int(params.get("dst_year") or 2010)
    dst_c = str(params.get("dst_code") or "ftta-s")
    want_src = int(params.get("expected_src_count") or 16)
    want_dst = int(params.get("expected_dst_count") or 16)
    title_contains = normalize_dash(str(params.get("src_title_contains") or ""))
    prefix = str(params.get("dst_first_title_prefix") or "第十七篇")

    src_nums = _list_message_numbers(main, src_y, src_c)
    dst_nums = _list_message_numbers(main, dst_y, dst_c)
    if len(src_nums) != want_src:
        return False, f"{src_y}-{src_c} 篇数={len(src_nums)}（期望 {want_src}）"
    if len(dst_nums) != want_dst:
        return False, f"{dst_y}-{dst_c} 篇数={len(dst_nums)}（期望 {want_dst}）"
    if src_n not in src_nums:
        return False, f"{src_y}-{src_c} 无 #{src_n}"
    if 1 not in dst_nums:
        return False, f"{dst_y}-{dst_c} 无 #1"

    src_doc = _read_raw_feast(main, f"feasts_{src_y}-{src_c}_{src_n}")
    if not src_doc:
        return False, f"无法读取 {src_y}-{src_c}#{src_n}"
    src_title = normalize_dash(_title_from_doc(src_doc))
    if title_contains and title_contains not in src_title:
        return False, f"{src_y}-{src_c}#{src_n} 篇题不含期望片段"

    dst_doc = _read_raw_feast(main, f"feasts_{dst_y}-{dst_c}_1")
    if not dst_doc:
        return False, f"无法读取 {dst_y}-{dst_c}#1"
    dst_title = _title_from_doc(dst_doc)
    if not dst_title.startswith(prefix):
        return False, f"{dst_y}-{dst_c}#1 篇题不以「{prefix}」开头（已是官网状态或已改）"
    return True, ""


def _eval_is_2018(main: Path, params: dict[str, Any]) -> tuple[bool, str]:
    y = int(params.get("year") or 2018)
    code = str(params.get("code") or "is")
    cy = int(params.get("compare_year") or 2017)
    cc = str(params.get("compare_code") or "is")
    want = int(params.get("expected_count") or 8)

    nums_a = _list_message_numbers(main, y, code)
    nums_b = _list_message_numbers(main, cy, cc)
    if len(nums_a) != want:
        return False, f"{y}-{code} 篇数={len(nums_a)}（期望 {want}）"
    if len(nums_b) != want:
        return False, f"{cy}-{cc} 篇数={len(nums_b)}（期望 {want}）"
    if sorted(nums_a) != list(range(1, want + 1)) or sorted(nums_b) != list(range(1, want + 1)):
        return False, f"{y}/{cy} 篇号集合不是 1..{want}"

    for n in range(1, want + 1):
        da = _read_raw_feast(main, f"feasts_{y}-{code}_{n}")
        db = _read_raw_feast(main, f"feasts_{cy}-{cc}_{n}")
        if not da or not db:
            return False, f"缺文件 {y}/{cy} #{n}"
        sa = soft_title_for_corr(_title_from_doc(da))
        sb = soft_title_for_corr(_title_from_doc(db))
        if not sa or sa != sb:
            return False, f"{y}-{code}#{n} 与 {cy}-{cc}#{n} 篇题不同（主站已非重复）"
    return True, ""


def evaluate_corrections(main: Path) -> CorrectionPlan:
    """评估前提；结果按 main root 缓存。"""
    main = Path(main)
    key = str(main.resolve()) if main.exists() else str(main)
    with _LOCK:
        hit = _PLAN_CACHE.get(key)
        if hit is not None:
            return hit

    cfg = load_corrections_config()
    plan = CorrectionPlan(root=key)
    for item in cfg.get("corrections") or []:
        if not isinstance(item, dict):
            continue
        cid = str(item.get("id") or "")
        name = str(item.get("name") or cid)
        typ = str(item.get("type") or "")
        if not item.get("enabled", True):
            plan.decisions.append(CorrectionDecision(cid, name, False, "enabled=false"))
            continue
        params = item.get("params") or {}
        if typ == "ftta_2010_renumber":
            ok, reason = _eval_ftta_2010(main, params)
            plan.decisions.append(CorrectionDecision(cid, name, ok, reason))
            if ok:
                plan.ftta_2010_renumber = True
        elif typ == "is_2018_replace":
            ok, reason = _eval_is_2018(main, params)
            plan.decisions.append(CorrectionDecision(cid, name, ok, reason))
            if ok:
                plan.discard_main_keys.add(
                    (int(params.get("year") or 2018), str(params.get("code") or "is"))
                )
        else:
            plan.decisions.append(CorrectionDecision(cid, name, False, f"未知 type={typ}"))

    with _LOCK:
        _PLAN_CACHE[key] = plan
    return plan


def log_correction_plan(plan: CorrectionPlan, *, also_print: bool = False) -> None:
    """进程内每个 root 只打一行。"""
    if plan.logged:
        return
    applied = plan.applied_names
    skipped = [f"{n}（{r}）" if r else n for n, r in plan.skipped_pairs]
    msg = f"reading_corrections: 已应用={applied or []}；跳过={skipped or []}"
    logger.info(msg)
    # 主站默认目录：也打 stdout，方便本地服务/首次加载看见
    do_print = also_print
    if not do_print:
        try:
            from config.settings import get_settings

            configured = Path(get_settings(require_runtime=False).reading_json_dir).resolve()
            do_print = Path(plan.root).resolve() == configured
        except Exception:
            do_print = False
    if do_print:
        print(msg, flush=True)
    plan.logged = True


def apply_corrections_to_index(
    out: dict[tuple[int, str], Any],
    plan: CorrectionPlan,
) -> None:
    """就地调整 (year,code) → FeastConferenceInfo.message_numbers。"""
    if plan.ftta_2010_renumber:
        src = out.get((2009, "ftta-f"))
        dst = out.get((2010, "ftta-s"))
        if src is not None:
            src.message_numbers.discard(16)
        if dst is not None:
            dst.message_numbers.add(17)
            # 保证 1..16 仍在（物理文件存在）
            for n in range(1, 17):
                dst.message_numbers.add(n)

    for y, code in plan.discard_main_keys:
        info = out.get((y, code))
        if info is not None:
            info.message_numbers.clear()


def should_discard_main_file(plan: CorrectionPlan, year: int, code: str) -> bool:
    return (int(year), str(code)) in plan.discard_main_keys


def resolve_load_source(
    plan: CorrectionPlan,
    mid: str,
    *,
    main: Path,
) -> tuple[Optional[str], Optional[dict[str, Any]]]:
    """返回 (physical_mid_to_read_from_main, rewrite_meta_or_None)。

    - physical mid None 且 rewrite None → 不走修正特殊路径（正常 main/supp）
    - physical mid 有值 → 从 main 读该 physical 文件，再按 rewrite 改身份
    - 若应丢弃且无 rewrite：调用方应跳过 main
    """
    m = re.match(r"^feasts_(\d+)-(.+)_(\d+)$", mid)
    if not m:
        return None, None
    year, code, mn = int(m.group(1)), m.group(2), int(m.group(3))

    if plan.ftta_2010_renumber:
        # 2009-ftta-f #16：逻辑上已迁走 → 当作不存在于 main（调用方勿读）
        if year == 2009 and code == "ftta-f" and mn == 16:
            return "__missing__", None
        if year == 2010 and code == "ftta-s":
            dst_name = _conference_name(main, 2010, "ftta-s")
            if mn == 1:
                return "feasts_2009-ftta-f_16", {
                    "id": mid,
                    "year": 2010,
                    "conference_code": "ftta-s",
                    "conference_name": dst_name,
                    "message_number": 1,
                }
            if 2 <= mn <= 17:
                return f"feasts_2010-ftta-s_{mn - 1}", {
                    "id": mid,
                    "year": 2010,
                    "conference_code": "ftta-s",
                    "conference_name": dst_name,
                    "message_number": mn,
                }

    if should_discard_main_file(plan, year, code):
        return "__discard_main__", None

    return None, None


def rewrite_feast_identity(doc: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
    """浅拷贝后改挂身份字段；blocks/篇题文字不改。"""
    out = copy.deepcopy(doc)
    year = int(meta["year"])
    code = str(meta["conference_code"])
    mn = int(meta["message_number"])
    name = str(meta.get("conference_name") or out.get("conference_name") or "")
    mid = str(meta.get("id") or f"feasts_{year}-{code}_{mn}")
    out["id"] = mid
    out["year"] = year
    out["conference_code"] = code
    out["conference_name"] = name
    out["message_number"] = mn
    # 纠正 bread 末几项（若有）
    bread = out.get("bread")
    if isinstance(bread, list) and bread:
        new_bread = []
        for b in bread:
            if not isinstance(b, dict):
                new_bread.append(b)
                continue
            nb = dict(b)
            text = str(nb.get("text") or "")
            ref = str(nb.get("refid") or "")
            if ref.startswith("feasts_") and "-" in ref and not ref.rsplit("_", 1)[-1].isdigit():
                # feasts_Y-code
                if re.match(r"^feasts_\d+-", ref):
                    nb["refid"] = f"feasts_{year}-{code}"
                    if name:
                        nb["text"] = name
            elif text.endswith("年") and re.match(r"^\d{4}年$", text):
                nb["text"] = f"{year}年"
                nb["refid"] = f"feasts_{year}"
            elif re.match(r"^第\d+篇$", text) or text.startswith("第"):
                nb["text"] = f"第{mn}篇"
                nb["refid"] = ""
            new_bread.append(nb)
        out["bread"] = new_bread
    # 迁入 2010 后不再算 2009 文件上的字段
    out.pop("supplement", None)
    return out


def parse_feast_id(mid: str) -> Optional[tuple[int, str, int]]:
    m = re.match(r"^feasts_(\d+)-(.+)_(\d+)$", str(mid or ""))
    if not m:
        return None
    return int(m.group(1)), m.group(2), int(m.group(3))
