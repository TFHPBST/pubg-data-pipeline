import json
from datetime import datetime, timedelta, timezone

import requests

import notify
import status


def test_send_alert_skips_without_webhook(monkeypatch):
    monkeypatch.delenv("ALERT_WEBHOOK_URL", raising=False)
    monkeypatch.setattr(notify, "load_dotenv", lambda: None)
    assert notify.send_alert("hello") is False


def test_send_alert_uses_discord_payload(monkeypatch):
    captured = {}

    class Resp:
        def raise_for_status(self):
            return None

    def fake_post(url, json=None, timeout=None):
        captured["url"] = url
        captured["json"] = json
        captured["timeout"] = timeout
        return Resp()

    monkeypatch.setattr(notify.requests, "post", fake_post)
    url = "https://discord.com/api/webhooks/123/abc"
    assert notify.send_alert("경고!", webhook_url=url) is True
    assert captured["json"] == {"content": "경고!"}
    assert captured["timeout"] == 10


def test_send_alert_uses_slack_payload(monkeypatch):
    captured = {}

    class Resp:
        def raise_for_status(self):
            return None

    def fake_post(url, json=None, timeout=None):
        captured["json"] = json
        return Resp()

    monkeypatch.setattr(notify.requests, "post", fake_post)
    assert notify.send_alert("경고!", webhook_url="https://hooks.slack.com/services/a/b/c") is True
    assert captured["json"] == {"text": "경고!"}


def test_send_alert_swallows_network_error(monkeypatch):
    def boom(*a, **k):
        raise requests.ConnectionError("offline")

    monkeypatch.setattr(notify.requests, "post", boom)
    assert notify.send_alert("경고!", webhook_url="https://hooks.slack.com/services/a/b/c") is False


def test_format_pipeline_alert_includes_details():
    msg = notify.format_pipeline_alert(
        {
            "run_at": "2026-12-27T12:00:00+00:00",
            "status": "quality_failed",
            "mode": "player",
            "duration_s": 123.4,
            "failed": [{"match_id": "m1"}],
            "quality": {"human_null_survival": 2, "bot_with_survival": 0},
            "verify": {"gun_hits": {"ok": False}, "matches": {"ok": True}},
        }
    )
    assert "quality_failed" in msg
    assert "수집 실패: 1건" in msg
    assert "human_null_survival=2" in msg
    assert "행 수 불일치: gun_hits" in msg


def test_status_check_health_detects_stale_and_ok(tmp_path):
    log = tmp_path / "pipeline_runs.jsonl"
    now = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)

    stale = (now - timedelta(hours=30)).isoformat()
    log.write_text(json.dumps({"run_at": stale, "status": "ok"}) + "\n", encoding="utf-8")
    ok, msg = status.check_health(log, max_age_hours=26, now=now)
    assert ok is False
    assert "누락" in msg

    fresh = (now - timedelta(hours=2)).isoformat()
    log.write_text(json.dumps({"run_at": fresh, "status": "ok"}) + "\n", encoding="utf-8")
    ok, msg = status.check_health(log, max_age_hours=26, now=now)
    assert ok is True
    assert msg == "ok"


def test_status_notify_calls_send_alert_when_stale(monkeypatch, tmp_path):
    log = tmp_path / "pipeline_runs.jsonl"
    stale = (datetime.now(timezone.utc) - timedelta(hours=40)).isoformat()
    log.write_text(json.dumps({"run_at": stale, "status": "ok"}) + "\n", encoding="utf-8")
    sent = []
    monkeypatch.setattr(status, "send_alert", sent.append)
    code = status.show_recent(log_path=log, notify=True, max_age_hours=26)
    assert code == 1
    assert len(sent) == 1
    assert "누락" in sent[0]
