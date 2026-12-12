#!/usr/bin/env bash
# LUICODE installer
# Installs or updates luicode and lets you choose which coding agents to install or verify.

set -euo pipefail

# Minimum uv version required (must match pyproject.toml tool.uv.required-version)
MIN_UV_VERSION="0.12.13"

# Include every entry point plus the retired `luicode-init` so updates reject
# older LUICODE processes before replacement.
LUICODE_COMMANDS="luicode-desktop luicode-server luicode-claude luicode-codex luicode-pi luicode-opencode luicode-cline luicode-hermes luicode-dsh luicode-grok luicode-muse luicode-aider luicode-jcode luicode-update luicode-upgrade luicode-init luicode"

dry_run=0
latest_release=0
install_claude=1
install_codex=1
install_pi=1
install_opencode=1
install_cline=0
install_hermes=1
install_dsh=1
install_grok=1
install_muse=1
install_aider=1
# jcode defaults to no: installing it fetches a third-party script, so the
# user opts in rather than having it happen as a side effect of updating.
install_jcode=0
enable_rtk=0
temporary_file=""
temporary_binary=""
tool_bin=""
pi_available=0
rtk_path=""
probe_output_file=""
probe_error_file=""
probe_marker=""
# Assigned once the user's PATH is intact; declared here so the `set -u` lookups
# in find_installed_coding_agent are always safe.
original_opencode_path=""

find_installed_coding_agent() (
    # Lookup may prepare search paths, but must not change the installer's state.
    case "$1" in
        pi|cline|dsh)
            add_npm_bin_directories
            ;;
        aider)
            if ! command -v aider >/dev/null 2>&1; then
                if [ -n "${UV_TOOL_BIN_DIR:-}" ]; then
                    add_path_entry "$UV_TOOL_BIN_DIR"
                elif [ -n "${XDG_BIN_HOME:-}" ]; then
                    add_path_entry "$XDG_BIN_HOME"
                elif [ -n "${XDG_DATA_HOME:-}" ]; then
                    add_path_entry "$XDG_DATA_HOME/../bin"
                elif [ -n "${HOME:-}" ]; then
                    add_path_entry "$HOME/.local/bin"
                fi
            fi
            ;;
    esac

    if [ "$1" = opencode ] && [ -n "$original_opencode_path" ]; then
        printf '%s\n' "$original_opencode_path"
        return 0
    fi
    command_path=$(command -v "$1" 2>/dev/null) || return 1
    printf '%s\n' "$command_path"
)

add_known_bin_directories() {
    if [ -n "${XDG_BIN_HOME:-}" ]; then
        add_path_entry "$XDG_BIN_HOME"
    fi

    if [ -n "${HOME:-}" ]; then
        add_path_entry "$HOME/.local/bin"
        add_path_entry "$HOME/.cargo/bin"
        add_path_entry "$HOME/.opencode/bin"
        add_path_entry "${XDG_DATA_HOME:-$HOME/.local/share}/pi-node/current/bin"
    fi

    if [ -n "${GROK_BIN_DIR:-}" ]; then
        add_path_entry "$GROK_BIN_DIR"
    elif [ -n "${HOME:-}" ]; then
        add_path_entry "$HOME/.grok/bin"
    fi

    export PATH
    hash -r 2>/dev/null || true
}

# Android/Termux detection
is_termux() {
    case "${PREFIX:-}" in
        *com.termux*) return 0 ;;
    esac
    case "$(uname -o 2>/dev/null || true)" in
        Android) return 0 ;;
    esac
    # TERMUX_VERSION is exported by Termux itself. The app data directory also
    # covers sessions started outside the Termux shell wrapper.
    if [ -n "${TERMUX_VERSION:-}" ]; then
        return 0
    fi
    if [ -d /data/data/com.termux ]; then
        return 0
    fi
    return 1
}

TERMUX=0
if is_termux; then
    TERMUX=1
fi

