"""비교 결과 → 1페이지 마크다운 보고서."""

from __future__ import annotations

from datetime import datetime

from collector.collect import area_stats, latest_market
from collector.compare import diff, filter_range

MAX_ROWS = 12  # 변동 표 최대 행 수 (1페이지 유지)
M2_PER_PYEONG = 3.3058
WEEKDAY = "월화수목금토일"


def eok(p: int | None) -> str:
    if p is None:
        return "—"
    return f"{p / 10000:.2f}".rstrip("0").rstrip(".") + "억"


def pyeong(m2: float | None) -> float | None:
    return round(m2 / M2_PER_PYEONG, 1) if m2 else None


def price_per_pyeong(l: dict) -> int | None:
    """평단가 (만원/평) — 네이버와 같이 공급면적 기준."""
    py = pyeong(l.get("area1"))
    return int(round(l["price"] / py)) if py and l.get("price") else None


def area_text(l: dict) -> str:
    sp, ep = pyeong(l.get("area1")), pyeong(l.get("area2"))
    if sp and ep:
        return f"{sp:g}평 (전용 {ep:g}평)"
    return f"전용 {ep:g}평" if ep else "—"


def delta(a: int | None, b: int | None, unit: str = "price") -> str:
    if a is None or b is None:
        return "—"
    d = a - b
    if d == 0:
        return "0"
    if unit == "price":
        sign = "+" if d > 0 else "−"
        return sign + (eok(abs(d)) if abs(d) >= 10000 else f"{abs(d):,}만")
    return f"{d:+d}"


def _ts(run: dict | None) -> datetime | None:
    return datetime.fromisoformat(run["ts"]) if run else None


def _label(run: dict | None) -> str:
    t = _ts(run)
    return f"{t:%m-%d %H:%M}" if t else "없음"


def _pyeong_for(market: dict | None, area: int) -> dict | None:
    for p in (market or {}).get("pyeongs", []):
        if p.get("exclusiveArea") and round(p["exclusiveArea"]) == area:
            return p
    return None


def _deal_key(d: dict) -> tuple:
    return (d.get("date"), d.get("price"), d.get("floor"))


def _listings(run: dict | None, no: str) -> list[dict] | None:
    cx = (run or {}).get("complexes", {}).get(no) or {}
    return cx.get("listings") if cx.get("ok") else None


def build(run: dict, bases: dict, history: list[dict]) -> dict:
    s = run["settings"]
    lo, hi = s["price_min"], s["price_max"]
    out: dict = {"ts": _ts(run), "settings": s, "bases": {k: _label(v) for k, v in bases.items()},
                 "complexes": [], "failures": []}

    for no, cx in run["complexes"].items():
        name = cx["name"]
        if not cx.get("ok"):
            out["failures"].append(f"{name}: 매물 수집 실패 — {cx.get('error', '')}")
        if cx.get("marketError"):
            out["failures"].append(f"{name}: 시세 수집 실패 — {cx['marketError']}")
        cur = cx.get("listings") if cx.get("ok") else None

        # 변동: 직전 실행 대비(상세) + 24시간 전 대비(건수)
        changes, day_counts = None, None
        prev_l, day_l = _listings(bases["prev"], no), _listings(bases["day"], no)
        if cur is not None and prev_l is not None:
            changes = filter_range(diff(prev_l, cur), lo, hi)
        if cur is not None and day_l is not None:
            d = filter_range(diff(day_l, cur), lo, hi)
            day_counts = {k: len(v) for k, v in d.items()}

        # 시세: 이번에 받았으면 그것, 아니면 최근 것. 새 실거래는 직전 시세와 비교
        market = cx.get("market")
        old_market, _ = latest_market(history, no)
        if market is None:
            market, old_market = old_market, None
        new_deals = []
        if cx.get("market") and old_market:
            for p in market.get("pyeongs", []):
                old = _pyeong_for(old_market, round(p.get("exclusiveArea") or 0)) or {}
                seen = {_deal_key(d) for d in old.get("realDeals", [])}
                for d in p.get("realDeals", []):
                    if _deal_key(d) not in seen:
                        new_deals.append({"area": round(p.get("exclusiveArea") or 0), **d})

        # 추세: 전용면적별 호가
        now_st = area_stats(cur) if cur is not None else {}
        day_st = area_stats(day_l) if day_l is not None else {}
        wk_l = _listings(bases["week"], no)
        wk_st = area_stats(wk_l) if wk_l is not None else {}
        areas = sorted(set(now_st) | {round(p["exclusiveArea"]) for p in (market or {}).get("pyeongs", []) if p.get("exclusiveArea")})
        rows = []
        for a in areas:
            st, py = now_st.get(a), _pyeong_for(market, a) or {}
            kb = py.get("kbMarketPrice") or py.get("marketPrice") or {}
            deal = (py.get("realDeals") or [None])[0]
            rows.append({
                "area": a, "type": py.get("pyeongName"), "rooms": py.get("roomCnt"),
                "count": st["count"] if st else 0,
                "count_d1": delta(st["count"] if st else 0, day_st[a]["count"] if a in day_st else (0 if day_st else None), "n"),
                "min": st["min"] if st else None, "median": st["median"] if st else None,
                "min_d1": delta(st["min"] if st else None, day_st.get(a, {}).get("min")),
                "min_d7": delta(st["min"] if st else None, wk_st.get(a, {}).get("min")),
                "supply": py.get("supplyArea"),
                "kb_avg": kb.get("dealAvg"), "kb_basis": py.get("kbPriceBasis") or py.get("marketPriceBasis"),
                "deal": deal,
            })

        out["complexes"].append({"no": no, "name": name, "area": cx.get("area", ""), "ok": cx.get("ok"),
                                 "changes": changes, "day_counts": day_counts, "new_deals": new_deals, "rows": rows,
                                 "in_range": sum(1 for l in cur or [] if l.get("price") and lo <= l["price"] <= hi),
                                 "cheapest": [_brief(l) for l in sorted((l for l in cur or [] if l.get("price") and lo <= l["price"] <= hi),
                                                                        key=lambda l: l["price"])[:5]]})

    out["llm_payload"] = _payload(out)
    return out


