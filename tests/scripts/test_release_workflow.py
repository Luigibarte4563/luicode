"""Workflow events, checkout identity and publishing privileges are contracts."""

import shlex
from pathlib import Path

import pytest
import yaml

from tests.scripts.test_version_policy import commit, git, write

ROOT = Path(__file__).resolve().parents[2]


def load(name):
    return yaml.safe_load(
        (ROOT / ".github/workflows" / name).read_text(encoding="utf-8")
    )


@pytest.mark.tier1
def test_post_merge_serializes_and_limits_publish_permissions():
    config = load("post-merge.yml")
    assert config["concurrency"] == {
        "group": "post-merge-main",
        "cancel-in-progress": False,
        "queue": "max",
    }
    assert set(config["jobs"]) == {
        "warm-dependency-cache",
        "determine-tier",
        "verify",
        "verify-release",
        "publish",
    }
    cache = config["jobs"]["warm-dependency-cache"]
    determine_tier = config["jobs"]["determine-tier"]
    verify = config["jobs"]["verify"]
    verify_release = config["jobs"]["verify-release"]
    # warm-dependency-cache no longer uses matrix (runs on ubuntu-latest only)
    assert "strategy" not in cache or "matrix" not in cache.get("strategy", {})
    assert cache["runs-on"] == "ubuntu-latest"
    publish = config["jobs"]["publish"]
    # Publication waits for the suite: CI itself runs on pull_request only.
    assert publish["needs"] == ["verify", "verify-release"]
    assert publish["environment"] == "pypi"
    assert publish["permissions"] == {"contents": "write", "id-token": "write"}
    assert cache["permissions"] == {"contents": "read"}
    assert verify["permissions"] == {"contents": "read"}
    assert verify_release["permissions"] == {"contents": "read"}
    assert determine_tier["permissions"] == {"contents": "read"}
    # determine-tier now outputs tier, is-release, changed-files, and test-groups
    assert determine_tier["outputs"] == {
        "tier": "${{ steps.tier.outputs.tier }}",
        "is-release": "${{ steps.tier.outputs.is-release }}",
        "changed-files": "${{ steps.changes.outputs.files }}",
        "test-groups": "${{ steps.changes.outputs.test-groups }}",
    }
    # verify is a matrix job with 3 groups
    assert verify["strategy"]["fail-fast"] is False
    matrix_groups = [
        entry["group"] for entry in verify["strategy"]["matrix"]["include"]
    ]
    assert set(matrix_groups) == {"providers", "core", "rest"}
    assert verify["runs-on"] == "ubuntu-latest"
    verify_env = next(
        s for s in verify["steps"] if s.get("name") == "Set up CI environment"
    )
    assert verify_env["with"]["runner-label"] == "ubuntu-latest"
    # Publication is gated on release intent, not merely on being on main.
    assert publish["if"] == (
        "github.ref == 'refs/heads/main' && needs.verify-release.outputs.publishable == 'true'"
    )
    # publish needs the combined verify job and verify-release
    assert publish["needs"] == ["verify", "verify-release"]
    for job in (cache, verify, verify_release, determine_tier, publish):
        checkout = next(
            s for s in job["steps"] if s.get("uses", "").startswith("actions/checkout@")
        )
        assert checkout["with"]["ref"] == "${{ github.sha }}"
        # determine-tier uses fetch-depth: 2, others use 0
        expected_depth = 2 if job is determine_tier else 0
        assert checkout["with"]["fetch-depth"] == expected_depth
    step = next(s for s in publish["steps"] if s.get("name") == "Publish release")
    assert step["env"]["RELEASE_COMMIT"] == "${{ inputs.release_commit || github.sha }}"
    assert "-m scripts.publish_release" in step["run"]


