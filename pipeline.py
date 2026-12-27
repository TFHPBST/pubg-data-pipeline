import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import psycopg

from collect import count_lines, get_headers, run_batch, run_collect, run_collect_candidates, run_reprocess
from load import get_conninfo, run_load
from notify import format_pipeline_alert, send_alert
from player_queue import seed_queue
from queue_collect import collect_from_queue
from rate_limit import RateLimiter


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="PUBG 매치 수집 후 DB 적재")
    parser.add_argument("player_name", nargs="?", help="조회할 플레이어 이름")
    parser.add_argument("--limit", type=int, default=3, help="처리할 최근 매치 수 (기본 3)")
    parser.add_argument("--reprocess", action="store_true", help="새로 수집하지 않고 raw에 있는 매치만 다시 처리")
    parser.add_argument("--candidates", metavar="FILE", help="후보 파일의 계정들의 최근 매치를 수집")
    parser.add_argument(
        "--queue-budget", type=int, default=0, help="대기열에서 players를 조회할 최대 호출 수 (기본 0 = 안 함)"
    )
    parser.add_argument(
        "--queue-match-limit",
        type=int,
        default=3,
        help="대기열에서 수집한 플레이어 한 명당 가져올 최근 경기 수 (기본 3)",
    )
    parser.add_argument("--full-load", action="store_true", help="증분 적재를 건너뛰고 processed 전체를 다시 적재")
    args = parser.parse_args(argv)

    chosen = [bool(args.player_name), args.reprocess, bool(args.candidates)]
    if sum(chosen) != 1:
        parser.error("플레이어 이름, --reprocess, --candidates 중 하나만 지정하세요")
    return args


def append_run_log(record, path="logs/pipeline_runs.jsonl"):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


TABLES = ["matches", "participants", "kills", "gun_hits"]


def count_file_rows():
    processed = Path("processed")
    return {
        "matches": len(list(processed.glob("match_*.json"))),
        "participants": sum(count_lines(p) for p in processed.glob("participants_*.jsonl")),
        "kills": sum(count_lines(p) for p in processed.glob("kills_*.jsonl")),
        "gun_hits": sum(count_lines(p) for p in processed.glob("gun_hits_*.jsonl")),
    }


def count_db_rows(conninfo):
    counts = {}
    # 데이터 베이스와 연결
    with psycopg.connect(conninfo) as conn:
        # 값을 넣어서 나온 결과를 cur에 저장
        with conn.cursor() as cur:
            # matches, participants, kills를 각각 넣어서 반복
            for table in TABLES:
                # SQL 실행을 위해 execute() 사용
                cur.execute(f"SELECT count(*) FROM {table}")
                # fetchone()은 (1000,)와 같이 튜플 형태로 받아옴. 그래서 fetchone()[0]이면 1000
                counts[table] = cur.fetchone()[0]
    return counts


QUALITY_SQL_PARTICIPANTS = """
SELECT count(*) FILTER (WHERE NOT is_bot AND time_survived_s IS NULL),
       count(*) FILTER (WHERE is_bot AND time_survived_s IS NOT NULL)
FROM participants
"""

QUALITY_SQL_KILLS = """
SELECT round(100.0 * count(*) FILTER (WHERE distance_m IS NULL) / NULLIF(count(*), 0), 2)
FROM kills
"""


def quality_metrics(cur):
    cur.execute(QUALITY_SQL_PARTICIPANTS)
    human_null, bot_with = cur.fetchone()
    cur.execute(QUALITY_SQL_KILLS)
    pct = cur.fetchone()[0]
    return {
        "human_null_survival": human_null,
        "bot_with_survival": bot_with,
        "kills_null_distance_pct": None if pct is None else float(pct),
    }


def decide_status(failed, checks, quality=None):
    if not all(c["ok"] for c in checks.values()):
        return "verify_failed"
    if quality and (quality["human_null_survival"] or quality["bot_with_survival"]):
        return "quality_failed"
    if failed:
        return "partial"
    return "ok"


