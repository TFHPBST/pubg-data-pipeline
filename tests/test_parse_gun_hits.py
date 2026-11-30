import pytest

from collect import SkippedMatch, parse_gun_hits

IDS = {"account.a", "account.b", "ai.1"}


def dmg(
    attacker="account.a",
    victim="account.b",
    category="Damage_Gun",
    reason="HeadShot",
    damage=30.0,
    dbno=False,
    attack_id=1,
):
    return {
        "_T": "LogPlayerTakeDamage",
        "_D": "2026-11-01T00:00:00Z",
        "attackId": attack_id,
        "attacker": None if attacker is None else {"accountId": attacker},
        "victim": {"accountId": victim, "isDBNO": dbno},
        "damageTypeCategory": category,
        "damageReason": reason,
        "damageCauserName": "WeapAK47_C",
        "damage": damage,
        "isThroughPenetrableWall": False,
    }


def test_keeps_only_gun_damage():
    tel = [{"_T": "LogMatchStart"}, dmg(), dmg(attacker=None, category="Damage_BlueZone", reason="NonSpecific")]
    rows, excluded = parse_gun_hits(tel, "m1", IDS)
    assert len(rows) == 1
    assert rows[0]["event_index"] == 1  # (A) telemetry 안에서 몇 번째인가 (0부터)


def test_zero_damage_is_kept_with_dbno_flag():
    rows, _ = parse_gun_hits([dmg(damage=0, dbno=True)], "m1", IDS)
    assert (rows[0]["damage"], rows[0]["victim_dbno"]) == (0, True)


def test_nonspecific_is_kept():
    rows, _ = parse_gun_hits([dmg(reason="NonSpecific")], "m1", IDS)
    assert rows[0]["body_part"] == "NonSpecific"


def test_unknown_body_part_skips_match():
    with pytest.raises(SkippedMatch):
        parse_gun_hits([dmg(reason="TailShot")], "m1", IDS)


def test_non_participant_is_excluded_with_reason():
    rows, excluded = parse_gun_hits([dmg(attacker="account.zzz")], "m1", IDS)
    assert rows == []
    assert excluded == {"참가자 목록에 없음": 1}  # (B)
