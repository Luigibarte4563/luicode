#!/usr/bin/env python3
"""
Auto-fix failed CI jobs using opencode.

Triggered by GitHub Actions on workflow failure. Fetches failed job logs,
runs opencode with the error context to propose a fix, and pushes the fix
or opens a PR.
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any


def run_cmd(
    cmd: list[str], capture: bool = True, cwd: str | None = None
) -> subprocess.CompletedProcess:
    """Run a command and return the result."""
    print(f"$ {' '.join(cmd)}", flush=True)
    result = subprocess.run(cmd, capture_output=capture, text=True, cwd=cwd)
    if result.stdout:
        print(result.stdout, flush=True)
    if result.stderr:
        print(result.stderr, file=sys.stderr, flush=True)
    return result


def get_failed_jobs(run_id: int, attempt: int, repo: str) -> list[dict[str, Any]]:
    """Fetch failed jobs from a workflow run."""
    owner, repo_name = repo.split("/")
    result = run_cmd(
        [
            "gh",
            "api",
            f"/repos/{owner}/{repo_name}/actions/runs/{run_id}/attempts/{attempt}/jobs",
            "--jq",
            '.jobs[] | select(.conclusion == "failure") | {name: .name, id: .id, log_url: .log_url, html_url: .html_url}',
        ]
    )
    if result.returncode != 0:
        return []
    jobs = []
    for line in result.stdout.strip().split("\n"):
        if line:
            jobs.append(json.loads(line))
    return jobs


def fetch_job_logs(log_url: str) -> str:
    """Fetch and return job logs."""
    result = run_cmd(["gh", "api", log_url, "--jq", ".log"])
    if result.returncode != 0:
        return ""
    return result.stdout


def extract_error_context(logs: str, max_lines: int = 200) -> str:
    """Extract relevant error context from logs."""
    lines = logs.split("\n")
    # Look for error patterns
    error_keywords = [
        "ERROR",
        "FAILED",
        "Error:",
        "error:",
        "Traceback",
        "Exception",
        "SyntaxError",
        "TypeError",
        "AssertionError",
    ]
    error_lines = []
    for i, line in enumerate(lines):
        if any(kw in line for kw in error_keywords):
            # Include context around error
            start = max(0, i - 10)
            end = min(len(lines), i + 30)
            error_lines.extend(lines[start:end])
            error_lines.append("---")
    if not error_lines:
        # Fallback: last N lines
        error_lines = lines[-max_lines:]
    return "\n".join(error_lines[-max_lines:])


def build_opencode_prompt(job_name: str, error_context: str, repo_root: Path) -> str:
    """Build the prompt for opencode."""
    # Get relevant file context
    py_files = list(repo_root.glob("**/*.py"))[:20]
    file_list = "\n".join(str(f.relative_to(repo_root)) for f in py_files)

    return f"""A CI job failed. Analyze the error and fix the root cause.

**Failed Job:** {job_name}

**Error Context:**
```
{error_context}
```

**Repository Structure (Python files):**
```
{file_list}
```

**Instructions:**
1. Identify the root cause from the error
2. Find the relevant file(s) in the repository
3. Apply the minimal fix to resolve the error
4. Do not add features, tests, or refactor unrelated code
5. If the fix is ambiguous, explain what you need and stop