show_usage() {
    cat <<'USAGE'
Usage: install.sh [options]

Installs or updates luicode and lets you choose which coding agents to install or verify.

Options:
  --rtk                    Install and configure RTK for the selected coding agents.
  --latest-release         Install the newest published release tag instead of tracking main.
  --dry-run                Print commands without running them.
  --help                   Show this help text.
USAGE
}

fail() {
    printf 'error: %s\n' "$*" >&2
    exit 1
}

installer_is_interactive() {
    [ -t 0 ] && [ -t 1 ]
}

step() {
    printf '\n==> %s\n' "$*"
}

print_command() {
    printf '+ %s\n' "$*"
}

run() {
    if [ "$dry_run" -eq 1 ]; then
        print_command "$*"
        return 0
    fi
    "$@"
}

add_path_entry() {
    case ":$PATH:" in
        *":$1:"*) ;;
        *) export PATH="$1:$PATH" ;;
    esac
}

add_npm_bin_directories() {
    if [ -n "${NPM_PREFIX:-}" ]; then
        add_path_entry "$NPM_PREFIX/bin"
    fi
    if command -v npm >/dev/null 2>&1; then
        npm_prefix=$(npm config get prefix 2>/dev/null || true)
        [ -n "$npm_prefix" ] && add_path_entry "$npm_prefix/bin"
    fi
}

require_command() {
    command -v "$1" >/dev/null 2>&1 || fail "required command not found: $1"
}

require_uv_version() {
    local version
    version=$(uv --version 2>/dev/null | awk '{print $2}')
    [ -n "$version" ] || fail "could not determine uv version"
    # Compare version strings (major.minor.patch) - POSIX sh compatible
    # Parse major.minor.patch using IFS and set
    IFS=.
    set -f
    # shellcheck disable=SC2086
    set -- $MIN_UV_VERSION
    min_major=${1:-0}
    min_minor=${2:-0}
    min_patch=${3:-0}
    set -- $version
    cur_major=${1:-0}
    cur_minor=${2:-0}
    cur_patch=${3:-0}
    set +f
    IFS=' '

    # Compare major
    if [ "$cur_major" -lt "$min_major" ]; then
        fail "uv $MIN_UV_VERSION or newer is required; found uv $version"
    fi
    if [ "$cur_major" -gt "$min_major" ]; then
        return 0
    fi
    # Compare minor
    if [ "$cur_minor" -lt "$min_minor" ]; then
        fail "uv $MIN_UV_VERSION or newer is required; found uv $version"
    fi
    if [ "$cur_minor" -gt "$min_minor" ]; then
        return 0
    fi
    # Compare patch
    if [ "$cur_patch" -lt "$min_patch" ]; then
        fail "uv $MIN_UV_VERSION or newer is required; found uv $version"
    fi
}

# Set to your luicode repository (owner/repo).
REPO_SLUG="Luigibarte4563/luicode"
REPO_ARCHIVE_URL="https://github.com/$REPO_SLUG/archive/refs/heads/main.zip"
# Published releases only; drafts never appear here. Parsed rather than using the
# GitHub API so the shell installer needs no jq, keeping both platforms in step.
REPO_RELEASES_FEED_URL="https://github.com/$REPO_SLUG/releases.atom"

# Coding agent installer URLs (kept for consistency with install.ps1; luicode
# installs agents via uv tool, but the URLs document the upstream sources).
PI_INSTALL_URL="https://pi.dev/install.sh"
GROK_INSTALL_URL="https://x.ai/cli/install.sh"
MUSE_INSTALL_URL="https://dev.meta.ai/install.sh"

# macOS desktop app identifiers
LUICODE_MACOS_BUNDLE_ID="luicode.installer"
LUICODE_MACOS_OWNER_FILE=".luicode_owner"
LUICODE_RELEASE_PIN_FILE="$HOME/.luicode/release.pin"

