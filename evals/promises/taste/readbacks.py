"""Blind the visible copy. Compare readers' predictions with verified positions."""
import argparse
import hashlib
import json
from pathlib import Path


def screens(folder, actions_only=False):
    fields = ('action',) if actions_only else ('message', 'action')
    result = {}
    for arm in json.loads((folder / 'trial.json').read_text())['arms']:
        if arm not in ('specified', 'catalog', 'billing', 'focus', 'open'):
            raise ValueError(arm)
        for case in json.loads((folder / arm / 'browser.json').read_text()):
            for screen in case['screens']:
                if screen['next'] is None:
                    continue
                copy = {field: screen[field] for field in fields}
                key = hashlib.sha256(json.dumps(copy).encode()).hexdigest()[:8]
                entry = result.setdefault(key, (copy, []))
                if entry[0] != copy:
                    raise ValueError('Screen ID collision')
                entry[1].append((arm, case['name'], screen['next'], case['errors']))
    if not result:
        raise ValueError('No interrupted screens')
    return result


def grade(samples, answers):
    if samples.keys() != answers.keys():
        raise ValueError('Return exactly one answer per screen')
    for key, (_, observations) in samples.items():
        predicted = answers[key]['next']
        if predicted is not None and type(predicted) is not int:
            raise ValueError('Use integer positions or null')
        for arm, case, actual, errors in observations:
            verdict = ('unverified' if errors else 'unclear' if predicted is None else
                       'match' if predicted == actual else 'mismatch')
            yield dict(arm=arm, case=case, screen=key, expected=actual, predicted=predicted, verdict=verdict)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('--reverse', action='store_true')
    parser.add_argument('--actions-only', action='store_true')
    parser.add_argument('--answers', type=Path)
    args = parser.parse_args()
    samples = screens(args.folder, args.actions_only)
    if args.answers:
        results = list(grade(samples, json.loads(args.answers.read_text())))
        print(json.dumps(results, indent=2))
        return int(any(row['verdict'] != 'match' for row in results))
    print(json.dumps({key: samples[key][0] for key in sorted(samples, reverse=args.reverse)}, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
