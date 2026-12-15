#!/usr/bin/env python3
"""Manage account activity and read profile data."""

import argparse

try:
    from ._script_utils import run_json_command
except ImportError:
    from _script_utils import run_json_command  # type: ignore[no-redef]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True)
    for command, method in (
        ("like", "like_album"),
        ("watch-list", "browse_watch_list"),
        ("delete-watch", "delete_watch_list"),
        ("tracking", "browse_album_tracking"),
        ("is-tracked", "check_album_tracking"),
        ("toggle-tracking", "toggle_album_tracking"),
        ("favorite-tags", "get_favorite_tags"),
        ("update-tags", "update_favorite_tags"),
        ("profile", "get_user_profile"),
    ):
        sub = commands.add_parser(command)
        sub.set_defaults(method=method)
        sub.add_argument("--option", help="Path to option.yml")
        if command in ("like", "delete-watch", "is-tracked", "toggle-tracking"):
            sub.add_argument("--album-id", "--id", required=True)
        if command in ("watch-list", "tracking", "profile"):
            sub.add_argument("--username", default="", help="HTML account name")
        if command in ("watch-list", "tracking"):
            sub.add_argument("--page", type=int, default=1)
        elif command == "profile":
            sub.add_argument("--user-id", default="", help="API user ID")
        elif command == "update-tags":
            sub.add_argument("--tags", required=True, help="Comma-separated tags")
            sub.add_argument("--action", default="add", choices=["add", "remove"])

    run_json_command(parser)


if __name__ == "__main__":
    main()