@pytest.mark.tier1
def test_publish_is_gated_on_the_same_predicate_that_publishes():
    """A non-releasable push must not open a pypi deployment to approve."""
    config = load("post-merge.yml")
    verify_release = config["jobs"]["verify-release"]
    assert verify_release["outputs"] == {
        "publishable": "${{ steps.release.outputs.publishable }}"
    }

    step = next(s for s in verify_release["steps"] if s.get("id") == "release")
    # Retries target an older commit, so the gate must read the same input.
    assert step["env"]["RELEASE_COMMIT"] == "${{ inputs.release_commit || github.sha }}"
    assert "from check_version_policy import changed_paths, release_kind" in step["run"]
    # release_kind is publish_release's own predicate; a second copy would drift.
    source = (ROOT / "scripts" / "publish_release.py").read_text(encoding="utf-8")
    assert 'release_kind(title, changed_paths(f"{target}^", target))' in source

    # No duplicate of the prefix or release-path rules in the workflow.
    body = step["run"]
    for rule in ("patch|minor|major", "RELEASE_DIRS", "RELEASE_FILES"):
        assert rule not in body


@pytest.mark.tier1
def test_title_edits_only_trigger_the_separate_required_check():
    policy = load("version-policy.yml")
    tests = load("tests.yml")
    assert set(policy[True]) == {"pull_request"}
    assert set(policy[True]["pull_request"]["types"]) == {
        "opened",
        "synchronize",
        "reopened",
        "edited",
        "ready_for_review",
    }
    assert tests[True]["pull_request"] is None
    assert policy["concurrency"]["group"] != tests["concurrency"]["group"]
    assert "version-policy" not in tests["jobs"]
    job = policy["jobs"]["version-policy"]
    assert job["name"] == "Version policy"
    assert job["permissions"] == {"contents": "read", "pull-requests": "read"}
    checkout = next(
        s for s in job["steps"] if s.get("uses", "").startswith("actions/checkout@")
    )
    assert checkout["with"]["ref"] == "${{ github.event.pull_request.head.sha }}"
    assert checkout["with"]["fetch-depth"] == 0
    current = next(
        s for s in job["steps"] if s.get("name") == "Read current pull request"
    )
    assert 'gh api "repos/$PR_REPOSITORY/pulls/$PR_NUMBER"' in current["run"]
    check = next(s for s in job["steps"] if s.get("name") == "Check version policy")
    assert "--pr-json" in check["run"]
    assert "title" not in check["env"]


@pytest.mark.tier1
def test_determine_tier_job_outputs_correct_tier():
    """Test that determine-tier job correctly identifies release vs non-release commits."""
    config = load("post-merge.yml")
    determine_tier = config["jobs"]["determine-tier"]
    assert determine_tier["runs-on"] == "ubuntu-latest"
    assert determine_tier["timeout-minutes"] == 5
    assert determine_tier["outputs"] == {
        "tier": "${{ steps.tier.outputs.tier }}",
        "is-release": "${{ steps.tier.outputs.is-release }}",
        "changed-files": "${{ steps.changes.outputs.files }}",
        "test-groups": "${{ steps.changes.outputs.test-groups }}",
    }
    # Check the tier detection logic
    tier_step = next(s for s in determine_tier["steps"] if s.get("id") == "tier")
    assert "grep -qE '^(patch|minor|major):'" in tier_step["run"]
    assert 'echo "tier=full"' in tier_step["run"]
    assert 'echo "tier=fast"' in tier_step["run"]
    # Check changed-files detection
    changes_step = next(s for s in determine_tier["steps"] if s.get("id") == "changes")
    assert "git diff --name-only HEAD~1 HEAD" in changes_step["run"]
    assert "grep -qE '^tests/providers/'" in changes_step["run"]
    assert "grep -qE '^src/luicode/providers/'" in changes_step["run"]


@pytest.mark.tier1
def test_verify_job_uses_tier_from_determine_tier():
    """Test that verify matrix job consumes the tier output from determine-tier."""
    config = load("post-merge.yml")
    verify = config["jobs"]["verify"]
    assert verify["needs"] == ["determine-tier", "warm-dependency-cache"]
    assert verify["env"]["TEST_TIER"] == "${{ needs.determine-tier.outputs.tier }}"
    assert (
        verify["env"]["IS_RELEASE"] == "${{ needs.determine-tier.outputs.is-release }}"
    )
    # Check tier flag logic in run step
    run_step = next(s for s in verify["steps"] if s.get("name", "").startswith("Run"))
    assert 'if [ "$TEST_TIER" = "fast" ]' in run_step["run"]
    assert 'TIER_FLAG="-m tier1"' in run_step["run"]


