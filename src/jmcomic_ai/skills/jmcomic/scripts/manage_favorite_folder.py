#!/usr/bin/env python3
"""Manage favorite folders or move a saved album."""

import argparse

try:
    from ._script_utils import run_json_command
except ImportError:
    from _script_utils import run_json_command  # type: ignore[no-redef]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True)
    for command, method in (
        ("create", "create_favorite_folder"),
        ("rename", "rename_favorite_folder"),
        ("delete", "delete_favorite_folder"),
        ("move", "move_favorite_album"),
    ):
        sub = commands.add_parser(command)
        sub.set_defaults(method=method)
        sub.add_argument("--option", help="Path to option.yml")
        sub.add_argument("--username", default="", help="HTML account name")
        if command != "create":
            sub.add_argument("--folder-id", required=True)
        if command in ("create", "rename"):
            sub.add_argument("--folder-name", "--name", required=True)
        if command == "move":
            sub.add_argument("--album-id", "--id", required=True)

    run_json_command(parser)


if __name__ == "__main__":
    main()
