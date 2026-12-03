import unittest

from units import zero


class UnitsTest(unittest.TestCase):
    def test_zero(self):
        self.assertEqual(zero(), 0)
