"""Score an exported review against an engineer's independently labelled issues."""
import argparse
import json
import math
from pathlib import Path


def score(review, labels):
    if labels["project_id"] != review["id"]:
        raise ValueError("Review and labels must refer to the same project.")
    actual = {item["key"]: item for item in review["findings"]}
    expected = labels["issues"]
    keys = [item["key"] for item in expected]
    if len(set(keys)) != len(keys):
        raise ValueError("Each ground-truth issue needs a unique key.")
    for item in expected:
        if type(item["important"]) is not bool or item["expected_status"] not in ("open", "resolved"):
            raise ValueError("Each issue needs an importance flag and expected status.")
    minutes = float(labels["minutes"])
    if not math.isfinite(minutes) or minutes < 0:
        raise ValueError("Review minutes must be finite and nonnegative.")
    missed = [i["key"] for i in expected if i["important"] and i["key"] not in actual]
    incorrect = [i["key"] for i in expected if i["expected_status"] == "open"
                 and actual.get(i["key"], {}).get("status") == "resolved"]
    return {"important_issues_missed": missed, "issues_incorrectly_cleared": incorrect,
            "review_minutes": minutes, "unlabelled_findings": sorted(set(actual) - set(keys))}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("review", type=Path)
    parser.add_argument("labels", type=Path)
    args = parser.parse_args()
    print(json.dumps(score(json.loads(args.review.read_text(encoding="utf8")),
                           json.loads(args.labels.read_text(encoding="utf8"))), indent=2))
