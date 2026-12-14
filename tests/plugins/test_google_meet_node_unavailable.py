"""``hermes meet node`` must fail cleanly when the node module can't import.

Regression for R260: the fallback callback closed over the ``except``
target, which Python unbinds when the block exits, so invoking the
fallback raised NameError instead of printing the import failure.
"""

from __future__ import annotations

import argparse
import sys

import pytest


def test_node_fallback_reports_import_failure(monkeypatch, capsys):
    from plugins.google_meet import cli as meet_cli

    # A None entry in sys.modules makes ``import`` raise ImportError.
    monkeypatch.setitem(sys.modules, "plugins.google_meet.node.cli", None)

    parser = argparse.ArgumentParser(prog="hermes meet")
    meet_cli.register_cli(parser)
    args = parser.parse_args(["node"])

    assert args.meet_command == "node"
    assert args.func is not meet_cli.meet_command

    rc = meet_cli.meet_command(args)

    assert rc == 1
    out = capsys.readouterr().out
    assert "hermes meet node: module unavailable" in out
    # The original import failure reaches the user.
    assert "plugins.google_meet.node.cli" in out
