"""Import TDX ABI ZIP tables using the Intel metadata-table format."""

import json
import zipfile


def read_abi(path, scopes):
    fields = []
    with zipfile.ZipFile(path) as archive:
        for scope in scopes:
            member = f"JSON/{scope}.json"
            try:
                table = json.loads(archive.read(member))
                version = table["Header"]["Version"]
                rows = table["Fields"]
                if not isinstance(rows, list) or not all(
                    isinstance(row, dict) and isinstance(row.get("Field Name"), str)
                    for row in rows
                ):
                    raise ValueError("Fields must be objects with a Field Name string")
            except (KeyError, TypeError, ValueError) as error:
                raise ValueError(f"Invalid ABI table {member}: {error}") from error
            fields.extend({**row, "scope": scope, "version": version} for row in rows)
    return {"archive": path.name, "fields": fields}
