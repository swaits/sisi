"""Standard library modules sisi uses, imported at startup in every process the tests start.

bin/sisi points sys.pycache_prefix at SISI_STATE, so in each test's fresh temporary home the first command compiled
the standard library again: about half a second of CPU where a warm start takes a tenth. Imported here, before that
is set, they load the interpreter's own bytecode. Not under -X importtime: a test compares our share of imports with
the standard library's.
"""
import sys

if "importtime" not in sys._xoptions:
    import contextlib, difflib, fcntl, fnmatch, glob, hashlib, json, math, random, re, shlex, shutil, stat, subprocess, tempfile
