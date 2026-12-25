"""Build the template for new soundbanks (resources/empty_soundbank.json).

The template holds the vanilla root actor mixers of Elden Ring's common use cases, each
with one child for the new bank's sounds. The children are named "yonder_<use case>",
which Soundbank.create_empty_soundbank replaces with the name of the new bank.

Usage:
    python build_empty_template.py <cs_main> <cs_smain> <vcmain> <aeg009_200>

Each argument is an unpacked soundbank (its folder or soundbank.json). Any aeg bank with
the Asset actor mixer will do.
"""

import argparse
import copy
import json
from pathlib import Path

from yonder.enums import PropID
from yonder.types import ActorMixer, HIRCNode
from yonder.types.serialization import serialize


TEMPLATE = Path(__file__).parent.parent / "resources" / "empty_soundbank.json"


def load_hirc(path: Path) -> dict[int, dict]:
    if path.is_dir():
        path = path / "soundbank.json"

    data = json.loads(path.read_text())
    for sec in data["sections"]:
        if "HIRC" in sec["body"]:
            return {
                next(iter(obj["id"].values())): obj
                for obj in sec["body"]["HIRC"]["objects"]
            }

    raise ValueError(f"{path} has no HIRC section")


def build_template(banks: dict[str, dict[int, dict]]) -> list[HIRCNode]:
    def get_node(bank: str, nid: int) -> HIRCNode:
        return HIRCNode.from_dict(copy.deepcopy(banks[bank][nid]))

    def plain(name: str, root: int) -> ActorMixer:
        return ActorMixer.new(name, parent=root)

    def sfx(name: str, root: int) -> ActorMixer:
        # cs_main's actor mixer for "s" sounds, e.g. spells
        amx = get_node("cs_main", 61849273)
        amx.name = name
        amx.children.clear()
        return amx

    def voice(name: str, root: int) -> ActorMixer:
        # The most common setup of the dialog banks (vcXXX)
        return ActorMixer.new(
            name,
            override_bus_id=1862294529,  # Ducking_BattleVoice_Default
            parent=root,
            props={PropID.GameAuxSendVolume: -6.0, PropID.Priority: 80.0},
        )

    # Roots are taken from banks the game always loads, as their copies are the ones used
    use_cases = [
        ("yonder_enemy", "cs_main", 152600961, plain),
        ("yonder_player", "cs_main", 855533467, plain),
        ("yonder_sfx", "cs_main", 230835558, sfx),
        ("yonder_mapenv", "cs_main", 278790869, plain),
        ("yonder_asset", "aeg", 877906112, plain),
        ("yonder_voice", "vcmain", 358758978, voice),
        ("yonder_bossbattle", "cs_smain", 196726364, plain),
    ]

    hierarchy = []
    attenuations = {}

    for name, bank, root_id, make_child in use_cases:
        root = get_node(bank, root_id)
        child = make_child(name, root_id)
        root.children.clear()
        root.children.add(child.id)
        hierarchy += [child, root]

        for node in (root, child):
            att = int(node.get_property(PropID.AttenuationID, 0))
            if att:
                src = (
                    bank
                    if att in banks[bank]
                    else next(b for b in banks if att in banks[b])
                )
                attenuations[att] = get_node(src, att)

    # Referenced nodes must come first
    return [attenuations[a] for a in sorted(attenuations)] + hierarchy


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("cs_main", type=Path)
    parser.add_argument("cs_smain", type=Path)
    parser.add_argument("vcmain", type=Path)
    parser.add_argument("aeg", type=Path)
    parser.add_argument("-o", "--output", type=Path, default=TEMPLATE)
    args = parser.parse_args()

    banks = {
        key: load_hirc(getattr(args, key))
        for key in ("cs_main", "cs_smain", "vcmain", "aeg")
    }
    nodes = build_template(banks)

    # Keep the other sections of the current template
    template = json.loads(TEMPLATE.read_text())
    for sec in template["sections"]:
        if "HIRC" in sec["body"]:
            sec["body"]["HIRC"]["objects"] = [serialize(n) for n in nodes]
            sec["body"]["HIRC"]["object_count"] = len(nodes)

    with args.output.open("w") as f:
        json.dump(template, f, indent=2)

    print(f"Wrote {len(nodes)} nodes to {args.output}")
