"""Supply the Linux UAPI expected by BusyBox's CBQ traffic-control support."""

import argparse
import hashlib
import urllib.request
from pathlib import Path

REVISION = "0dd3ee31125508cd67f7e7172247f05b7fd1753a"
SHA256 = "dea388b1497f3f47ed82145fce9569895643146f3f790c152ea6c3abb6e03ee2"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    path = args.source / "build/kernel-uapi/linux/pkt_sched.h"
    if path.exists():
        contents = path.read_bytes()
    else:
        url = (
            f"https://raw.githubusercontent.com/torvalds/linux/{REVISION}/"
            "include/uapi/linux/pkt_sched.h"
        )
        with urllib.request.urlopen(url, timeout=60) as response:
            contents = response.read()
    if hashlib.sha256(contents).hexdigest() != SHA256:
        raise ValueError(f"Unexpected Linux UAPI contents: {path}")
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(contents)


if __name__ == "__main__":
    main()
