#!/usr/bin/env python3
"""Make a folder of the fictional test family's photos with XMP face names, ratings and
dates, for trying Paper Folk's folder source (see tests/photo_folder.py).

    python tools/testdata/make_photo_folder.py /tmp/family-folder
"""

import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tests"))

from photo_folder import make  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("dest")
    args = ap.parse_args()
    if os.path.exists(args.dest) and os.listdir(args.dest):
        sys.exit(f"{args.dest} is not empty")
    print(f"{len(make(args.dest))} photos with XMP in {args.dest}")


if __name__ == "__main__":
    main()
