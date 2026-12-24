"""OpenAI 연결과 비용 계산."""
import os
import sys

from openai import OpenAI

MODEL = "gpt-6-luna"
# 100만 토큰당 달러(standard). 확인일 2026-12-24, https://developers.openai.com/api/docs/pricing
PRICE = {
    "gpt-6-luna": {"input": 0.10, "cached": 0.01, "output": 0.50},
    "gpt-6.1-terra": {"input": 1.00, "cached": 0.05, "output": 5.00},
}


def client():
    key = os.environ.get("OPENAI_API_KEY")
    if not key and sys.platform == "win32":  # 키를 저장한 뒤 다시 켜지 않은 터미널에서도 읽는다
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
                key = winreg.QueryValueEx(k, "OPENAI_API_KEY")[0]
        except OSError:
            pass
    if not key:
        raise SystemExit("OPENAI_API_KEY가 없습니다.")
    return OpenAI(api_key=key, timeout=60, max_retries=3)


def cost(model, usage):
    p = PRICE[model]
    cached = usage.input_tokens_details.cached_tokens
    return ((usage.input_tokens - cached) * p["input"] + cached * p["cached"] + usage.output_tokens * p["output"]) / 1e6
