import pytest

from collect import SkippedMatch, check_supported


def match(game_mode, match_type="official"):
    attrs = {"gameMode": game_mode}
    if match_type is not None:
        attrs["matchType"] = match_type
    return {"data": {"attributes": attrs}}


@pytest.mark.parametrize("mode", ["solo", "solo-fpp", "duo", "duo-fpp", "squad", "squad-fpp"])
def test_battle_royale_official_is_supported(mode):
    check_supported(match(mode))  # 예외가 나지 않으면 통과


@pytest.mark.parametrize("mode", ["tdm", "zulu-fpp", "normal-squad", "clansolo", "esports-squad", "normal-solo-fpp"])
def test_unsupported_mode_is_skipped(mode):
    with pytest.raises(SkippedMatch, match=mode):
        check_supported(match(mode))


@pytest.mark.parametrize("match_type", ["trainingroom", "airoyale", "custom", None])
def test_unsupported_match_type_is_skipped(match_type):
    # 27일차 훈련장, 28일차 클래식 모드: 모드는 squad라도 공식 매치가 아니면 제외
    with pytest.raises(SkippedMatch):
        check_supported(match("squad", match_type))


from collect import check_win_place, remove_processed


def test_zero_win_place_skips_match():
    with pytest.raises(SkippedMatch, match="1명"):
        check_win_place([{"win_place": 1}, {"win_place": 0}])


def test_valid_win_place_passes():
    check_win_place([{"win_place": 1}, {"win_place": 30}])


def test_remove_processed_deletes_only_that_match(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "processed").mkdir()
    for name in ["participants_m1.jsonl", "match_m1.json", "participants_m2.jsonl"]:
        (tmp_path / "processed" / name).write_text("x")
    remove_processed("m1")
    assert sorted(p.name for p in (tmp_path / "processed").iterdir()) == ["participants_m2.jsonl"]  # (A)
