#!/usr/bin/env python3
"""Discover weekly picks, series, hot tags and new or random albums."""

import argparse

try:
    from ._script_utils import run_json_command
except ImportError:
    from _script_utils import run_json_command  # type: ignore[no-redef]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True)
    for command, method in (
        ("week", "get_week_picks"),
        ("serialization", "browse_serialization"),
        ("hot-tags", "get_hot_tags"),
        ("latest", "browse_latest_albums"),
        ("random", "get_random_recommendations"),
    ):
        sub = commands.add_parser(command)
        sub.set_defaults(method=method)
        sub.add_argument("--option", help="Path to option.yml")
        if command in ("week", "serialization", "latest"):
            sub.add_argument("--page", type=int, default=1)
        if command == "week":
            sub.add_argument("--category-id", default="", help="Issue ID, defaults to latest")
            sub.add_argument("--week-type", default="manga", choices=["manga", "another"])
            sub.add_argument("--include-catalog", action="store_true")
        elif command == "serialization":
            sub.add_argument("--weekday", default="0", help="0 (completed) or 1-7")
            sub.add_argument("--category", default="all", choices=["all", "manga", "hanman"])

    run_json_command(parser)


if __name__ == "__main__":
    main()
