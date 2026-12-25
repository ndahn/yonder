from typing import ClassVar
import re
from pathlib import Path
from Crypto.Cipher import AES

from yonder.enums import Game, EnumWithUnknown
from yonder.util import logger
from .data.actormixer_summary import AmxSummary
from .data.gamesync_summary import GameSyncSummary
from .steam import find_game_folder


_undefined = object()


class GameObjects:
    game: ClassVar[Game]
    steam_app_id: ClassVar[int]
    regbin_key: ClassVar[bytes]
    rtpc_params: ClassVar[type[EnumWithUnknown]]
    game_syncs: ClassVar[GameSyncSummary]
    amx_summary: ClassVar[AmxSummary]

    @classmethod
    def get_game_path(cls, default: Path = _undefined) -> Path:
        try:
            return find_game_folder(cls.steam_app_id) / "Game"
        except FileNotFoundError:
            if default is not _undefined:
                return default
            raise


_selected_game: GameObjects = None


def set_game(game: Game) -> None:
    global _selected_game
    _selected_game = get_game_objects(game)


def get_selected_game() -> type[GameObjects]:
    return _selected_game


def get_game_objects(game: Game) -> type[GameObjects]:
    # Need to load these for subclass discovery even if we're not using them here
    from .eldenring import GameEldenring  # noqa: F401
    from .nightreign import GameNightreign  # noqa: F401
    from .armoredcore6 import GameArmoredCore6  # noqa: F401

    for game_spec in GameObjects.__subclasses__():
        if game_spec.game == game:
            return game_spec

    raise ValueError(f"Game {game} is not supported yet")


def guess_game(path: Path) -> Game:
    # The path itself is checked for hints last
    original_path = path

    # Search for more reliable clues first
    while True:
        regbin = path / "regulation.bin"
        if regbin.is_file():
            # Check if we can decrypt the regbin with a known key
            data = regbin.read_bytes()
            for game_spec in GameObjects.__subclasses__():
                iv = data[:16]
                encrypted = data[16:]

                # Pad to block size (16)
                remainder = len(encrypted) % 16
                if remainder > 0:
                    encrypted += b"\x00" * (16 - remainder)

                try:
                    cipher = AES.new(game_spec.regbin_key, AES.MODE_CBC, iv=iv)
                except ValueError as e:
                    # An invalid key must not prevent checking the other games
                    logger.warning(f"Invalid regulation key for {game_spec.game}: {e}")
                    continue

                content = cipher.decrypt(encrypted)
                if content[:3].decode(errors="ignore") == "DCX":
                    return game_spec.game

        me3profile = next(path.glob("*.me3"), None)
        if me3profile:
            # If we can find an me3 profile it's somewhat safe to assume it's related
            # to this soundbank
            for line in me3profile.read_text().splitlines():
                if re.match(r"^game\s*=.*", line):
                    line = line.lower()

                    if "eldenring" in line:
                        return Game.EldenRing
                    if "nightreign" in line:
                        return Game.Nightreign
                    if "armoredcore6" in line:
                        return Game.ArmoredCore6

        path = path.parent
        if path.parent == path:
            break

    # Check if the path can give us any hints
    path_str = str(original_path).lower()

    if "nightreign" in path_str:
        return Game.Nightreign

    if re.search(r"elden.ring", path_str):
        return Game.EldenRing

    if re.search(r"armored.core", path_str):
        return Game.ArmoredCore6

    return None