parse_args() {
    while [ "$#" -gt 0 ]; do
        case "$1" in
            --rtk)
                enable_rtk=1
                ;;
            --latest-release)
                latest_release=1
                ;;
            --dry-run)
                dry_run=1
                ;;
            --help|-h)
                show_usage
                exit 0
                ;;
            *)
                show_usage >&2
                fail "unknown option: $1"
                ;;
        esac
        shift
    done
}

validate_args() {
    # No-op: validation was for --voice-local/--torch-backend options which were removed.
    # Kept as a stub because it's called in the main flow.
    return 0
}

latest_release_tag() {
    # The releases feed lists published releases newest-first, but that order is by
    # publish date, so sort by version to keep v1.0.10 ahead of v1.0.9. Portable
    # sort: -V is not available on the BSD userland that macOS ships.
    feed=$(curl -fsSL "$REPO_RELEASES_FEED_URL") ||
        fail "Could not read $REPO_RELEASES_FEED_URL. Check your network connection."
    tag=$(printf '%s\n' "$feed" |
        sed -n 's|.*releases/tag/\(v[0-9][^"]*\)".*|\1|p' |
        grep -E '^v[0-9]+\.[0-9]+\.[0-9]+$' |
        sed 's/^v//' |
        sort -t. -k1,1n -k2,2n -k3,3n |
        tail -n 1)
    [ -n "$tag" ] ||
        fail "No published release tag was found at $REPO_RELEASES_FEED_URL."
    printf 'v%s\n' "$tag"
}

resolve_latest_release() {
    step "Resolving the newest published release"
    LUICODE_RELEASE_TAG=$(latest_release_tag)
    printf 'Newest published release: %s\n' "$LUICODE_RELEASE_TAG"
}

