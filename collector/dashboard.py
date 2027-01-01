"""단지 카드 대시보드 (로컬 HTML) — `uv run python -m collector.dashboard`

가장 최근 실행의 매물 + 가장 최근 시세/실거래 + 일별 최저 호가 추이(16억 이하)를
단지별 카드 하나로 묶는다. 단지 기본정보(용적률·준공·세대수)는 네이버에서 받아 캐시한다.
출력: docs/index.html (외부 파일·CDN 없이 한 파일) → GitHub Pages
"""

from __future__ import annotations

import html
import json
import statistics
import sys
import tomllib
from datetime import datetime, timedelta
from pathlib import Path

from collector.collect import KST, NLM_DIR, ROOT, RUNS_DIR
from collector.compare import diff

OUT_DIR = ROOT / "docs"  # GitHub Pages 가 main 브랜치의 /docs 를 사이트로 내보낸다
INFO_CACHE = ROOT / "data" / "complex_info.json"  # 단지 기본정보(용적률 등) 캐시
M2_PER_PYEONG = 3.3058
MAX_PRICE = 160000  # 이보다 비싼 매물(만원)은 대시보드에서 뺀다


def load_runs() -> list[dict]:
    runs = []
    for p in sorted(RUNS_DIR.glob("*/*/*/*.json")):
        try:
            runs.append(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            pass
    return sorted(runs, key=lambda r: r["ts"])


def fetch_info(nos: list[str]) -> dict:
    cache = json.loads(INFO_CACHE.read_text(encoding="utf-8")) if INFO_CACHE.exists() else {}
    missing = [n for n in nos if n not in cache]
    if missing:
        sys.path.insert(0, str(NLM_DIR))
        from fin_browser import fin

        for no in missing:
            d = fin.call("GET", "/complex", params={"complexNumber": no}) or {}
            r = d.get("buildingRatioInfo") or {}
            a = d.get("address") or {}
            cache[no] = {
                "far": r.get("floorAreaRatio"), "bcr": r.get("buildingCoverageRatio"),
                "approval": d.get("useApprovalDate"), "age": d.get("approvalElapsedYear"),
                "households": d.get("totalHouseholdNumber"), "dongs": d.get("dongCount"),
                "topFloor": d.get("highestDongFloor"), "lowFloor": d.get("lowestDongFloor"),
                "parking": (d.get("parkingInfo") or {}).get("parkingCountPerHousehold"),
                "builder": d.get("constructionCompany"),
                "address": " ".join(x for x in (a.get("division"), a.get("sector"), a.get("jibun")) if x),
            }
        INFO_CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
    return cache


def daily_min_from_runs(runs: list[dict], no: str) -> dict[int, list]:
    """전용(㎡)별 [날짜, 그날 마지막 성공 실행의 최저 호가, 매물 수, 중앙 호가] — MAX_PRICE 이하 매물만 (표와 같은 기준)"""
    last: dict[str, dict] = {}
    for r in runs:  # 시간순이라 같은 날은 뒤의 것이 덮어쓴다
        cx = r["complexes"].get(no) or {}
        if cx.get("ok"):
            last[r["ts"][:10]] = cx
    out: dict[int, list] = {}
    for day, cx in sorted(last.items()):
        groups: dict[int, list[int]] = {}
        for l in cx["listings"]:
            if l.get("price") and l.get("area2") and l["price"] <= MAX_PRICE:
                groups.setdefault(round(l["area2"]), []).append(l["price"])
        for area, ps in groups.items():
            out.setdefault(area, []).append([day, min(ps), len(ps), int(statistics.median(ps))])
    return out


def build(cfg: dict, runs: list[dict]) -> dict:
    lo, hi = cfg["settings"]["price_min"], cfg["settings"]["price_max"]
    latest = runs[-1]
    nos = [c["complex_no"] for c in cfg["complex"]]
    info = fetch_info(nos)
    cards = []
    for c in cfg["complex"]:
        no = c["complex_no"]
        # 가장 최근 성공한 매물 / 시세
        lrun = next((r for r in reversed(runs) if (r["complexes"].get(no) or {}).get("ok")), None)
        mrun = next((r for r in reversed(runs) if (r["complexes"].get(no) or {}).get("market")), None)
        listings = lrun["complexes"][no]["listings"] if lrun else []
        market = mrun["complexes"][no]["market"] if mrun else {"pyeongs": []}
        series = daily_min_from_runs(runs, no)

        groups: dict[int, list[dict]] = {}
        for l in listings:
            if l.get("price") and l.get("area2") and l["price"] <= MAX_PRICE:
                groups.setdefault(round(l["area2"]), []).append(l)
        pys = {round(p["exclusiveArea"]): p for p in market.get("pyeongs", []) if p.get("exclusiveArea")}
        rows = []
        for area in sorted(groups):  # 16억 이하 매물이 있는 평형만
            ls, p = groups.get(area, []), pys.get(area, {})
            prices = sorted(l["price"] for l in ls)
            cheapest = min(ls, key=lambda l: l["price"]) if ls else None
            supply = p.get("supplyArea") or (cheapest or {}).get("area1")
            deals = sorted(p.get("realDeals") or [], key=lambda d: d.get("date") or "", reverse=True)
            s = series.get(area, [])
            rows.append({
                "area": area,
                "exclusive": p.get("exclusiveArea") or (cheapest or {}).get("area2"),
                "supplyPy": round(supply / M2_PER_PYEONG) if supply else None,
                "rooms": p.get("roomCnt"), "households": p.get("householdCount"),
                "count": len(prices), "inRange": sum(lo <= x <= hi for x in prices),
                "min": prices[0] if prices else None,
                "median": int(statistics.median(prices)) if prices else None,
                "ppp": round(prices[0] / (supply / M2_PER_PYEONG)) if prices and supply else None,
                "minUrl": (cheapest or {}).get("url"),
                "minWhere": f'{cheapest["building"]}동 {cheapest["floor"]}층' if cheapest else None,
                "kb": (p.get("kbMarketPrice") or {}).get("dealAvg"),
                "reb": (p.get("marketPrice") or {}).get("dealAvg"),
                "deals": deals[:3],
                "series": s,
            })
        cards.append({"no": no, "name": c["name"], "area": c.get("area", ""), "info": info.get(no, {}),
                      "rows": rows, "listingsAt": lrun["ts"] if lrun else None,
                      "marketAt": mrun["ts"] if mrun else None,
                      "weekly": weekly_same_listing(runs, no, lrun),
                      "steps": (steps := daily_steps(runs, no)), "index": chain(steps),
                      "url": f"https://fin.land.naver.com/complexes/{no}"})
    first_day = min((r["series"][0][0] for cd in cards for r in cd["rows"] if r["series"]), default=None)
    return {"generated": datetime.now(KST).isoformat(timespec="minutes"), "latest": latest["ts"],
            "firstDay": first_day, "range": [lo, hi], "cards": cards, "weeklyAll": _weekly_all(cards),
            "indexAll": chain(pooled_steps([cd.pop("steps") for cd in cards]))}


def _weekly_all(cards: list[dict]) -> dict:
    ws = [c["weekly"] for c in cards if c.get("weekly")]
    tracked = sum(w["tracked"] for w in ws)
    moved = [m["pct"] for w in ws for m in w["moves"]]
    return {"tracked": tracked, "cuts": sum(w["cuts"] for w in ws), "raises": sum(w["raises"] for w in ws),
            "avgPct": round(sum(moved) / tracked, 2) if tracked else None}


def _ukey(l: dict) -> tuple:
    return (l.get("building"), l.get("floor"), round(l.get("area2") or 0), l.get("price"))


def same_pairs(prev: list[dict], cur: list[dict]) -> tuple[list[tuple], dict]:
    """두 시점 모두 나와 있는 매물 쌍 (a, b, 재등록여부) + 나머지 구성 변화(신규·빠짐).
    - 같은 매물번호 + 재등록으로 이어진 매물 (compare.diff 와 같은 판정)
    - 16억 이하(어느 한쪽이라도)만, 여러 중개사 중복은 한 번만
    7일 변동·같은 매물 지수가 모두 이 함수를 써서 서로 어긋나지 않게 한다."""
    d = diff(prev, cur)
    cm = {l["articleNo"]: l for l in cur}
    raw = [(p, cm[p["articleNo"]], False) for p in prev if p["articleNo"] in cm]
    raw += [(a, b, True) for a, b in d["relisted"]]
    seen, pairs = set(), []
    for a, b, relist in sorted(raw, key=lambda x: x[2]):  # 같은 매물번호 쌍을 재등록 쌍보다 우선
        if not (a.get("price") and b.get("price")) or min(a["price"], b["price"]) > MAX_PRICE:
            continue
        k = _ukey(b) + (a["price"],)
        if k not in seen:
            seen.add(k)
            pairs.append((a, b, relist))

    def uniq(ls):
        out, s = [], set()
        for l in ls:
            if l.get("price") and l["price"] <= MAX_PRICE and _ukey(l) not in s:
                s.add(_ukey(l))
                out.append(l)
        return out
    return pairs, {"new": uniq(d["new"]), "gone": uniq(d["gone"])}


def _pct(a: dict, b: dict) -> float:
    return (b["price"] - a["price"]) / a["price"] * 100


def weekly_same_listing(runs: list[dict], no: str, lrun: dict | None, days: int = 7) -> dict | None:
    """최신 매물 vs 약 7일 전 매물 — 같은 매물의 가격 변화 + 평형별 구성 변화(신규·빠짐)."""
    if not lrun:
        return None
    target = datetime.fromisoformat(lrun["ts"]) - timedelta(days=days)
    ok = [r for r in runs if (r["complexes"].get(no) or {}).get("ok")]
    before = [r for r in ok if datetime.fromisoformat(r["ts"]) <= target]
    base = before[-1] if before else (ok[0] if ok and ok[0] is not lrun else None)
    if not base:
        return None
    pairs, comp = same_pairs(base["complexes"][no]["listings"], lrun["complexes"][no]["listings"])
    moves = sorted(({"area": round(b.get("area2") or 0), "where": f'{b["building"]}동 {b["floor"]}층',
                     "before": a["price"], "after": b["price"], "pct": round(_pct(a, b), 2), "relist": relist, "url": b.get("url")}
                    for a, b, relist in pairs if a["price"] != b["price"]), key=lambda m: m["pct"])
    areas = {round(b.get("area2") or 0) for _, b, _ in pairs} | {round(l["area2"]) for k in ("new", "gone") for l in comp[k] if l.get("area2")}
    by_area = {}
    for area in areas:
        ps = [_pct(a, b) for a, b, _ in pairs if round(b.get("area2") or 0) == area]
        ms = [m for m in moves if m["area"] == area]
        nw = [l["price"] for l in comp["new"] if round(l.get("area2") or 0) == area]
        gn = [l["price"] for l in comp["gone"] if round(l.get("area2") or 0) == area]
        by_area[area] = {"tracked": len(ps), "cuts": sum(m["pct"] < 0 for m in ms), "raises": sum(m["pct"] > 0 for m in ms),
                         "avgPct": round(statistics.mean(ps), 2) if ps else None, "moves": ms,
                         "newCount": len(nw), "newAvg": int(statistics.mean(nw)) if nw else None,
                         "goneCount": len(gn), "goneAvg": int(statistics.mean(gn)) if gn else None}
    pcts = [_pct(a, b) for a, b, _ in pairs]
    return {"from": base["ts"], "to": lrun["ts"], "tracked": len(pairs),
            "cuts": sum(m["pct"] < 0 for m in moves), "raises": sum(m["pct"] > 0 for m in moves),
            "avgPct": round(statistics.mean(pcts), 2) if pcts else None, "moves": moves, "byArea": by_area}


def daily_steps(runs: list[dict], no: str) -> list[dict]:
    """하루(마지막 성공 수집) 단위로, 전날 대비 같은 매물 평균 변동률. 지수의 재료."""
    last: dict[str, list] = {}
    for r in runs:
        cx = r["complexes"].get(no) or {}
        if cx.get("ok"):
            last[r["ts"][:10]] = cx["listings"]
    days = sorted(last.items())
    steps = [{"day": days[0][0], "n": 0, "pct": 0.0}] if days else []
    for (_, l0), (d1, l1) in zip(days, days[1:]):
        pairs, _ = same_pairs(l0, l1)
        ps = [_pct(a, b) for a, b, _ in pairs]
        steps.append({"day": d1, "n": len(ps), "pct": statistics.mean(ps) if ps else 0.0})
    return steps


def chain(steps: list[dict]) -> list[list]:
    """[날짜, 지수(시작=100), 그날 비교된 같은 매물 수, 그날 변동률%]"""
    idx, out = 100.0, []
    for st in steps:
        idx *= 1 + st["pct"] / 100
        out.append([st["day"], round(idx, 3), st["n"], round(st["pct"], 3)])
    return out


def pooled_steps(all_steps: list[list[dict]]) -> list[dict]:
    """여러 단지의 일별 변동을 같은 날짜끼리 매물 수로 가중 평균 → 전체 지수 재료."""
    by_day: dict[str, list] = {}
    for steps in all_steps:
        for st in steps:
            by_day.setdefault(st["day"], []).append(st)
    out = []
    for day in sorted(by_day):
        sts = by_day[day]
        n = sum(s["n"] for s in sts)
        out.append({"day": day, "n": n, "pct": sum(s["pct"] * s["n"] for s in sts) / n if n else 0.0})
    return out


TEMPLATE = (Path(__file__).parent / "dashboard_template.html")


def main() -> int:
    cfg = tomllib.loads((ROOT / "watchlist.toml").read_text(encoding="utf-8"))
    data = build(cfg, load_runs())
    OUT_DIR.mkdir(exist_ok=True)
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    out = TEMPLATE.read_text(encoding="utf-8").replace("/*__DATA__*/null", payload)
    (OUT_DIR / "index.html").write_text(out, encoding="utf-8")
    print(OUT_DIR / "index.html")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
