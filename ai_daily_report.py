# 매일 지표를 지난 기간과 비교해 크게 바뀐 것을 자동으로 고르고, AI가 기획자용 요약을 쓰는 리포트
# - AI에게는 계정 ID 없이 집계된 숫자만 보냄
# - AI 요약에 입력에 없는 숫자가 나오면 그 요약은 버리고 규칙 기반 요약만 남김
import json
import math
import os
import re
import sys
import time
from datetime import date, datetime, timedelta
from datetime import time as dt_time
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg
import requests

from load import get_conninfo

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
DEFAULT_MODEL = "gemini-3.5-flash"  # AI Studio에서 쓸 수 있는 모델 이름으로 GEMINI_MODEL 환경 변수로 바꿀 수 있음
REPORT_TZ = ZoneInfo("Asia/Seoul")

CURRENT_DAYS = 7  # 비교 대상: 최근 7일
BASELINE_DAYS = 28  # 기준: 그 앞 28일
Z_LIMIT = 3.0  # 이 이상 벗어나야 "크게 바뀜"
MIN_DIFF_PCTP = 0.5  # 비중 차이가 0.5%p 미만이면 무시
MIN_KILLS = 30  # 두 기간 합쳐 킬이 이보다 적은 무기는 무시

# 수집 방식이 바뀐 날: 숫자가 게임 때문이 아니라 수집 때문에 달라질 수 있는 시점
COLLECTION_NOTES = [
    ("2026-11-23", "수집 범위 확장(대기열 수집 시작). 이후 표본에 들어오는 플레이어와 AI 경기 비율이 달라짐"),
]

HUMAN_KILLS_SQL = """
    SELECT k.weapon
    FROM kills k
    JOIN matches m       ON m.match_id = k.match_id
    JOIN participants vp ON vp.match_id = k.match_id AND vp.account_id = k.victim
    WHERE NOT vp.is_bot AND k.killer LIKE 'account.%%' AND k.weapon LIKE 'Weap%%'
      AND m.created_at >= %s AND m.created_at < %s
"""


def windows(end):
    """end(그날 0시, 포함 안 함) 기준 최근 7일과 그 앞 28일"""
    cur_start = end - timedelta(days=CURRENT_DAYS)
    base_start = cur_start - timedelta(days=BASELINE_DAYS)
    return (base_start, cur_start), (cur_start, end)


def to_tz_boundary(d):
    """날짜(자정)를 리포트 기준 타임존의 timezone-aware datetime으로 변환"""
    return datetime.combine(d, dt_time.min, tzinfo=REPORT_TZ)


def fetch_window(cur, start, end):
    ts_start, ts_end = to_tz_boundary(start), to_tz_boundary(end)
    cur.execute("SELECT count(*) FROM matches WHERE created_at >= %s AND created_at < %s", (ts_start, ts_end))
    matches = cur.fetchone()[0]
    cur.execute(f"SELECT weapon, count(*) FROM ({HUMAN_KILLS_SQL}) t GROUP BY weapon", (ts_start, ts_end))
    weapons = dict(cur.fetchall())
    cur.execute(
        """SELECT count(*) FILTER (WHERE g.body_part = 'HeadShot'), count(*)
           FROM gun_hits g JOIN matches m ON m.match_id = g.match_id
           WHERE g.damage > 0 AND g.attacker LIKE 'account.%%' AND g.victim LIKE 'account.%%'
             AND m.created_at >= %s AND m.created_at < %s""",
        (ts_start, ts_end),
    )
    head, hits = cur.fetchone()
    return {"matches": matches, "weapons": weapons, "headshot_hits": head, "hits": hits}


def two_prop_z(x1, n1, x2, n2):
    """두 비율의 차이가 우연으로 보기 어려운 정도 (표준화 점수)"""
    if n1 == 0 or n2 == 0:
        return 0.0
    p = (x1 + x2) / (n1 + n2)
    se = math.sqrt(p * (1 - p) * (1 / n1 + 1 / n2))
    return 0.0 if se == 0 else (x2 / n2 - x1 / n1) / se


