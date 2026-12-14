"""Inputs for grading historical --skills-at runs, from the last routed tree."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import live
import oracles

PRE_PORT = "cf54b92ce12bf16e11d82ca04cbdf1ecf75e3e7e"


def plan_inputs():
    """Give receipt producers and the grader the same historical playbooks for this test module."""
    root = Path(unittest.enterModuleContext(tempfile.TemporaryDirectory())).resolve()
    live.install_tree(PRE_PORT, root / "skills")
    unittest.enterModuleContext(mock.patch.object(oracles, "ROOT", root))
    return root / "skills"
