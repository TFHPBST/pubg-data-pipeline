"""파이프라인 실패·품질 이상·실행 누락 알림 (Discord/Slack 웹훅 지원)."""

import os

import requests
from dotenv import load_dotenv


def _build_payload(url, message):
    lower = url.lower()
    if "discord.com/api/webhooks" in lower or "discordapp.com/api/webhooks" in lower:
        return {"content": message}
    return {"text": message}


def send_alert(message, webhook_url=None, timeout=10):
    """웹훅으로 알림을 보낸다. URL이 없으면 건너뛰고, 전송 실패로 호출자를 멈추지 않는다."""
    if webhook_url is None:
        load_dotenv()
        webhook_url = os.environ.get("ALERT_WEBHOOK_URL")
    if not webhook_url:
        return False
    try:
        resp = requests.post(webhook_url, json=_build_payload(webhook_url, message), timeout=timeout)
        resp.raise_for_status()
        return True
    except requests.RequestException as err:
        print(f"[경고] 알림 전송 실패: {type(err).__name__}")
        return False


def format_pipeline_alert(record):
    """실행 기록에서 민감 정보 없이 요약 알림 문구를 만든다."""
    status = record.get("status", "unknown")
    mode = record.get("mode", "-")
    duration = record.get("duration_s", "-")
    run_at = record.get("run_at", "-")[:19]
    lines = [
        f"[PUBG Pipeline] 상태: {status}",
        f"- 시각: {run_at} UTC · 모드: {mode} · 소요: {duration}초",
    ]
    if record.get("error"):
        lines.append(f"- 오류: {record['error'][:160]}")
    failed = record.get("failed") or []
    if failed:
        lines.append(f"- 수집 실패: {len(failed)}건")
    quality = record.get("quality") or {}
    if quality.get("human_null_survival") or quality.get("bot_with_survival"):
        lines.append(
            f"- 품질 이상: human_null_survival={quality.get('human_null_survival')}, "
            f"bot_with_survival={quality.get('bot_with_survival')}"
        )
    verify = record.get("verify") or {}
    bad_tables = [t for t, c in verify.items() if not c.get("ok")]
    if bad_tables:
        lines.append(f"- 행 수 불일치: {', '.join(bad_tables)}")
    return "\n".join(lines)