def display_name(weapon):
    """WeapAUG_C -> AUG 처럼 기획자가 읽기 쉬운 이름으로"""
    name = weapon.removeprefix("Weap").removesuffix("_C")
    return name or weapon


def detect_weapon_changes(base, current):
    n1, n2 = sum(base.values()), sum(current.values())
    changes = []
    for weapon in sorted(set(base) | set(current)):
        x1, x2 = base.get(weapon, 0), current.get(weapon, 0)
        if x1 + x2 < MIN_KILLS or n1 == 0 or n2 == 0:
            continue
        before, after = 100 * x1 / n1, 100 * x2 / n2
        z = two_prop_z(x1, n1, x2, n2)
        if abs(z) >= Z_LIMIT and abs(after - before) >= MIN_DIFF_PCTP:
            changes.append(
                {
                    "weapon": weapon,
                    "name": display_name(weapon),
                    "share_before_pct": round(before, 2),
                    "share_after_pct": round(after, 2),
                    "diff_pctp": round(after - before, 2),
                    "z": round(z, 1),
                }
            )
    return sorted(changes, key=lambda c: -abs(c["z"]))


def patches_in(cur, start, end):
    cur.execute(
        "SELECT "
        "   version, pc_live_date, note "
        "FROM game_patches "
        "WHERE pc_live_date >= %s AND pc_live_date < %s "
        "ORDER BY 2",
        (start, end),
    )
    return [{"version": v, "pc_live_date": d.isoformat(), "note": n} for v, d, n in cur.fetchall()]


def build_facts(cur, end):
    (b0, b1), (c0, c1) = windows(end)
    base, current = fetch_window(cur, b0, b1), fetch_window(cur, c0, c1)

    def hs(w):
        return round(100 * w["headshot_hits"] / w["hits"], 2) if w["hits"] else None

    def per_day(w, days):
        return round(w["matches"] / days, 1)

    return {
        "report_date": end.isoformat(),
        "baseline": {
            "from": b0.isoformat(),
            "to": (b1 - timedelta(days=1)).isoformat(),
            "days": BASELINE_DAYS,
            "matches": base["matches"],
            "matches_per_day": per_day(base, BASELINE_DAYS),
            "kills": sum(base["weapons"].values()),
            "headshot_rate_by_hits_pct": hs(base),
        },
        "current": {
            "from": c0.isoformat(),
            "to": (c1 - timedelta(days=1)).isoformat(),
            "days": CURRENT_DAYS,
            "matches": current["matches"],
            "matches_per_day": per_day(current, CURRENT_DAYS),
            "kills": sum(current["weapons"].values()),
            "headshot_rate_by_hits_pct": hs(current),
        },
        "weapon_changes": detect_weapon_changes(base["weapons"], current["weapons"]),
        "patches_in_current": patches_in(cur, c0, c1),
        "collection_changes": [
            {"date": d, "note": n} for d, n in COLLECTION_NOTES if b0.isoformat() <= d < c1.isoformat()
        ],
        "patches_in_baseline": patches_in(cur, b0, b1),
    }


def rule_summary(facts):
    lines = []
    changes = facts["weapon_changes"]
    if not changes:
        lines.append("최근 7일 무기 사용 비중에서 기준 기간보다 크게 바뀐 무기는 없습니다.")
    for c in changes[:5]:
        direction = "늘었습니다" if c["diff_pctp"] > 0 else "줄었습니다"
        lines.append(f"{c['name']} 킬 비중이 {c['share_before_pct']}%에서 {c['share_after_pct']}%로 {direction}.")
    for note in facts.get("collection_changes", []):
        lines.append(f"비교에 쓴 기간 안에 수집 방식 변화가 있습니다({note['date']}): {note['note']}")
    for p in facts["patches_in_current"]:
        lines.append(f"이 기간에 패치 {p['version']}({p['pc_live_date']})가 있었습니다: {p['note']}")
    return lines