def _brief(l: dict) -> dict:
    b = {k: l.get(k) for k in ("building", "floor", "area2", "price", "direction", "desc", "realtors")}
    b.update({"공급평": pyeong(l.get("area1")), "전용평": pyeong(l.get("area2")), "평단가_만원": price_per_pyeong(l)})
    return b


def _payload(d: dict) -> dict:
    """요약용으로 Claude 에 보내는 데이터 (숫자는 만원)."""
    cxs = []
    for c in d["complexes"]:
        ch = c["changes"]
        cxs.append({
            "단지": c["name"], "지역": c["area"], "수집성공": c["ok"], "관심가격대매물수": c["in_range"],
            "관심가격대_최저가매물": c["cheapest"],
            "직전대비": None if ch is None else {
                "신규": [_brief(x) for x in ch["new"]], "사라짐": [_brief(x) for x in ch["gone"]],
                "가격변동": [{"이전": a["price"], "현재": b["price"], **_brief(b)} for a, b in ch["changed"]],
                "재등록": [{"이전가격": a["price"], **_brief(b)} for a, b in ch["relisted"]]},
            "24시간전대비_건수": c["day_counts"],
            "신규실거래": c["new_deals"],
            "평형별": [{k: r[k] for k in ("area", "type", "count", "count_d1", "min", "median", "min_d1", "min_d7", "kb_avg", "deal")} for r in c["rows"]],
        })
    return {"시각": f"{d['ts']:%Y-%m-%d %H:%M}", "관심가격대_만원": [d["settings"]["price_min"], d["settings"]["price_max"]],
            "비교기준": d["bases"], "단지": cxs, "수집문제": d["failures"]}


# ───────── 렌더링 ─────────

def _row(kind: str, cname: str, l: dict, price: str, note: str = "") -> str:
    where = f"{l.get('building') or '?'}동 {l.get('floor') or ''}".strip()
    desc = (l.get("desc") or "")[:28]
    extra = " · ".join(x for x in (note, desc, f"중개 {l['realtors']}곳" if (l.get("realtors") or 1) > 1 else "") if x)
    link = f"[보기]({l['url']})" if l.get("url") else ""
    ppp = price_per_pyeong(l)
    return f"| {kind} | {cname} | {where} | {area_text(l)} | {price} | {f'{ppp:,}만' if ppp else '—'} | {extra} {link} |"


