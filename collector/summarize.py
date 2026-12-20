"""보고서 맨 위 요약을 Claude 로 생성.

API 키는 scripts/run.sh 가 서버는 ~/.config/yuwon-house/anthropic_key, Mac 은 키체인(yuwon-house/anthropic)에서 읽어
ANTHROPIC_API_KEY 로 넘긴다.
"""

from __future__ import annotations

import json
import os

import anthropic

MODEL = "claude-opus-5-5"

SYSTEM = """당신은 한국 아파트 매매 시장 데이터를 정리하는 분석 보조입니다.
사용자는 관심 단지들의 매물을 하루 3번 받아 보고, 관심 가격대(만원 단위로 주어짐)에서 살 집을 찾고 있습니다.

주어진 JSON 만 근거로, 이번 실행의 핵심을 한국어 불릿 3~5개로 요약하세요.
- 우선순위: 관심 가격대의 신규·가격 인하 매물 > 평형별 최저 호가와 매물 수의 방향(24시간·7일) > 새 실거래 > 수집 문제.
- 가격은 '14.5억'처럼 억 단위로 쓰고, 단지명·전용면적·동·층을 구체적으로 적으세요.
- 매물 수가 줄면서 최저 호가가 오르면 '매물 소진·호가 상승', 반대면 '매물 적체·호가 하락'처럼 방향을 짚되,
  하루 이틀 데이터로 추세를 단정하지 말고 근거가 약하면 그렇다고 쓰세요.
- 비교 기준이 '없음'이면 첫 실행이라 변동 비교가 불가하다고 한 줄로만 언급하세요.
- 재등록(번호만 바뀐 같은 집)은 신규로 세지 마세요.
- 매수 권유나 가격 예측은 하지 마세요. 데이터에 없는 사실을 만들지 마세요.
- 불릿만 출력하세요. 제목이나 맺음말은 쓰지 마세요."""


def summarize(payload: dict) -> str:
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise RuntimeError("API 키가 없습니다 (서버: ~/.config/yuwon-house/anthropic_key, Mac: 키체인 yuwon-house/anthropic 확인)")
    client = anthropic.Anthropic()
    resp = client.beta.messages.create(
        model=MODEL,
        max_tokens=8000,
        output_config={"effort": "medium"},
        # 안전 분류기가 거절하면 서버가 다른 모델로 자동 재시도
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        system=SYSTEM,
        messages=[{"role": "user", "content": json.dumps(payload, ensure_ascii=False, default=str)}],
    )
    if resp.stop_reason == "refusal":
        raise RuntimeError("모델이 요약을 거절함")
    text = "".join(b.text for b in resp.content if b.type == "text").strip()
    if not text:
        raise RuntimeError(f"빈 응답 (stop_reason={resp.stop_reason})")
    return text
