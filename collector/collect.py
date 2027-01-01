"""정기 수집 진입점 — `uv run python -m collector.collect`

흐름: watchlist.toml → 네이버 매물(+하루 한 번 시세·실거래) 수집 → data/runs/ 에 원본 저장
→ data/trend.csv 에 평형별 호가 집계 추가 → 직전·24시간 전·7일 전 실행과 비교
→ Claude 요약 → reports/ 에 1페이지 보고서.

어떤 단계가 실패해도 보고서는 남긴다(실패 사실을 적어서). 수집에 실패한 단지는
비교에서 빼서 "전부 사라짐" 같은 거짓 변동이 나오지 않게 한다.
"""

from __future__ import annotations

import csv
import json
import os
import statistics
import sys
import tomllib
import traceback
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
NLM_DIR = Path(os.environ.get("NLM_DIR", ROOT.parent / "naver-land-mcp"))
sys.path.insert(0, str(NLM_DIR))  # naver_land, fin_browser 를 그대로 쓴다

KST = ZoneInfo("Asia/Seoul")
RUNS_DIR = ROOT / "data" / "runs"
TREND_CSV = ROOT / "data" / "trend.csv"
REPORTS_DIR = ROOT / "reports"
HISTORY_DAYS = 9  # 7일 비교 + 여유


# ───────── 실행 기록 ─────────

def run_path(ts: datetime) -> Path:
    return RUNS_DIR / ts.strftime("%Y/%m/%d") / f"{ts:%H%M}.json"


def load_history(now: datetime) -> list[dict]:
    """최근 HISTORY_DAYS 일 실행 기록 (시간순)."""
    out = []
    for p in sorted(RUNS_DIR.glob("*/*/*/*.json")):
        try:
            run = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        ts = datetime.fromisoformat(run["ts"])
        if now - timedelta(days=HISTORY_DAYS) <= ts < now:
            out.append(run)
    out.sort(key=lambda r: r["ts"])
    return out


def pick_base(history: list[dict], target: datetime, lo: timedelta, hi: timedelta) -> dict | None:
    """target 에 가장 가까운 실행 (target-lo ~ target+hi 안에서)."""
    best, best_gap = None, None
    for run in history:
        ts = datetime.fromisoformat(run["ts"])
        if target - lo <= ts <= target + hi:
            gap = abs((ts - target).total_seconds())
            if best_gap is None or gap < best_gap:
                best, best_gap = run, gap
    return best


# ───────── 수집 ─────────

def _floor(info: str) -> tuple[int | None, str]:
    """'8/10' → (8, '8/10'), '중/25' → (None, '중/25')."""
    head = (info or "").split("/")[0].strip()
    return (int(head) if head.isdigit() else None), (info or "")


def normalize(a: dict) -> dict:
    from filter import parse_price  # naver-land-mcp

    floor_num, floor_text = _floor(a.get("floorInfo", ""))
    return {
        "articleNo": str(a.get("articleNo")),
        "building": (a.get("buildingName") or "").replace("동", ""),
        "floorNum": floor_num,
        "floor": floor_text,
        "area2": a.get("area2"),
        "area1": a.get("area1"),
        "price": parse_price(a.get("dealOrWarrantPrc", "")),
        "direction": a.get("direction", ""),
        "desc": (a.get("articleFeatureDesc") or "").strip(),
        "confirmed": a.get("articleConfirmYmd", ""),
        "realtors": a.get("sameAddrCnt") or 1,
        "url": a.get("cpPcArticleBridgeUrl", ""),
    }


def fetch_listings(complex_no: str, trade_type: str) -> list[dict]:
    import naver_land as nl

    arts = nl.get_articles(complex_no, trade_type, max_pages=20)
    return [normalize(a) for a in arts if a.get("articleNo")]


def fetch_market(complex_no: str) -> dict:
    import naver_land as nl

    detail = nl.get_complex_detail(complex_no)
    pyeongs = []
    for py in detail.get("pyeongList", []):
        e = {k: py.get(k) for k in ("pyeongName", "exclusiveArea", "supplyArea", "roomCnt", "bathroomCnt")}
        e["householdCount"] = py.get("householdCountByPyeong")
        e.update(nl._client.pyeong_prices(complex_no, py["pyeongNo"], deals=5))
        pyeongs.append(e)
    return {"pyeongs": pyeongs, "totalHouseholds": detail.get("totalHouseholdCount")}


def latest_market(history: list[dict], complex_no: str) -> tuple[dict | None, str | None]:
    for run in reversed(history):
        cx = run["complexes"].get(complex_no) or {}
        if cx.get("market"):
            return cx["market"], run["ts"]
    return None, None


