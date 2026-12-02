-- 검토 후보 v2 (58일차)
-- 대상: 5경기 이상, 사람 대상 명중 100발 이상
-- 주 지표: 무기 구성을 고려한 헤드샷의 z 점수 (실제 - 기대) / 우연에 의한 흔들림
-- 참고 지표: 보정 매치당 킬 (m = 10)
WITH h AS (
    SELECT attacker, weapon, body_part
    FROM gun_hits
    WHERE damage > 0
      AND attacker LIKE 'account.%'
      AND victim LIKE 'account.%'
),
w AS (
    SELECT weapon, avg((body_part = 'HeadShot')::int) AS rate
    FROM h
    GROUP BY weapon
),
p AS (
    SELECT h.attacker AS account_id,
           count(*) AS hits,
           count(*) FILTER (WHERE h.body_part = 'HeadShot') AS head_hits,
           sum(w.rate) AS expected_head
    FROM h
    JOIN w USING (weapon)
    GROUP BY h.attacker
),
prior AS (
    SELECT sum(human_kills)::numeric / sum(matches_played) AS kpm
    FROM player_stats
)
SELECT 'p_' || left(md5(p.account_id), 8) AS player,
       s.matches_played,
       p.hits,
       p.head_hits,
       round(p.expected_head, 1) AS expected_head,
       round(p.head_hits / p.expected_head, 2) AS ratio,
       round((p.head_hits - p.expected_head)
             / sqrt(p.expected_head * (1 - p.expected_head / p.hits)), 1) AS z,
       round((s.human_kills + 10 * prior.kpm) / (s.matches_played + 10), 2) AS adj_kpm
FROM p
JOIN player_stats s ON s.account_id = p.account_id
CROSS JOIN prior
WHERE s.matches_played >= 5
  AND p.hits >= 100
ORDER BY z DESC
LIMIT 15;