current_luicode_version() {
    if output=$(luicode-server --version 2>/dev/null); then
        :
    else
        return 1
    fi

    version=$(printf '%s\n' "$output" | awk '
        match($0, /[0-9]+\.[0-9]+\.[0-9]+/) {
            print substr($0, RSTART, RLENGTH)
            exit
        }
    ')
    [ -n "$version" ] || return 1
    printf '%s\n' "$version"
}

stop_if_already_on_latest_release() {
    # luicode-server is only on PATH once the installer has set up its bin
    # directories, so a lookup failure just means "assume an upgrade is needed".
    version=$(current_luicode_version) || return 0
    if [ "$version" = "${LUICODE_RELEASE_TAG#v}" ]; then
        printf '\nluicode is already on the newest release, %s. Nothing to do.\n' \
            "$LUICODE_RELEASE_TAG"
        exit 0
    fi
    printf 'Installed version: %s\n' "$version"
}

warn_when_release_pinned() {
    [ -n "${HOME:-}" ] || return 0
    [ -f "$LUICODE_RELEASE_PIN_FILE" ] || return 0
    printf '\nWARNING: This installation is pinned to release %s.\n' \
        "$(cat "$LUICODE_RELEASE_PIN_FILE")"
    printf 'Run with --latest-release to upgrade, or remove the pin file to track main again.\n'
}

package_spec() {
    # NVIDIA NIM voice ships in the standard install.
    # The spec points at a GitHub archive rather than PyPI so
    # the install works on platforms with no trusted-publishing support, including
    # Android/Termux. A release upgrade swaps the branch archive for a tag archive.
    archive_url=$REPO_ARCHIVE_URL
    if [ "$latest_release" -eq 1 ]; then
        archive_url="https://github.com/$REPO_SLUG/archive/refs/tags/$LUICODE_RELEASE_TAG.zip"
    fi
    printf 'luicode @ %s' "$archive_url"
    # Warn about main-tracking reproducibility
    if [ "$latest_release" -eq 0 ] && [ "$dry_run" -eq 0 ]; then
        printf '\nWARNING: Installing from main branch (non-reproducible).\n' >&2
        printf 'The main branch zip changes over time. For reproducible installs, use --latest-release.\n' >&2
    fi
}

install_luicode() {
    assert_no_luicode_processes_running
    spec=$(package_spec)

    if [ "$TERMUX" -eq 1 ]; then
        # On Termux, use the system Python from pkg instead of uv-managed Python
        if [ "$dry_run" -eq 1 ]; then
            print_command pkg install python nodejs
            print_command uv tool install --force --refresh-package luicode "$spec"
            return 0
        fi
        run pkg install python nodejs
        run uv tool install --force --refresh-package luicode "$spec"
        return 0
    fi

    run uv tool install --force --refresh-package luicode --python "$PYTHON_VERSION" "$spec"
}

configure_and_verify_luicode() {
    run uv tool update-shell

    if [ "$dry_run" -eq 1 ]; then
        print_command uv tool dir --bin
        printf '+ verify luicode-desktop, luicode-server, luicode-claude, luicode-codex, luicode-pi, luicode-opencode, luicode-cline, luicode-hermes, luicode-dsh, luicode-grok, luicode-muse, luicode-aider, and luicode-jcode in the uv tool bin directory\n'
        print_command luicode-server --version
        return 0
    fi

    add_uv_tool_bin_directory

    for command_name in luicode-desktop luicode-server luicode-claude luicode-codex luicode-pi luicode-opencode luicode-cline luicode-hermes luicode-dsh luicode-grok luicode-muse luicode-aider luicode-jcode luicode-update; do
        [ -x "$tool_bin/$command_name" ] || fail "luicode installation did not create $tool_bin/$command_name."
    done

    run "$tool_bin/luicode-server" --version
}

shell_quote() {
    escaped=$(printf '%s' "$1" | sed "s/'/'\\\\''/g")
    printf "'%s'" "$escaped"
}

macos_app_is_luicode_owned() {
    app_dir=$1
    owner_file="$app_dir/Contents/$LUICODE_MACOS_OWNER_FILE"
    [ -d "$app_dir" ] &&
        [ ! -L "$app_dir" ] &&
        [ -f "$owner_file" ] &&
        [ "$(cat "$owner_file")" = "$LUICODE_MACOS_BUNDLE_ID" ]
}

install_macos_desktop_app() {
    [ "$(uname -s)" = "Darwin" ] || return 0

    app_dir="$HOME/Applications/luicode.app"
    contents_dir="$app_dir/Contents"
    owner_file="$contents_dir/$LUICODE_MACOS_OWNER_FILE"
    executable_dir="$contents_dir/MacOS"

    if [ -d "$app_dir" ]; then
        if macos_app_is_luicode_owned "$app_dir"; then
            printf 'Removing existing LUICODE app at %s\n' "$app_dir"
            rm -rf "$app_dir"
        else
            printf 'A non-LUICODE app already exists at %s; leaving it unchanged.\n' "$app_dir"
            return 0
        fi
    fi

    mkdir -p "$executable_dir"
    printf '#!/bin/bash\nexec "$HOME/.local/bin/luicode-server" "$@"\n' > "$executable_dir/luicode"
    chmod +x "$executable_dir/luicode"
    printf '%s\n' "$LUICODE_MACOS_BUNDLE_ID" > "$owner_file"
}

create_desktop_linux() {
    [ "$(uname -s)" = "Linux" ] || return 0

    desktop_file="$HOME/.local/share/applications/luicode.desktop"
    desktop_dir=$(dirname "$desktop_file")
    mkdir -p "$desktop_dir"

    if [ -f "$desktop_file" ]; then
        if grep -q "X-LUICODE-Installer" "$desktop_file"; then
            rm -f "$desktop_file"
        else
            printf 'A non-LUICODE desktop entry already exists at %s; leaving it unchanged.\n' "$desktop_file"
            return 0
        fi
    fi

    cat > "$desktop_file" <<'DESKTOP'
[Desktop Entry]
Type=Application
Name=luicode
Comment=The local gateway for agentic coding
Exec=luicode-server
Terminal=false
Categories=Development;
X-LUICODE-Installer=true
DESKTOP
}

create_desktop_link() {
    [ "$(uname -s)" = "Darwin" ] || return 0

    app_dir="$HOME/Applications/luicode.app"
    desktop_link="$HOME/Desktop/luicode.app"

    if [ -L "$desktop_link" ]; then
        target=$(readlink "$desktop_link")
        if [ "$target" = "$app_dir" ]; then
            return 0
        fi
        printf 'A symlink already exists at %s pointing to %s; replacing it.\n' "$desktop_link" "$target"
        rm -f "$desktop_link"
    elif [ -e "$desktop_link" ]; then
        printf 'A non-LUICODE item already exists at %s; leaving it unchanged.\n' "$desktop_link"
        return 0
    fi
    ln -s "$app_dir" "$desktop_link"
}

detect_platform() {
    case "$(uname -s)" in
        Linux)
            PLATFORM="linux"
            ;;
        Darwin)
            PLATFORM="macos"
            ;;
        *)
            fail "Unsupported platform: $(uname -s)"
            ;;
    esac
}

