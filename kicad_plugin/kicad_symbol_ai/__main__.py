"""Command line: python -m kicad_symbol_ai list|install ...  (works without KiCad running)."""

from __future__ import annotations

import argparse
import os
import sys

from . import core


def _build_parser():
    p = argparse.ArgumentParser(prog="kicad_symbol_ai", description="Import parts from KiCad Symbol AI into KiCad.")
    p.add_argument("--url", default=core.DEFAULT_URL, help="backend address (default %(default)s)")
    sub = p.add_subparsers(dest="cmd", required=True)
    ls = sub.add_parser("list", help="list parts on the backend")
    ls.add_argument("query", nargs="?", default="")
    lg = sub.add_parser("login", help="sign in (only needed when the backend has accounts turned on)")
    lg.add_argument("account", help="the email you registered with")
    sub.add_parser("logout", help="forget the saved sign-in")
    ins = sub.add_parser("install", help="install a part (by part number or id)")
    ins.add_argument("part", help="part number (exact, case-insensitive) or project id")
    ins.add_argument("--install-dir", default=None)
    ins.add_argument("--config-dir", action="append", default=None, help="KiCad settings folder (repeatable; default: auto-detect)")
    return p


def resolve_part(base_url, text):
    """Part number or id -> project id. Exact id first, then exact part number; refuses ambiguity."""
    items = core.list_parts(base_url, "", 200) if len(text) == 32 else core.list_parts(base_url, text, 200)
    exact_id = [i for i in items if i["id"] == text]
    if exact_id:
        return exact_id[0]["id"], exact_id[0]["part_number"]
    exact = [i for i in items if i["part_number"].lower() == text.lower()]
    if len(exact) == 1:
        return exact[0]["id"], exact[0]["part_number"]
    if len(exact) > 1:
        raise core.PluginError("%d parts are named %s; use the id instead (see 'list')" % (len(exact), text))
    raise core.PluginError("No part named %r on the backend" % text)


def main(argv=None, out=None, getpass_fn=None):
    out = out or sys.stdout
    args = _build_parser().parse_args(argv)
    try:
        if args.cmd == "login":
            import getpass
            pw = (getpass_fn or getpass.getpass)("Password: ")
            core.save_token(core.login(args.url, args.account, pw))
            print("Signed in. Token saved to %s" % core.TOKEN_FILE, file=out)
            return 0
        if args.cmd == "logout":
            try:
                os.remove(core.TOKEN_FILE)
            except OSError:
                pass
            print("Signed out.", file=out)
            return 0
        if args.cmd == "list":
            for i in core.list_parts(args.url, args.query):
                print("%s  %-24s %s" % (i["id"], i["part_number"], i.get("status", "")), file=out)
            return 0
        pid, name = resolve_part(args.url, args.part)
        res = core.import_part(args.url, pid, args.install_dir, args.config_dir)
        print("Installed %s\n%s" % (name, res.summary()), file=out)
        return 0
    except core.PluginError as exc:
        print("Error: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
