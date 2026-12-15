#!/usr/bin/env python3
"""Post, reply to or delete an album comment."""

import argparse

try:
    from ._script_utils import run_json_command
except ImportError:
    from _script_utils import run_json_command  # type: ignore[no-redef]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True)
    post = commands.add_parser("post")
    post.set_defaults(method="post_album_comment")
    post.add_argument("--album-id", "--id", required=True)
    post.add_argument("--comment", required=True)
    post.add_argument("--reply-comment-id", default="")
    delete = commands.add_parser("delete", help="API only")
    delete.set_defaults(method="delete_album_comment")
    delete.add_argument("--comment-id", required=True)
    delete.add_argument("--album-id", default="")
    for sub in (post, delete):
        sub.add_argument("--option", help="Path to option.yml")

    run_json_command(parser)


if __name__ == "__main__":
    main()