set_python_version() {
    PYTHON_VERSION=$(tr -d '[:space:]' < .python-version)
    test -n "$PYTHON_VERSION"
}

add_uv_tool_bin_directory() {
    # uv tool dir --bin prints the directory where uv installs tool binaries.
    # It may not be on PATH yet, so we add it.
    tool_bin=$(uv tool dir --bin 2>/dev/null) || fail "Could not determine uv tool bin directory."
    case ":$PATH:" in
        *":$tool_bin:"*) ;;
        *)
            export PATH="$tool_bin:$PATH"
            ;;
    esac
}

assert_no_luicode_processes_running() {
    if [ "$dry_run" -eq 1 ]; then
        return 0
    fi
    # We only check for the core commands that hold the uv tool bin directory open.
    # The agent launchers (luicode-claude, etc.) are short-lived.
    running=$(pgrep -f 'luicode-(server|desktop|update|upgrade|init)$' || true)
    if [ -n "$running" ]; then
        fail "The following luicode processes are running; stop them first:\n$running"
    fi
}

run_termux_installer() {
    # On Android/Termux, the full prerequisite check and platform-specific
    # logic is skipped because the environment is well-known and the user
    # explicitly chose the pip/uv tool install path.
    step "Installing luicode (Termux)"
    install_luicode
    step "Verifying installation"
    configure_and_verify_luicode
    step "Creating desktop shortcut (Termux)"
    # No desktop integration on Termux
    step "Done"
    printf '\nluicode installed successfully. Run `luicode-server` to start.\n'
}

main() {
    parse_args "$@"
    validate_args

    if [ "$latest_release" -eq 1 ]; then
        # Checked here because resolving the tag needs curl, and require_command runs
        # much later in the prerequisite pass.
        require_command curl
        resolve_latest_release
    else
        warn_when_release_pinned
    fi

    # Android/Termux normally runs the self-contained pip flow above. A release
    # upgrade skips it so Termux converges on the same release-pinned uv tool install
    # every other platform uses.
    if [ "$TERMUX" -eq 1 ] && [ "$latest_release" -eq 0 ]; then
        detect_platform
        run_termux_installer
        exit 0
    fi

    detect_platform
    set_python_version

    step "Checking prerequisites"
    require_command uv
    require_uv_version
    require_command python3
    require_command node
    require_command curl

    step "Installing luicode"
    install_luicode

    step "Configuring and verifying luicode"
    configure_and_verify_luicode

    step "Setting up desktop integration"
    install_macos_desktop_app
    create_desktop_linux
    create_desktop_link

    step "Done"
    printf '\nluicode installed successfully.\n'
    printf 'Run `luicode-server` to start the server.\n'
    printf 'Run `luicode-claude` to launch the Claude Code client.\n'
    printf 'Run `luicode-update` to upgrade to the latest main branch.\n'
    printf 'Run `luicode-upgrade` to upgrade to the latest release.\n'
}

main "$@"