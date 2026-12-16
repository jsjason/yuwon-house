"""두 실행 사이 매물 변동 감지.

- 기본 키는 네이버 매물번호(articleNo). 네이버가 여러 중개사가 올린 같은 집을 이미
  한 줄로 묶어 주지만, 중개사마다 방향 등을 다르게 입력하면 묶이지 않는다.
- 중개사가 매물을 내렸다 다시 올리면 번호만 바뀐다. 이것을 "사라짐 + 신규"로 세지 않도록,
  사라진 매물과 새 매물이 같은 동·면적이고 (같은 층 숫자 또는 비슷한 설명) 이면 "재등록"으로 본다.
  다른 중개사가 같은 집을 새로 올린 경우도 집 기준으로는 계속 시장에 있으므로 같이 재등록으로 묶인다.
"""

from __future__ import annotations

import difflib
import re

DESC_SIMILAR = 0.6


def _norm(text: str) -> str:
    return re.sub(r"[\s\W_]+", "", text or "")


def similarity(a: str, b: str) -> float:
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return 0.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def _same_unit_candidate(g: dict, n: dict) -> float | None:
    """같은 집일 가능성 점수(높을수록 확실). 아니면 None."""
    if g.get("building") != n.get("building"):
        return None
    if abs((g.get("area2") or 0) - (n.get("area2") or 0)) > 0.5:
        return None
    sim = similarity(g.get("desc", ""), n.get("desc", ""))
    if g.get("floorNum") is not None and g.get("floorNum") == n.get("floorNum"):
        return 1.0 + sim
    if g.get("floor") == n.get("floor") and sim >= DESC_SIMILAR:
        return sim
    return None


def diff(prev: list[dict], cur: list[dict]) -> dict:
    pm = {l["articleNo"]: l for l in prev}
    cm = {l["articleNo"]: l for l in cur}
    new = [cm[k] for k in cm.keys() - pm.keys()]
    gone = [pm[k] for k in pm.keys() - cm.keys()]
    changed = [(pm[k], cm[k]) for k in cm.keys() & pm.keys() if pm[k].get("price") != cm[k].get("price")]

    relisted = []
    for g in sorted(gone, key=lambda x: x["articleNo"]):
        scored = [(s, n) for n in new if (s := _same_unit_candidate(g, n)) is not None]
        if not scored:
            continue
        _, n = max(scored, key=lambda t: t[0])
        relisted.append((g, n))
        new.remove(n)
    for g, _ in relisted:
        gone.remove(g)

    return {"new": new, "gone": gone, "changed": changed, "relisted": relisted}


def in_range(price: int | None, lo: int, hi: int) -> bool:
    return price is not None and lo <= price <= hi


def filter_range(d: dict, lo: int, hi: int) -> dict:
    """관심 가격대에 걸친 변동만."""
    return {
        "new": [n for n in d["new"] if in_range(n.get("price"), lo, hi)],
        "gone": [g for g in d["gone"] if in_range(g.get("price"), lo, hi)],
        "changed": [(a, b) for a, b in d["changed"] if in_range(a.get("price"), lo, hi) or in_range(b.get("price"), lo, hi)],
        "relisted": [(a, b) for a, b in d["relisted"] if in_range(a.get("price"), lo, hi) or in_range(b.get("price"), lo, hi)],
    }