def build_prompt(facts):
    return (
        "너는 게임 데이터 분석가다. 아래 JSON은 PUBG 경기 데이터를 집계한 숫자다.\n"
        "기획자가 읽을 한국어 요약을 3~4문장으로 써라.\n"
        "규칙: JSON에 있는 숫자만 그대로 쓴다. 새로운 숫자를 계산하거나 만들지 않는다. "
        "원인은 단정하지 말고 '가능성이 있다'로 쓴다. 패치가 있었다면 패치와의 관련 가능성을 언급한다. "
        "두 기간의 길이가 다르므로(기준 28일, 최근 7일) 경기 수는 총량이 아니라 matches_per_day(하루 평균)로 비교한다. "
        "JSON의 키 이름(diff_pctp, z, share_before_pct 등)을 문장에 그대로 쓰지 않는다. "
        "무기는 name 값으로 부르고, 비중 차이는 '%p'로 쓴다. z 값은 언급하지 않는다. "
        "경기 수는 우리가 수집한 양이므로 유저 참여도나 인기 변화로 해석하지 않는다. "
        "collection_changes에 항목이 있으면 수집 방식 변화도 원인 후보로 함께 언급한다. "
        "영어 단어를 섞지 않는다.\n\n" + json.dumps(facts, ensure_ascii=False)
    )


def numbers_in(text):
    return {n.rstrip(".") for n in re.findall(r"\d+(?:\.\d+)?", text.replace(",", ""))}


def allowed_numbers(facts):
    text = json.dumps(facts, ensure_ascii=False)
    nums = numbers_in(text)
    # 날짜 조각(12, 21 등)과 정수형 표기(6.0 -> 6)도 허용
    extra = set()
    for n in nums:
        if "." in n:
            extra.add(n.rstrip("0").rstrip("."))
    return nums | extra | {"7", "28"}


def check_ai_numbers(summary, facts):
    """AI 요약에 입력에 없는 숫자가 있으면 그 숫자들을 돌려줌 (비어 있으면 통과)"""
    return sorted(numbers_in(summary) - allowed_numbers(facts))


def ask_gemini(prompt, api_key, model, timeout=None):
    # 생각(thinking) 단계가 길면 응답이 늦어지므로 낮게 두고, 기다리는 시간은 환경 변수로 조절
    timeout = timeout or int(os.environ.get("GEMINI_TIMEOUT", "90"))
    response = requests.post(
        GEMINI_URL.format(model=model),
        headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
        json={
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"thinkingConfig": {"thinkingLevel": "low"}},
        },
        timeout=timeout,
    )
    response.raise_for_status()
    return response.json()["candidates"][0]["content"]["parts"][0]["text"].strip()


def ask_gemini_with_retry(prompt, api_key, model, attempts=3, sleep=None):
    """collect.py의 재시도와 같은 규칙: 429, 5xx, 타임아웃만 1초, 2초… 기다렸다가 다시 시도"""
    sleep = sleep or time.sleep
    for attempt in range(attempts):
        is_last = attempt == attempts - 1
        try:
            return ask_gemini(prompt, api_key, model)
        except requests.HTTPError as err:
            code = err.response.status_code
            if is_last or not (code == 429 or code >= 500):
                raise
        except (requests.Timeout, requests.ConnectionError):
            if is_last:
                raise
        sleep(2**attempt)
    raise RuntimeError("도달하지 않는 줄")