@pytest.mark.tier1
def test_verify_job_conditional_on_changed_files():
    """Test that verify matrix job only runs when its test group has changes."""
    config = load("post-merge.yml")
    verify = config["jobs"]["verify"]
    # Matrix job skips groups without changed files at the step level (job-level
    # `if` cannot reference matrix values).
    skip_step = next(
        s
        for s in verify["steps"]
        if s.get("name") == "Skip if group not in test-groups"
    )
    assert (
        "!contains(needs.determine-tier.outputs.test-groups, matrix.group)"
        in skip_step["if"]
    )


@pytest.mark.tier1
def test_verify_job_enforces_duration_budgets():
    """Test that verify matrix job includes duration budget enforcement."""
    config = load("post-merge.yml")
    verify = config["jobs"]["verify"]
    # Check for duration budget step (only runs on full tier)
    budget_step = next(
        s
        for s in verify["steps"]
        if s.get("name", "").startswith("Enforce duration budget")
    )
    assert "duration_budget.py" in budget_step["run"]
    # Budget check only runs on full tier
    assert budget_step.get("if") == "env.TEST_TIER == 'full'"


@pytest.mark.tier1
def test_all_project_setup_jobs_have_history_and_fetch_canonical_tags():
    for filename in ("tests.yml", "version-policy.yml", "post-merge.yml"):
        for job in load(filename)["jobs"].values():
            if any(
                s.get("uses") == "./.github/actions/ci-environment"
                for s in job["steps"]
            ):
                checkout = next(
                    s
                    for s in job["steps"]
                    if s.get("uses", "").startswith("actions/checkout@")
                )
                assert checkout["with"]["fetch-depth"] == 0
    setup = yaml.safe_load(
        (ROOT / ".github/actions/ci-environment/action.yml").read_text()
    )
    fetch = setup["runs"]["steps"][0]
    assert fetch["env"]["CI_REPOSITORY"] == "${{ github.repository }}"


@pytest.mark.parametrize("conflicting_tag", [False, True])
@pytest.mark.tier1
def test_ci_tag_fetch_uses_only_canonical_tags(tmp_path, conflicting_tag):
    upstream = tmp_path / "upstream.git"
    upstream.mkdir()
    git(upstream, "init", "-b", "main")
    write(upstream, "file", "release")
    released = commit(upstream)
    git(upstream, "tag", "-a", "v1.2.3", "-m", "release")
    checkout = tmp_path / "fork"
    git(tmp_path, "clone", str(upstream), str(checkout))
    write(checkout, "file", "pull request")
    head = commit(checkout)
    git(checkout, "tag", "v99.0.0")
    if conflicting_tag:
        git(checkout, "tag", "-f", "v1.2.3")
    write(upstream, "file", "new release")
    latest = commit(upstream)
    git(upstream, "tag", "v1.2.4")

    setup = yaml.safe_load(
        (ROOT / ".github/actions/ci-environment/action.yml").read_text()
    )
    command = shlex.split(setup["runs"]["steps"][0]["run"])
    command = [
        arg.replace("$CI_SERVER/$CI_REPOSITORY.git", upstream.as_posix())
        for arg in command
    ]
    assert command[0] == "git"
    for _ in range(2):
        git(checkout, *command[1:])
        assert git(checkout, "tag", "--list").splitlines() == ["v1.2.3", "v1.2.4"]
        assert git(checkout, "rev-parse", "v1.2.3^{}") == released
        assert git(checkout, "rev-parse", "v1.2.4") == latest
        assert git(checkout, "rev-parse", "HEAD") == head
        assert git(checkout, "status", "--porcelain") == ""
