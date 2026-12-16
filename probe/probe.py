"""GitHub Actions 러너에서 네이버 부동산(fin.land) 접근 가능 여부 진단.

naver-land-mcp 체크아웃 폴더 안에서 실행된다 (naver_land, fin_browser import).
결과는 JSON 으로 stdout 에 출력.
"""
import json
import sys
import time
import traceback

out = {"steps": []}


def step(name, fn):
    t = time.monotonic()
    rec = {"name": name}
    try:
        rec["ok"] = True
        rec["result"] = fn()
    except Exception as e:
        rec["ok"] = False
        rec["error"] = f"{type(e).__name__}: {str(e)[:400]}"
        rec["trace"] = traceback.format_exc()[-800:]
    rec["sec"] = round(time.monotonic() - t, 1)
    out["steps"].append(rec)
    print(json.dumps({k: v for k, v in rec.items() if k != "trace"}, ensure_ascii=False)[:600], file=sys.stderr, flush=True)
    return rec


def page_load():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        b = pw.chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled"])
        p = b.new_page(locale="ko-KR")
        resp = p.goto("https://fin.land.naver.com/map", wait_until="domcontentloaded", timeout=60000)
        p.wait_for_timeout(4000)
        r = {"status": resp.status if resp else None, "url": p.url, "title": p.title(),
             "body": p.inner_text("body")[:300]}
        b.close()
        return r


def search():
    import naver_land as nl
    return {"탑경남": nl.search_complex_by_name("탑경남")}


def articles():
    import naver_land as nl
    a = nl.get_articles("2872", "A1", max_pages=2)
    return {"count": len(a), "sample": [{k: x.get(k) for k in ("articleNo", "dealOrWarrantPrc", "area2", "floorInfo", "sameAddrCnt")} for x in a[:3]]}


def prices():
    import naver_land as nl
    d = nl.get_complex_detail("2872")
    py = d["pyeongList"][1]
    return {"pyeong": py["pyeongName"], **nl._client.pyeong_prices("2872", py["pyeongNo"], deals=2)}


import fin_browser
fin_browser._WAITS = (3, 8)  # 진단이므로 재시도 짧게

step("page_load", page_load)
s = step("search_complex", search)
if s["ok"]:
    step("articles", articles)
    step("prices", prices)

print(json.dumps(out, ensure_ascii=False, indent=2))