def ai_summary(facts):
    """(통과한 요약 또는 None, 상태 메시지, 제외된 요약 또는 None)

    입력에 없는 숫자가 나오면 그 숫자를 알려 주고 한 번 더 쓰게 한다.
    두 번째도 통과하지 못하면 요약은 쓰지 않고, 사람이 확인할 수 있게 제외된 글을 따로 남긴다.
    """
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        return None, "GEMINI_API_KEY가 없어 AI 요약을 건너뜀", None
    model = os.environ.get("GEMINI_MODEL", DEFAULT_MODEL)
    prompt = build_prompt(facts)
    try:
        summary = ask_gemini_with_retry(prompt, api_key, model)
        unknown = check_ai_numbers(summary, facts)
        if unknown:
            retry_prompt = (
                prompt
                + f"\n\n이전 답에 입력에 없는 숫자({', '.join(unknown)})가 있었다. "
                + "그 숫자를 쓰지 말고 JSON에 있는 숫자만으로 다시 써라."
            )
            first_unknown = unknown
            summary = ask_gemini_with_retry(retry_prompt, api_key, model)
            unknown = check_ai_numbers(summary, facts)
            if not unknown:
                status = f"AI 요약 사용 ({model}), 1차 숫자({', '.join(first_unknown)}) 제외 후 재작성, 숫자 검증 통과"
                return summary, status, None
    except requests.HTTPError as err:
        # 400 같은 응답이면 상태 코드를 남겨 원인을 찾을 수 있게 함 (키는 남기지 않음)
        return None, f"AI 요약 실패: HTTP {err.response.status_code}", None
    except (requests.RequestException, KeyError, IndexError, ValueError) as err:
        # 네트워크나 응답 형식 문제로 리포트 전체가 멈추지 않게 함
        return None, f"AI 요약 실패: {type(err).__name__}", None
    if unknown:
        return None, f"AI 요약에 입력에 없는 숫자({', '.join(unknown)})가 있어 제외함", summary
    return summary, f"AI 요약 사용 ({model}), 숫자 검증 통과", None


def pct(value):
    return "자료 없음" if value is None else f"{value}%"


def render(facts, rules, ai_text, ai_status, rejected=None):
    b, c = facts["baseline"], facts["current"]

    def period(label, w):
        return (
            f"- {label}: {w['from']} ~ {w['to']} ({w['days']}일, "
            f"경기 {w['matches']}건 = 하루 {w['matches_per_day']}건, 사람끼리 킬 {w['kills']}건)"
        )

    out = [
        f"# 일일 무기 메타 리포트 ({facts['report_date']})",
        "",
        period("기준 기간", b),
        period("비교 기간", c),
        f"- 명중 기준 헤드샷 비율: {pct(b['headshot_rate_by_hits_pct'])} → {pct(c['headshot_rate_by_hits_pct'])}",
        "",
        "## 자동 탐지 결과 (규칙 기반)",
    ]
    out += [f"- {line}" for line in rules]
    if facts["weapon_changes"]:
        out += ["", "| 무기 | 기준 비중(%) | 최근 비중(%) | 차이(%p) | z |", "|---|---|---|---|---|"]
        out += [
            f"| {x['name']} | {x['share_before_pct']} | {x['share_after_pct']} | {x['diff_pctp']} | {x['z']} |"
            for x in facts["weapon_changes"]
        ]
    out += ["", "## AI 요약", ai_text if ai_text else "(없음)", "", f"_{ai_status}_", ""]
    if rejected:
        out += ["## 검증에서 제외된 AI 요약 (사람 확인용, 결론에 쓰지 않음)", "", f"> {rejected}", ""]
    return "\n".join(out)


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    end = date.fromisoformat(argv[0]) if argv else datetime.now(REPORT_TZ).date()
    with psycopg.connect(get_conninfo()) as conn, conn.cursor() as cur:
        facts = build_facts(cur, end)
    rules = rule_summary(facts)
    ai_text, ai_status, rejected = ai_summary(facts)
    path = Path("reports") / f"daily_{end.isoformat()}.md"
    path.parent.mkdir(exist_ok=True)
    path.write_text(render(facts, rules, ai_text, ai_status, rejected), encoding="utf-8")
    print(f"리포트 저장: {path} / {ai_status}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
