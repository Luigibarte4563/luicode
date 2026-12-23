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
        "verify-providers",
        "verify-core",
        "verify-rest",
        "verify-release",
        "publish",
    }
    cache = config["jobs"]["warm-dependency-cache"]
    determine_tier = config["jobs"]["determine-tier"]
    verify_providers = config["jobs"]["verify-providers"]
    verify_core = config["jobs"]["verify-core"]
    verify_rest = config["jobs"]["verify-rest"]
    verify_release = config["jobs"]["verify-release"]
    assert {e["os"] for e in cache["strategy"]["matrix"]["include"]} == {
        "Linux",
        "Windows",
        "macOS",
    }
    publish = config["jobs"]["publish"]
    # Publication waits for the suite: CI itself runs on pull requests only.
    assert publish["needs"] == [
        "verify-providers",
        "verify-core",
        "verify-rest",
        "verify-release",
    ]
    assert publish["environment"] == "pypi"
    assert publish["permissions"] == {"contents": "write", "id-token": "write"}
    assert cache["permissions"] == {"contents": "read"}
    assert verify_providers["permissions"] == {"contents": "read"}
    assert verify_core["permissions"] == {"contents": "read"}
    assert verify_rest["permissions"] == {"contents": "read"}
    assert verify_release["permissions"] == {"contents": "read"}
    assert determine_tier["permissions"] == {"contents": "read"}
    # determine-tier now outputs tier, is-release, changed-files, and test-groups
    assert determine_tier["outputs"] == {
        "tier": "${{ steps.tier.outputs.tier }}",
        "is-release": "${{ steps.tier.outputs.is-release }}",
        "changed-files": "${{ steps.changes.outputs.files }}",
        "test-groups": "${{ steps.changes.outputs.test-groups }}",
    }
    suite = next(s for s in verify_providers["steps"] if s.get("name") == "Run providers tests")
    assert "pytest" in suite["run"]
    suite = next(s for s in verify_core["steps"] if s.get("name") == "Run core tests")
    assert "pytest" in suite["run"]
    suite = next(s for s in verify_rest["steps"] if s.get("name") == "Run remaining tests")
    assert "pytest" in suite["run"]
    # Verify jobs now have conditional execution based on test-groups
    assert "contains(needs.determine-tier.outputs.test-groups, 'providers')" in verify_providers["if"]
    assert "contains(needs.determine-tier.outputs.test-groups, 'core')" in verify_core["if"]
    assert "contains(needs.determine-tier.outputs.test-groups, 'rest')" in verify_rest["if"]
    for job in (cache, verify_release, determine_tier):
        assert job["if"] == "github.ref == 'refs/heads/main'"
    # Verify jobs have additional conditional based on test-groups
    assert verify_providers["if"] == "github.ref == 'refs/heads/main' && contains(needs.determine-tier.outputs.test-groups, 'providers')"
    assert verify_core["if"] == "github.ref == 'refs/heads/main' && contains(needs.determine-tier.outputs.test-groups, 'core')"
    assert verify_rest["if"] == "github.ref == 'refs/heads/main' && contains(needs.determine-tier.outputs.test-groups, 'rest')"
    # Publication is gated on release intent, not merely on being on main.
    assert publish["if"] == (
        "github.ref == 'refs/heads/main' && needs.verify-release.outputs.publishable == 'true'"
    )
    for job in (cache, verify_providers, verify_core, verify_rest, verify_release, publish):
        checkout = next(
            s for s in job["steps"] if s.get("uses", "").startswith("actions/checkout@")
        )
        assert checkout["with"]["ref"] == "${{ github.sha }}"
        assert checkout["with"]["fetch-depth"] == 0
    # determine-tier only needs the latest commit subject, so fetch-depth: 1 is correct
    determine_tier_checkout = next(
        s for s in determine_tier["steps"] if s.get("uses", "").startswith("actions/checkout@")
    )
    assert determine_tier_checkout["with"]["ref"] == "${{ github.sha }}"
    assert determine_tier_checkout["with"]["fetch-depth"] == 2  # Need HEAD and HEAD~1 for diff
    step = next(s for s in publish["steps"] if s.get("name") == "Publish release")
    assert step["env"]["RELEASE_COMMIT"] == "${{ inputs.release_commit || github.sha }}"
    assert "-m scripts.publish_release" in step["run"]