def render(d: dict) -> str:
    ts, s = d["ts"], d["settings"]
    lines = [
        f"# 관심 단지 매매 동향 — {ts:%Y-%m-%d} ({WEEKDAY[ts.weekday()]}) {ts:%H:%M}",
        "",
        f"> 대상 {', '.join(c['name'] for c in d['complexes'])} · 관심 가격 {eok(s['price_min'])}~{eok(s['price_max'])}"
        f" · 비교: 직전 {d['bases']['prev']} / 24시간 전 {d['bases']['day']} / 7일 전 {d['bases']['week']}",
        "",
        "## 요약",
        "",
        d.get("summary") or f"_요약을 만들지 못했습니다: {d.get('summary_error', '알 수 없음')}_",
        "",
        "## 매물 변동 (관심 가격대, 직전 실행 대비)",
        "",
    ]
    rows, total = [], 0
    for c in d["complexes"]:
        ch = c["changes"]
        if ch is None:
            continue
        for n in ch["new"]:
            rows.append(_row("🆕 신규", c["name"], n, eok(n["price"])))
        for g in ch["gone"]:
            rows.append(_row("❌ 사라짐", c["name"], g, eok(g["price"])))
        for a, b in ch["changed"]:
            mark = "🔻 인하" if (b["price"] or 0) < (a["price"] or 0) else "🔺 인상"
            rows.append(_row(mark, c["name"], b, f"{eok(a['price'])} → **{eok(b['price'])}**"))
        for a, b in ch["relisted"]:
            p = eok(b["price"]) if a["price"] == b["price"] else f"{eok(a['price'])} → **{eok(b['price'])}**"
            rows.append(_row("🔁 재등록", c["name"], b, p, "번호만 바뀜"))
    total = len(rows)
    if not any(c["changes"] is not None for c in d["complexes"]):
        lines.append("_비교할 이전 실행이 없습니다 (첫 실행). 다음 실행부터 변동이 표시됩니다._")
    elif not rows:
        lines.append("변동 없음.")
    else:
        lines += ["| 구분 | 단지 | 동·층 | 면적 | 가격 | 평단가 | 메모 |", "|---|---|---|---|---|---|---|", *rows[:MAX_ROWS]]
        if total > MAX_ROWS:
            lines.append(f"\n_외 {total - MAX_ROWS}건 — 원본: `data/runs/`_")
    day = [f"{c['name']} 신규 {c['day_counts']['new']}·사라짐 {c['day_counts']['gone']}·가격변동 {c['day_counts']['changed']}"
           for c in d["complexes"] if c["day_counts"]]
    if day:
        lines += ["", f"**24시간 전 대비:** {' / '.join(day)}"]

    lines += ["", "## 평형별 호가 추세", "",
              "| 단지 | 전용 · 평형 | 매물 (24h) | 최저 호가 | 24h | 7일 | 중앙 호가 | 시세 평균 | 최근 실거래 |",
              "|---|---|---|---|---|---|---|---|---|"]
    for c in d["complexes"]:
        for r in c["rows"]:
            sp = pyeong(r["supply"])
            t = f" · {sp:.0f}평형" if sp else ""
            t += f" (방{r['rooms']})" if r["rooms"] else ""
            deal = r["deal"]
            deal_s = f"{eok(deal['price'])} ({deal['date'][2:]}, {deal['floor']}층)" if deal else "—"
            lines.append(f"| {c['name']} | {r['area']}㎡{t} | {r['count']} ({r['count_d1']}) | {eok(r['min'])} | {r['min_d1']} | {r['min_d7']}"
                         f" | {eok(r['median'])} | {eok(r['kb_avg'])} | {deal_s} |")
    basis = {r["kb_basis"] for c in d["complexes"] for r in c["rows"] if r["kb_basis"]}
    lines.append(f"\n_시세 평균은 KB(없으면 한국부동산원), 기준일 {', '.join(sorted(basis)) or '—'}. 호가는 관심 가격대와 무관하게 전체 매물 기준. 평형·평단가는 공급면적 기준 (1평 = 3.3058㎡)._")

    deals = [f"{c['name']} {x['area']}㎡ {eok(x['price'])} ({x['date']}, {x['floor']}층)" for c in d["complexes"] for x in c["new_deals"]]
    if deals:
        lines += ["", "## 새로 확인된 실거래", "", *[f"- {x}" for x in deals]]
    if d["failures"]:
        lines += ["", "## ⚠️ 수집 문제", "", *[f"- {x}" for x in d["failures"]],
                  "", "_실패한 단지는 이번 비교에서 제외했습니다 (거짓 '사라짐' 방지)._"]
    return "\n".join(lines) + "\n"
