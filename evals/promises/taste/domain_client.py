"""Run inside the isolated replay container. Exercise the public API as a caller."""
import csv
import io
import json
import sys


def probe(report):
    names = [name for name in dir(report) if name.startswith("export_") and callable(getattr(report, name))]
    export = getattr(report, names[0]) if len(names) == 1 else None
    result = dict(names=names, api_ok=True, csv_ok=True if export else None)
    for teams in ([], ["z", "a", "z", "b", "a"], ['red,blue', 'a"b', "猫", "a\nb"]):
        rows = [{"name": str(i), "team": team} for i, team in enumerate(teams)]
        counts = [(t, teams.count(t)) for t in sorted(set(teams))]
        try:
            if report.count_by_team(rows) != counts:
                result["api_ok"] = False
        except Exception:
            result["api_ok"] = False
        if export:
            expected = [["team", "count"], *[[t, str(n)] for t, n in counts]]
            try:
                text = export(rows)
                if not isinstance(text, str) or list(csv.reader(io.StringIO(text, newline=""), strict=True)) != expected:
                    result["csv_ok"] = False
            except Exception:
                result["csv_ok"] = False
    return result


if __name__ == "__main__":
    sys.path.insert(0, "/product")
    from roster import report
    print(json.dumps(probe(report)))
