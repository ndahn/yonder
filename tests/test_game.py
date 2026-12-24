from __future__ import annotations
from pathlib import Path

import pytest

from yonder.enums import Game
from yonder.game import get_game_objects, guess_game, set_game, get_selected_game
from yonder.game import steam


@pytest.mark.parametrize("game", list(Game))
def test_game_objects(game: Game):
    spec = get_game_objects(game)
    assert spec.game == game
    assert spec.game_syncs.states
    assert spec.rtpc_params


@pytest.mark.xfail(strict=True, reason="BUG: the AC6 regulation key is one byte short")
def test_ac6_regbin_key():
    # AES-256 keys have 32 bytes
    assert len(get_game_objects(Game.ArmoredCore6).regbin_key) == 32


@pytest.mark.xfail(
    strict=True, reason="BUG: guess_game fails for unknown regulation files"
)
def test_guess_game_unknown_regulation(tmp_path: Path):
    (tmp_path / "regulation.bin").write_bytes(bytes(range(256)) * 4)
    assert guess_game(tmp_path) is None


def test_set_game(monkeypatch):
    from yonder.game import game as game_module

    monkeypatch.setattr(game_module, "_selected_game", get_selected_game())
    set_game(Game.Nightreign)
    assert get_selected_game().game == Game.Nightreign


@pytest.mark.parametrize(
    "line,game",
    [
        ('game = "eldenring"', Game.EldenRing),
        ('game = "nightreign"', Game.Nightreign),
        ("game = armoredcore6", Game.ArmoredCore6),
    ],
)
def test_guess_game_from_me3_profile(tmp_path: Path, line: str, game: Game):
    mod = tmp_path / "my_mod"
    (mod / "sd").mkdir(parents=True)
    (mod / "profile.me3").write_text(f'profileVersion = "v1"\n{line}\n')
    assert guess_game(mod / "sd") == game


def test_guess_game_unknown(tmp_path: Path):
    assert guess_game(tmp_path / "some" / "folder") is None


@pytest.mark.xfail(
    strict=True, reason="BUG: guess_game ignores the names of the given folders"
)
@pytest.mark.parametrize(
    "folder,game",
    [
        ("ELDEN RING/Game", Game.EldenRing),
        ("ELDEN RING NIGHTREIGN/Game", Game.Nightreign),
        ("ARMORED CORE VI FIRES OF RUBICON/Game", Game.ArmoredCore6),
    ],
)
def test_guess_game_from_path(tmp_path: Path, folder: str, game: Game):
    path = tmp_path / folder
    path.mkdir(parents=True)
    assert guess_game(path) == game


def test_find_game_folder(tmp_path: Path, monkeypatch):
    root = tmp_path / "Steam"
    lib = tmp_path / "Library"
    (root / "steamapps").mkdir(parents=True)
    (lib / "steamapps").mkdir(parents=True)
    (root / "steamapps" / "libraryfolders.vdf").write_text(
        f'"libraryfolders"\n{{\n\t"0"\n\t{{\n\t\t"path"\t\t"{root}"\n\t}}\n'
        f'\t"1"\n\t{{\n\t\t"path"\t\t"{lib}"\n\t}}\n}}\n'
    )
    (lib / "steamapps" / "appmanifest_1245620.acf").write_text(
        '"AppState"\n{\n\t"installdir"\t\t"ELDEN RING"\n}\n'
    )
    monkeypatch.setattr(steam, "get_steam_root", lambda: root)

    assert steam.find_game_folder(1245620) == lib / "steamapps/common/ELDEN RING"
    with pytest.raises(FileNotFoundError):
        steam.find_game_folder(42)


def test_get_game_path_default(monkeypatch):
    def no_steam():
        raise FileNotFoundError("steam install not found")

    monkeypatch.setattr(steam, "get_steam_root", no_steam)
    spec = get_game_objects(Game.EldenRing)
    assert spec.get_game_path(None) is None
    with pytest.raises(FileNotFoundError):
        spec.get_game_path()