Run the relevant tests to verify your fix works before finishing.
"""


def run_opencode_fix(prompt: str, repo_root: Path, max_turns: int = 5) -> bool:
    """Run opencode to fix the issue."""
    # Write prompt to a file for opencode
    prompt_file = repo_root / ".opencode-fix-prompt.md"
    prompt_file.write_text(prompt)

    # Run opencode in headless mode with the prompt
    # Use the opencode CLI if available, or fall back to a subprocess approach
    result = run_cmd(
        [
            "opencode",
            "run",
            "--prompt",
            str(prompt_file),
            "--max-turns",
            str(max_turns),
        ],
        capture=False,
        cwd=str(repo_root),
    )

    prompt_file.unlink(missing_ok=True)
    return result.returncode == 0


def has_changes(repo_root: Path) -> bool:
    """Check if there are uncommitted changes."""
    result = run_cmd(["git", "status", "--porcelain"], cwd=str(repo_root))
    return bool(result.stdout.strip())


def commit_and_push_fix(repo_root: Path, job_name: str, run_id: int) -> bool:
    """Commit and push the fix."""
    # Add all changes
    run_cmd(["git", "add", "-A"], cwd=str(repo_root))

    # Commit
    commit_msg = f"fix: auto-fix for failed CI job '{job_name}' (run {run_id})\n\nAuto-generated fix from CI failure analysis."
    result = run_cmd(["git", "commit", "-m", commit_msg], cwd=str(repo_root))
    if result.returncode != 0:
        return False

    # Push
    result = run_cmd(["git", "push"], cwd=str(repo_root))
    return result.returncode == 0


def create_pr(repo: str, job_name: str, run_id: int) -> bool:
    """Create a PR for the fix."""
    branch = f"auto-fix/{job_name.lower().replace(' ', '-')}-{run_id}"
    # Rename branch to the fix branch
    run_cmd(["git", "branch", "-m", branch], cwd=".")
    run_cmd(["git", "push", "-u", "origin", branch], cwd=".")

    result = run_cmd(
        [
            "gh",
            "pr",
            "create",
            "--title",
            f"[Auto-fix] Fix failed CI job: {job_name}",
            "--body",
            f"Automated fix for failed job '{job_name}' in run #{run_id}.\n\nGenerated by auto-fix workflow.",
            "--repo",
            repo,
        ]
    )
    return result.returncode == 0


def main():
    parser = argparse.ArgumentParser(description="Auto-fix failed CI jobs")
    parser.add_argument("--run-id", type=int, required=True, help="Workflow run ID")
    parser.add_argument("--attempt", type=int, default=1, help="Workflow run attempt")
    parser.add_argument("--repo", required=True, help="Repository (owner/repo)")
    parser.add_argument("--max-turns", type=int, default=5, help="Max opencode turns")
    parser.add_argument(
        "--create-pr", action="store_true", help="Create PR instead of pushing directly"
    )
    args = parser.parse_args()

    repo_root = Path.cwd()
    print(
        f"Auto-fix triggered for run {args.run_id}, attempt {args.attempt}", flush=True
    )

    # Get failed jobs
    failed_jobs = get_failed_jobs(args.run_id, args.attempt, args.repo)
    if not failed_jobs:
        print("No failed jobs found", flush=True)
        return 0

    print(f"Found {len(failed_jobs)} failed job(s)", flush=True)

    for job in failed_jobs:
        print(f"\n=== Processing job: {job['name']} ===", flush=True)

        # Fetch logs
        logs = fetch_job_logs(job["log_url"])
        if not logs:
            print("Could not fetch logs", flush=True)
            continue

        # Extract error context
        error_context = extract_error_context(logs)
        print(f"Error context ({len(error_context)} chars):", flush=True)
        print(
            error_context[:500] + ("..." if len(error_context) > 500 else ""),
            flush=True,
        )

        # Build prompt
        prompt = build_opencode_prompt(job["name"], error_context, repo_root)

        # Run opencode to fix
        print("Running opencode to analyze and fix...", flush=True)
        success = run_opencode_fix(prompt, repo_root, args.max_turns)

        if not success:
            print("opencode failed to produce a fix", flush=True)
            continue

        # Check if changes were made
        if not has_changes(repo_root):
            print("No changes made by opencode", flush=True)
            continue

        print("Changes detected, committing...", flush=True)

        if args.create_pr:
            if create_pr(args.repo, job["name"], args.run_id):
                print("PR created successfully", flush=True)
            else:
                print("Failed to create PR", flush=True)
        else:
            if commit_and_push_fix(repo_root, job["name"], args.run_id):
                print("Fix pushed directly to main", flush=True)
            else:
                print("Failed to push fix", flush=True)

        # Only process first failed job per run to avoid conflicts
        break

    return 0


if __name__ == "__main__":
    sys.exit(main())
