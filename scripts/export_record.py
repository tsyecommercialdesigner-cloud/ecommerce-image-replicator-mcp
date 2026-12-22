"""Operator only. Export pins after the original publication has completed."""

import argparse

import verify_release as vr

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag")
    parser.add_argument("commit")
    args = parser.parse_args()
    print(vr.export_record(args.tag, args.commit).decode("utf8"))
