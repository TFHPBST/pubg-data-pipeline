-- 명중 기준 헤드샷 비율 (56일차)
-- 명중: 피해량 > 0인 총기 명중만 (기절한 사람 사격 제외), 사람이 사람을 맞힌 경우만
-- 보정: 전체 비율의 가상 명중 m = 100발을 더함
WITH hits AS (
    SELECT attacker AS account_id,
           count(*) AS hits,
           count(*) FILTER (WHERE body_part = 'HeadShot') AS head_hits
    FROM gun_hits
    WHERE damage > 0
      AND attacker LIKE 'account.%'
      AND victim LIKE 'account.%'
    GROUP BY attacker
),
prior AS (
    SELECT sum(head_hits)::numeric / sum(hits) AS p
    FROM hits
)
SELECT 'p_' || left(md5(h.account_id), 8) AS player,
       s.matches_played,
       h.hits,
       h.head_hits,
       round(100.0 * h.head_hits / h.hits, 1) AS hit_hs_pct,
       round(100.0 * (h.head_hits + 100 * prior.p) / (h.hits + 100), 1) AS adj_hit_hs_pct,
       round(100.0 * s.headshot_ratio, 1) AS kill_hs_pct
FROM hits h
JOIN player_stats s ON s.account_id = h.account_id
CROSS JOIN prior
WHERE s.matches_played >= 5
ORDER BY adj_hit_hs_pct DESC
LIMIT 15;