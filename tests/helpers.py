import json

from yonder.util import resource_data


def empty_bank_data() -> dict:
    """The bundled empty soundbank (2 attenuations, 2 actor mixers) as raw json data."""
    return json.loads(resource_data("empty_soundbank.json"))


def strip_sizes(data):
    """Remove all "size" keys, which yonder deliberately resets and rewwise recalculates."""
    if isinstance(data, dict):
        return {k: strip_sizes(v) for k, v in data.items() if k != "size"}
    if isinstance(data, list):
        return [strip_sizes(x) for x in data]
    return data


def json_roundtrip(data):
    """Pass data through the json module, the same way it would be saved to disk."""
    return json.loads(json.dumps(data))
