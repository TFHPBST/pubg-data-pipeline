-- 무기 구성을 고려한 헤드샷 비율 (57일차)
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
)
SELECT 'p_' || left(md5(p.account_id), 8) AS player,
       s.matches_played,
       p.hits,
       p.head_hits,
       round(p.expected_head, 1) AS expected_head,
       round(p.head_hits / p.expected_head, 2) AS ratio,
       round((p.head_hits + 12) / (p.expected_head + 12), 2) AS adj_ratio
FROM p
JOIN player_stats s ON s.account_id = p.account_id
WHERE s.matches_played >= 5
ORDER BY adj_ratio DESC
LIMIT 15;