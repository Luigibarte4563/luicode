#!/usr/bin/env python3
"""
Test Duration Budget Enforcer

Parses pytest --durations output and fails if any test exceeds its budget.
Budgets are defined per-test-group in a configuration file.
"""

import sys
import re
import json
from pathlib import Path
from typing import Dict, List, Tuple


# Default budgets in seconds per test group
# Adjust based on your performance targets
DEFAULT_BUDGETS = {
    "providers": {
        "per_test_max": 30.0,  # No single test > 30s
        "group_total_max": 120.0,  # Total providers tests < 120s (2 min)
    },
    "core": {
        "per_test_max": 15.0,
        "group_total_max": 60.0,
    },
    "rest": {
        "per_test_max": 10.0,
        "group_total_max": 60.0,
    },
}


def parse_durations(output: str) -> List[Tuple[str, float, str]]:
    """
    Parse pytest --durations output.
    Returns list of (test_name, duration_seconds, group)
    """
    results = []
    current_group = "unknown"

    # Pattern: "0.12s call     tests/providers/test_foo.py::test_bar"
    pattern = re.compile(r"^\s*([\d.]+)s\s+(setup|call|teardown)\s+(.+)$")

    for line in output.splitlines():
        match = pattern.match(line)
        if match:
            duration = float(match.group(1))
            phase = match.group(2)
            test_path = match.group(3)

            # Only care about 'call' phase (actual test execution)
            if phase == "call":
                # Determine group from test path
                if test_path.startswith("tests/providers"):
                    group = "providers"
                elif test_path.startswith("tests/api") or test_path.startswith(
                    "tests/core"
                ):
                    group = "core"
                else:
                    group = "rest"

                results.append((test_path, duration, group))

    return results


def check_budgets(results: List[Tuple[str, float, str]], budgets: Dict) -> List[str]:
    """
    Check results against budgets.
    Returns list of violation messages.
    """
    violations = []
    group_totals: Dict[str, float] = {}

    for test_name, duration, group in results:
        budget = budgets.get(group, {})
        per_test_max = budget.get("per_test_max", 60.0)
        group_total_max = budget.get("group_total_max", 300.0)

        # Check per-test budget
        if duration > per_test_max:
            violations.append(
                f"TEST BUDGET EXCEEDED: {test_name} took {duration:.2f}s "
                f"(max {per_test_max}s for group '{group}')"
            )

        # Track group totals
        group_totals[group] = group_totals.get(group, 0) + duration

    # Check group totals
    for group, total in group_totals.items():
        budget = budgets.get(group, {})
        group_total_max = budget.get("group_total_max", 300.0)
        if total > group_total_max:
            violations.append(
                f"GROUP BUDGET EXCEEDED: {group} total {total:.2f}s "
                f"(max {group_total_max}s)"
            )

    return violations


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Enforce test duration budgets")
    parser.add_argument("--budgets", type=Path, help="JSON file with budget config")
    parser.add_argument(
        "--group", choices=["providers", "core", "rest", "all"], default="all"
    )
    parser.add_argument("--output-json", type=Path, help="Write results to JSON file")
    args = parser.parse_args()

    # Load budgets
    budgets = DEFAULT_BUDGETS.copy()
    if args.budgets and args.budgets.exists():
        with open(args.budgets) as f:
            custom = json.load(f)
            budgets.update(custom)

    # Read pytest output from stdin
    pytest_output = sys.stdin.read()

    # Parse durations
    results = parse_durations(pytest_output)

    # Filter by group if specified
    if args.group != "all":
        results = [r for r in results if r[2] == args.group]

    # Check budgets
    violations = check_budgets(results, budgets)

    # Output results
    if args.output_json:
        with open(args.output_json, "w") as f:
            json.dump(
                {
                    "results": [
                        {"test": t, "duration": d, "group": g} for t, d, g in results
                    ],
                    "violations": violations,
                    "passed": len(violations) == 0,
                },
                f,
                indent=2,
            )

    # Print summary
    if results:
        max_duration = max(r[1] for r in results)
        total = sum(r[1] for r in results)
        print(
            f"Analyzed {len(results)} tests, max duration: {max_duration:.2f}s, total: {total:.2f}s"
        )

    if violations:
        print("\nERROR: BUDGET VIOLATIONS:")
        for v in violations:
            print(f"  - {v}")
        sys.exit(1)
    else:
        print("\nOK: All tests within budget")
        sys.exit(0)


if __name__ == "__main__":
    main()
