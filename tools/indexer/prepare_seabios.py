"""Give Clang byte-sized operands in SeaBIOS's size-dispatched segment macros."""

import argparse
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    source = args.source.resolve()
    original = source / "src/farptr.h"
    text = original.read_text()
    # GCC delays checking the Q constraint in branches eliminated by sizeof;
    # Clang checks all branches, including ones with a wider or struct value.
    # Preserve the selected byte operation without adding any record types.
    replacements = {
        '"=Qi"(value)': '"=q"(*(u8 *)&(value))',
        '"Q"(value)': '"q"(({ typeof(value) __se_byte = (value); *(u8 *)&__se_byte; }))',
    }
    for old, new in replacements.items():
        if text.count(old) != 1:
            raise ValueError(f"Unexpected SeaBIOS segment macro: {old}")
        text = text.replace(old, new)
    directory = source / ".struct-explorer"
    directory.mkdir(exist_ok=True)
    overlay = directory / "farptr-byte-operands.h"
    overlay.write_text(text)
    (directory / "vfs-byte-operands.json").write_text(
        json.dumps(
            {
                "version": 0,
                "use-external-names": False,
                "roots": [
                    {
                        "type": "file",
                        "name": str(original),
                        "external-contents": str(overlay),
                    }
                ],
            },
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    main()
