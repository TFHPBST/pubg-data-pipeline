import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from notify import format_pipeline_alert, send_alert

LOG_PATH = Path("logs/pipeline_runs.jsonl")


def check_health(log_path=LOG_PATH, max_age_hours=26, now=None):
    """최근 실행 기록이 정상인지 검사해 (ok, message)를 돌려준다."""
    now = now or datetime.now(timezone.utc)
    if not Path(log_path).exists():
        return False, f"[PUBG Pipeline] 실행 기록 파일이 없습니다: {log_path}"
    lines = Path(log_path).read_text(encoding="utf-8").splitlines()
    if not lines:
        return False, f"[PUBG Pipeline] 실행 기록이 비어 있습니다: {log_path}"
    last = json.loads(lines[-1])
    last_run = datetime.fromisoformat(last["run_at"])
    age = now - last_run
    if age > timedelta(hours=max_age_hours):
        hours = round(age.total_seconds() / 3600, 1)
        return False, f"[PUBG Pipeline] 실행 누락 경고: 마지막 실행 {last_run:%Y-%m-%d %H:%M} UTC ({hours}시간 경과)"
    if last.get("status") != "ok":
        return False, format_pipeline_alert(last)
    return True, "ok"


def show_recent(n=10, log_path=LOG_PATH, notify=False, max_age_hours=26):
    path = Path(log_path)
    if not path.exists():
        msg = f"[경고] 실행 기록 파일이 없습니다: {path}"
        print(msg)
        if notify:
            send_alert(msg)
        return 1
    lines = path.read_text(encoding="utf-8").splitlines()[-n:]
    for line in lines:
        r = json.loads(line)
        failed = r.get("failed", [])
        skipped = r.get("skipped", [])
        print(
            f"{r['run_at'][:19]}  {r.get('mode', '-'):10}  {r.get('status', '-'):14}  "
            f"수집 {r.get('collected', '-')}  실패 {len(failed)}  건너뜀 {len(skipped)}"
        )
        if r.get("error"):
            print(f"    오류: {r['error'][:120]}")
        for f in failed:
            message = f.get("error") or f.get("reason") or "-"
            print(f"    실패: {f['match_id'][:8]} {message[:80]}")
        for s in skipped:
            print(f"    건너뜀: {s['match_id'][:8]} {s.get('reason', '-')[:80]}")
    ok, msg = check_health(path, max_age_hours=max_age_hours)
    if not ok:
        print(f"\n{msg}")
        if notify:
            send_alert(msg)
        return 1
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="파이프라인 최근 실행 기록 확인 및 누락 알림")
    parser.add_argument("-n", type=int, default=10, help="표시할 최근 실행 수 (기본 10)")
    parser.add_argument("--notify", action="store_true", help="누락·실패 시 ALERT_WEBHOOK_URL로 알림 전송")
    parser.add_argument("--max-age-hours", type=int, default=26, help="실행 누락 기준 시간 (기본 26)")
    args = parser.parse_args(argv)
    return show_recent(n=args.n, notify=args.notify, max_age_hours=args.max_age_hours)


if __name__ == "__main__":
    sys.exit(main())
