from typing import Any

# provider-documented: these maps are the JSON bodies of .dandy/ide/workspace.json, so json.load hands
# back whatever the file holds; an older or hand-edited snapshot must still read, and to_dict must be
# able to write back exactly what came in. No type in this repo can promise a value type here.
JsonObject = dict[str, Any]
