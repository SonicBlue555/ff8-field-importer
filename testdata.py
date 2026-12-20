"""Locate the FF8 PC Data folder for the tests and helper scripts.

The add-on itself has no default folder (set it in Blender's preferences).
Tests/tools take the folder from an explicit argument, or the FF8_DATA
environment variable; otherwise they exit with a usage message.
"""
import os
import sys


def data_dir(arg=None):
    path = arg or os.environ.get("FF8_DATA")
    if not path:
        sys.exit("FF8 Data folder not set: pass it as an argument or set "
                 "FF8_DATA (the folder containing field.fi, field.fl, field.fs).")
    return path


def after_dashdash():
    """Arguments after `--` (Blender's --python script args)."""
    argv = sys.argv
    return argv[argv.index("--") + 1:] if "--" in argv else []
