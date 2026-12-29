"""Run a Gatekeeper wrapper command against its local source build in a disposable maintainer check.

Usage: python3 -IB tools/source_build.py WRAPPER COMMAND [ARGS...]
"""
import importlib.util
import sys

spec = importlib.util.spec_from_file_location("pstack_source_build", sys.argv[1])
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)
gate.release = lambda: (gate.runtime(), None, None)
sys.argv = sys.argv[1:]
sys.exit(gate.main())