def verify(conninfo):
    file_counts = count_file_rows()
    db_counts = count_db_rows(conninfo)
    result = {}
    for table in TABLES:
        result[table] = {
            "file": file_counts[table],
            "db": db_counts[table],
            "ok": file_counts[table] == db_counts[table],
        }
    return result


def collect_step(args, record):
    if args.reprocess:
        record["mode"] = "reprocess"
        return run_reprocess()
    if args.candidates:
        record["mode"] = "candidates"
        record["limit"] = args.limit
        with open(args.candidates, encoding="utf-8") as f:
            account_ids = [c["account_id"] for c in json.load(f)]
        return run_collect_candidates(account_ids, args.limit)
    record["mode"] = "player"
    record["limit"] = args.limit
    return run_collect(args.player_name, args.limit)


def queue_step(budget, record, match_limit=3):
    if budget <= 0:
        return [], [], []
    get_headers()  # 키가 없으면 대기열을 건드리기 전에 여기서 바로 실패
    with psycopg.connect(get_conninfo()) as conn:
        with conn.cursor() as cur:
            used, match_ids = collect_from_queue(cur, RateLimiter(), budget, match_limit=match_limit)
    record["queue"] = {"budget": budget, "calls": used, "matches": len(match_ids), "match_limit": match_limit}
    return run_batch(match_ids)


def seed_step():
    with psycopg.connect(get_conninfo()) as conn:
        with conn.cursor() as cur:
            return seed_queue(cur)


def quality_step():
    with psycopg.connect(get_conninfo()) as conn:
        with conn.cursor() as cur:
            return quality_metrics(cur)


# Get-Content logs/pipeline_runs.jsonl -Tail 1 -Encoding UTF8
# logs 폴더의 pipeline_runs.jsonl의 파일을 마지막 줄을 utf-8 인코딩 후 출력
def main(argv=None):
    args = parse_args(argv)
    started = time.monotonic()
    timings = {}
    record = {
        "run_at": datetime.now(timezone.utc).isoformat(),
        "status": "running",
        "timings": timings,
    }
    try:
        t = time.monotonic()
        succeeded, failed, skipped = collect_step(args, record)
        timings["collect_s"] = round(time.monotonic() - t, 1)

        t = time.monotonic()
        q_succeeded, q_failed, q_skipped = queue_step(args.queue_budget, record, args.queue_match_limit)
        timings["queue_s"] = round(time.monotonic() - t, 1)

        succeeded += q_succeeded
        failed += q_failed
        skipped += q_skipped
        record["collected"] = len(succeeded)
        record["failed"] = failed
        record["skipped"] = skipped
        print({"수집 성공": len(succeeded), "수집 실패": len(failed), "건너뜀": len(skipped)})

        load_timings = {}
        t = time.monotonic()
        record["loaded"] = run_load(full=args.full_load, timings=load_timings)
        timings["load_s"] = round(time.monotonic() - t, 1)
        record["load_timings"] = load_timings

        t = time.monotonic()
        record["queue_added"] = seed_step()
        timings["seed_s"] = round(time.monotonic() - t, 1)

        t = time.monotonic()
        checks = verify(get_conninfo())
        timings["verify_s"] = round(time.monotonic() - t, 1)
        record["verify"] = checks
        for table, c in checks.items():
            mark = "OK" if c["ok"] else "불일치"
            print(f"{table}: 파일 {c['file']} / DB {c['db']} → {mark}")

        t = time.monotonic()
        quality = quality_step()
        timings["quality_s"] = round(time.monotonic() - t, 1)
        record["quality"] = quality
        print(f"품질: {quality}")
        print(f"단계별 시간(초): {timings}")

        record["status"] = decide_status(failed, checks, quality)
    except Exception as err:
        record["status"] = "error"
        first_line = str(err).splitlines()[0] if str(err) else ""
        record["error"] = f"{type(err).__name__}: {first_line}"
        raise
    finally:
        record["duration_s"] = round(time.monotonic() - started, 1)
        append_run_log(record)
        if record["status"] != "ok":
            send_alert(format_pipeline_alert(record))

    if record["status"] != "ok":
        print(f"[경고] 실행 상태: {record['status']}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