def collect(cfg: dict, now: datetime, history: list[dict]) -> dict:
    s = cfg["settings"]
    run = {"ts": now.isoformat(), "settings": s, "complexes": {}}
    today = now.date().isoformat()
    for cx in cfg["complex"]:
        no = str(cx["complex_no"])
        rec: dict = {"name": cx["name"], "area": cx.get("area", ""), "ok": False}
        try:
            rec["listings"] = fetch_listings(no, s.get("trade_type", "A1"))
            rec["ok"] = True
        except Exception as e:  # noqa: BLE001 — 한 단지 실패가 전체를 막지 않게
            rec["error"] = f"{type(e).__name__}: {str(e)[:300]}"
        # 시세·실거래는 주 단위로 바뀌므로 하루 첫 실행에서만 받는다
        _, mts = latest_market(history, no)
        if not mts or mts[:10] != today:
            try:
                rec["market"] = fetch_market(no)
            except Exception as e:  # noqa: BLE001
                rec["marketError"] = f"{type(e).__name__}: {str(e)[:300]}"
        run["complexes"][no] = rec

    # 첫 요청은 브라우저 기동·페이지 안정화까지 포함해 느린 서버에서 제한 시간을 넘기곤 한다
    # (맨 앞 단지만 TimeoutError 로 빠지는 일이 잦았음) → 실패한 단지는 끝에서 한 번 더
    for no, rec in run["complexes"].items():
        if not rec["ok"]:
            try:
                rec["listings"] = fetch_listings(no, s.get("trade_type", "A1"))
                rec["ok"] = True
                rec["retriedAfter"] = rec.pop("error", None)
            except Exception as e:  # noqa: BLE001
                rec["error"] = f"{type(e).__name__}: {str(e)[:300]} (재시도도 실패)"
        if "marketError" in rec:
            try:
                rec["market"] = fetch_market(no)
                del rec["marketError"]
            except Exception:  # noqa: BLE001
                pass
    return run


# ───────── 추세 집계 ─────────

def area_stats(listings: list[dict]) -> dict[int, dict]:
    """전용면적(㎡, 반올림)별 매물 수·최저·중앙·최고 호가."""
    groups: dict[int, list[int]] = {}
    for l in listings:
        if l.get("price") and l.get("area2"):
            groups.setdefault(round(l["area2"]), []).append(l["price"])
    return {a: {"count": len(p), "min": min(p), "median": int(statistics.median(p)), "max": max(p)}
            for a, p in sorted(groups.items())}


def append_trend(run: dict) -> None:
    new = not TREND_CSV.exists()
    TREND_CSV.parent.mkdir(parents=True, exist_ok=True)
    with TREND_CSV.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["ts", "complex_no", "name", "exclusive_m2", "count", "min", "median", "max"])
        for no, cx in run["complexes"].items():
            if not cx.get("ok"):
                continue
            for area, st in area_stats(cx["listings"]).items():
                w.writerow([run["ts"], no, cx["name"], area, st["count"], st["min"], st["median"], st["max"]])


# ───────── 진입점 ─────────

def write_report(now: datetime, text: str) -> Path:
    path = REPORTS_DIR / now.strftime("%Y/%m") / f"{now:%Y-%m-%d-%H%M}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    (REPORTS_DIR / "latest.md").write_text(text, encoding="utf-8")
    return path


def main() -> int:
    from collector import report, summarize

    now = datetime.now(KST).replace(second=0, microsecond=0)
    try:
        cfg = tomllib.loads((ROOT / "watchlist.toml").read_text(encoding="utf-8"))
        history = load_history(now)
        run = collect(cfg, now, history)

        p = run_path(now)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(run, ensure_ascii=False, indent=1), encoding="utf-8")
        append_trend(run)

        bases = {
            "prev": history[-1] if history else None,
            "day": pick_base(history, now - timedelta(hours=24), timedelta(hours=6), timedelta(hours=6)),
            "week": pick_base(history, now - timedelta(days=7), timedelta(days=1), timedelta(days=1)),
        }
        data = report.build(run, bases, history)
        try:
            data["summary"] = summarize.summarize(data["llm_payload"])
        except Exception as e:  # noqa: BLE001 — 요약이 실패해도 보고서는 낸다
            data["summary"] = None
            data["summary_error"] = f"{type(e).__name__}: {str(e)[:200]}"
        path = write_report(now, report.render(data))
        ok = sum(1 for c in run["complexes"].values() if c.get("ok"))
        print(f"보고서: {path.relative_to(ROOT)} (수집 성공 {ok}/{len(run['complexes'])})")
        return 0 if ok else 2
    except Exception:  # noqa: BLE001 — 실패 사실 자체를 보고서로 남긴다
        tb = traceback.format_exc()
        print(tb, file=sys.stderr)
        write_report(now, f"# 수집 실패 — {now:%Y-%m-%d %H:%M}\n\n보고서를 만들지 못했습니다.\n\n```\n{tb[-3000:]}\n```\n")
        return 1


if __name__ == "__main__":
    sys.exit(main())
