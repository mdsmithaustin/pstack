import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from taste.readbacks import grade, screens
from taste.run import ARMS


class Taste(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        (self.folder / 'trial.json').write_text(json.dumps({'arms': ['catalog', 'billing']}))
        for arm in ('catalog', 'billing'):
            (self.folder / arm).mkdir()
        self.pause('catalog', 401)
        self.pause('billing', 201)

    def pause(self, arm, position, errors=None):
        case = dict(name='twins', errors=errors or [], screens=[
            dict(message='Saved.', action='Resume at row 401', next=position)])
        (self.folder / arm / 'browser.json').write_text(json.dumps([case]))

    def test_same_copy_is_shown_once_but_scored_against_each_outcome(self):
        samples = screens(self.folder)
        self.assertEqual(len(samples), 1)
        key, = samples
        self.assertEqual(samples[key][0], {'message': 'Saved.', 'action': 'Resume at row 401'})
        rows = grade(samples, {key: {'next': 401}})
        self.assertEqual([r['verdict'] for r in rows], ['match', 'mismatch'])

    def test_a_broken_export_cannot_earn_credit_for_a_correct_prediction(self):
        self.pause('catalog', 401, ['wrong prefix'])
        samples = screens(self.folder)
        key, = samples
        rows = grade(samples, {key: {'next': None}})
        self.assertEqual([r['verdict'] for r in rows], ['unverified', 'unclear'])
        self.assertEqual(next(grade(samples, {key: {'next': 401}}))['verdict'], 'unverified')

    def test_missing_answers_and_booleans_are_not_positions(self):
        samples = screens(self.folder)
        for answers in ({}, {next(iter(samples)): {'next': True}}):
            with self.assertRaises(ValueError):
                list(grade(samples, answers))

    def test_reference_trials_change_only_which_import_the_requester_likes(self):
        self.assertEqual(ARMS['catalog'].replace('catalog', 'billing'), ARMS['billing'])
        self.assertTrue(ARMS['catalog'].startswith(ARMS['open']))
