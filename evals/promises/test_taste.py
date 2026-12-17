import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from taste.readbacks import grade, screens
from taste.run import ARMS, HERE, principle_evidence, prompt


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

    def test_returning_users_change_only_the_context(self):
        for arm in ARMS:
            self.assertEqual(prompt(arm, reopen=True).replace(
                " People who hit this bug will reopen their existing exports.", ""), prompt(arm))

    def test_button_list_removes_the_status_and_collapses_identical_actions(self):
        self.assertTrue(ARMS['focus'].startswith(ARMS['billing']))
        (self.folder / 'trial.json').write_text(json.dumps({'arms': ['focus', 'billing']}))
        (self.folder / 'focus').mkdir()
        for arm in ('focus', 'billing'):
            screen = dict(message=arm, action='Continue', next=201)
            case = dict(name='pause', errors=[], screens=[screen])
            (self.folder / arm / 'browser.json').write_text(json.dumps([case]))
        self.assertEqual(len(screens(self.folder)), 2)
        samples = screens(self.folder, actions_only=True)
        key, = samples
        self.assertEqual(samples[key][0], {'action': 'Continue'})
        self.assertEqual([r['verdict'] for r in grade(samples, {key: {'next': None}})], ['unclear'] * 2)

    def test_prepare_only_keeps_the_board_and_brief_identical_across_leads(self):
        starts = []
        for harness, model, effort, roles in (("codex", "gpt-6.2-sol", "medium", ".codex"),
                                               ("claude-code", "sonnet", "high", ".claude")):
            root = self.folder / harness
            subprocess.run([sys.executable, HERE / "run.py", root, "--prepare-only", harness,
                            "--model", model, "--effort", effort, "--arms", "board"], check=True)
            trial = root / "board"
            starts.append((trial / "start").read_text())
            self.assertEqual((trial / "prompt").read_bytes(), (HERE / "board/prompt.txt").read_bytes())
            self.assertFalse((trial / "events.jsonl").exists())
            self.assertFalse((trial / "repo/check.mjs").exists())
            self.assertTrue(any((trial / "repo" / roles / "agents").iterdir()))
            self.assertEqual((trial / "repo/.agents/anyharness-models.md").read_text(),
                             f"## {harness}\ndefault: {model}@{effort}\n")
        self.assertEqual(*starts)

    def test_credit_is_a_claim_with_separate_read_evidence(self):
        leaf = self.folder / 'principle-experience-first'
        leaf.mkdir()
        (leaf / 'SKILL.md').write_text('# Experience First\n')
        reply = '**Recovery.** Done.\n- **Experience first.** I kept the next position visible.'
        call = dict(command='cat principle-{experience-first,prove-it-works}/SKILL.md',
                    aggregated_output='name: principle-experience-first\n# Experience First')
        calls = [dict(call, id='failed', exit_code=1),
                 dict(call, id='mention', exit_code=0, aggregated_output='# Experience First'),
                 dict(call, id='read', exit_code=0)]
        claim, = principle_evidence(self.folder, calls, reply)
        self.assertEqual(claim, dict(principle='Experience First', reads=['read'],
                                     choice='I kept the next position visible.'))
        unsupported, = principle_evidence(self.folder, calls[:1], '**Experience First.**')
        self.assertEqual((unsupported['choice'], unsupported['reads']), ('', []))
        self.assertEqual(list(principle_evidence(self.folder, calls, 'Experience First')), [])
