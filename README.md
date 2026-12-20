# yuwon-house

관심 아파트 단지의 매매 매물 변동과 호가 추세를 하루 3번(08:30 · 14:00 · 19:00) 정리한 보고서.

- **최신 보고서: [reports/latest.md](reports/latest.md)**
- 지난 보고서: `reports/YYYY/MM/`
- 감시 대상·관심 가격대: [watchlist.toml](watchlist.toml)

## 구조

| 경로 | 내용 |
|---|---|
| `collector/` | 수집(네이버 부동산) → 비교 → 보고서 → Claude 요약 |
| `data/runs/YYYY/MM/DD/HHMM.json` | 실행마다의 원본 매물·시세 |
| `data/trend.csv` | 실행별·평형별 매물 수와 호가(최저·중앙·최고) |
| `scripts/run.sh` | 실행 + git push (서버 cron 이 호출, Mac 에서도 동작) |
| `scripts/crontab.txt` | 서버 cron 스케줄 |
| `scripts/com.yuwon-house.report.plist` | Mac launchd 스케줄 (예비, 현재 해제) |

데이터 수집은 네이버클라우드 Ubuntu 서버의 cron 에서 돈다. 네이버 부동산 API 가 해외 데이터센터 IP(GitHub Actions 등)를
막지만 네이버클라우드 IP 에서는 된다 (2026-12-20 확인).

서버 구성 (sudo 없음, 전부 사용자 폴더):
- `~/yuwon-house` (deploy key `~/.ssh/yuwon_deploy`, 호스트 별칭 `github-yuwon`), `~/naver-land-mcp` (모듈 4개 복사본)
- API 키: `~/.config/yuwon-house/anthropic_key` (600)
- Chromium 시스템 라이브러리: `~/libs/root` (.deb 를 풀어 둠, run.sh 가 `LD_LIBRARY_PATH` 설정)
- 로그: `~/yuwon-house.log`
수집 코드는 같은 폴더 옆의 `naver-land-mcp` 를 그대로 쓴다 (`NLM_DIR` 로 경로 변경 가능).

## 단지 추가

`watchlist.toml` 에 `[[complex]]` 블록을 추가한다. 단지 번호는 네이버 부동산 단지 페이지 주소
(`fin.land.naver.com/complexes/<번호>`)에서 확인.