@pytest.mark.tier1
def test_publish_is_gated_on_the_same_predicate_that_publishes():
    """A non-releasable push must not open a pypi deployment to approve."""
    config = load("post-merge.yml")
    verify_release = config["jobs"]["verify-release"]
    assert verify_release["outputs"] == {"publishable": "${{ steps.release.outputs.publishable }}"}

    step = next(s for s in verify_release["steps"] if s.get("id") == "release")
    # Retries target an older commit, so the gate must read the same input.
    assert step["env"]["RELEASE_COMMIT"] == "${{ inputs.release_commit || github.sha }}"
    assert "from check_version_policy import changed_paths, release_kind" in step["run"]
    # release_kind is publish_release's own predicate; a second copy would drift.
    source = (ROOT / "scripts" / "publish_release.py").read_text(encoding="utf-8")
    assert "release_kind(title, changed_paths(f\"{target}^\", target))" in source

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
    assert determine_tier["timeout-minutes"] == 5  # Increased for changed-files detection
    assert determine_tier["outputs"] == {
        "tier": "${{ steps.tier.outputs.tier }}",
        "is-release": "${{ steps.tier.outputs.is-release }}",
        "changed-files": "${{ steps.changes.outputs.files }}",
        "test-groups": "${{ steps.changes.outputs.test-groups }}",
    }
    # Check the tier detection logic
    tier_step = next(s for s in determine_tier["steps"] if s.get("id") == "tier")
    assert "grep -qE '^(patch|minor|major):'" in tier_step["run"]
    assert "echo \"tier=full\"" in tier_step["run"]
    assert "echo \"tier=fast\"" in tier_step["run"]
    # Check changed-files detection
    changes_step = next(s for s in determine_tier["steps"] if s.get("id") == "changes")
    assert "git diff --name-only HEAD~1 HEAD" in changes_step["run"]
    assert "grep -qE '^tests/providers/'" in changes_step["run"]
    assert "grep -qE '^src/luicode/providers/'" in changes_step["run"]


@pytest.mark.tier1
def test_verify_jobs_use_tier_from_determine_tier():
    """Test that verify jobs consume the tier output from determine-tier."""
    config = load("post-merge.yml")
    for job_name in ("verify-providers", "verify-core", "verify-rest"):
        job = config["jobs"][job_name]
        assert job["needs"] == ["determine-tier", "warm-dependency-cache"]
        assert job["env"]["TEST_TIER"] == "${{ needs.determine-tier.outputs.tier }}"
        assert job["env"]["IS_RELEASE"] == "${{ needs.determine-tier.outputs.is-release }}"
        # Check tier flag logic in run step
        run_step = next(s for s in job["steps"] if s.get("name", "").startswith("Run"))
        assert 'if [ "$TEST_TIER" = "fast" ]' in run_step["run"]
        assert 'TIER_FLAG="-m tier1"' in run_step["run"]


@pytest.mark.tier1
def test_verify_jobs_conditional_on_changed_files():
    """Test that verify jobs only run when their test group has changes."""
    config = load("post-merge.yml")
    verify_providers = config["jobs"]["verify-providers"]
    verify_core = config["jobs"]["verify-core"]
    verify_rest = config["jobs"]["verify-rest"]

    # Each job should only run if its group is in test-groups
    assert "contains(needs.determine-tier.outputs.test-groups, 'providers')" in verify_providers["if"]
    assert "contains(needs.determine-tier.outputs.test-groups, 'core')" in verify_core["if"]
    assert "contains(needs.determine-tier.outputs.test-groups, 'rest')" in verify_rest["if"]


@pytest.mark.tier1
def test_verify_jobs_enforce_duration_budgets():
    """Test that verify jobs include duration budget enforcement."""
    config = load("post-merge.yml")
    for job_name in ("verify-providers", "verify-core", "verify-rest"):
        job = config["jobs"][job_name]
        # Check for duration budget step
        budget_step = next(
            s for s in job["steps"]
            if s.get("name", "").startswith("Enforce duration budget")
        )
        assert "duration_budget.py" in budget_step["run"]
        # Check that --durations=0 is used for budget check (all tests)
        assert "--durations=0" in budget_step["run"]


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
