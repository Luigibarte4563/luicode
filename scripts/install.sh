#!/bin/sh
set -eu

# Set to your luicode repository (owner/repo).
REPO_SLUG="Luigibarte4563/luicode"
REPO_ARCHIVE_URL="https://github.com/$REPO_SLUG/archive/refs/heads/main.zip"
# Published releases only; drafts never appear here. Parsed instead of the GitHub
# API because the shell flow has no jq and git is not a dependency off Termux.
REPO_RELEASES_FEED_URL="https://github.com/$REPO_SLUG/releases.atom"
PYTHON_VERSION="3.14.0"
MIN_UV_VERSION="0.12.13"
# A stale launcher on PATH must never stall the whole installation, so every
# agent validation runs under a hard timeout instead of an open-ended call.
AGENT_PROBE_TIMEOUT_SECONDS=15
case "${LUICODE_AGENT_PROBE_TIMEOUT_SECONDS:-}" in
    ''|*[!0-9]*) ;;
    *) [ "$LUICODE_AGENT_PROBE_TIMEOUT_SECONDS" -ge 1 ] &&
        AGENT_PROBE_TIMEOUT_SECONDS=$LUICODE_AGENT_PROBE_TIMEOUT_SECONDS ;;
esac
CLAUDE_INSTALL_URL="https://claude.ai/install.sh"
CODEX_INSTALL_URL="https://chatgpt.com/codex/install.sh"
PI_INSTALL_URL="https://pi.dev/install.sh"
OPENCODE_INSTALL_URL="https://opencode.ai/v2/install"
HERMES_INSTALL_URL="https://hermes-agent.nousresearch.com/install.sh"
DSH_VERSION="0.1.0-rc.8"
DSH_PACKAGE="@deepseek-ai/dsh@$DSH_VERSION"
GROK_INSTALL_URL="https://x.ai/cli/install.sh"
MUSE_INSTALL_URL="https://dev.meta.ai/install.sh"
JCODE_INSTALL_URL="https://jcode.sh/install"
RTK_VERSION="0.44.2"
RTK_RELEASE_BASE_URL="https://github.com/rtk-ai/rtk/releases/download/v$RTK_VERSION"
UV_INSTALL_URL="https://astral.sh/uv/install.sh"
LUICODE_MACOS_BUNDLE_ID="com.luicode.desktop"
LUICODE_MACOS_OWNER_FILE=".luicode-owner"
# Include every entry point plus the retired `luicode-init` so updates reject
# older LUICODE processes before replacement.
LUICODE_COMMANDS="luicode-desktop luicode-server luicode-claude luicode-codex luicode-pi luicode-opencode luicode-cline luicode-hermes luicode-dsh luicode-grok luicode-muse luicode-aider luicode-jcode luicode-update luicode-init luicode"

dry_run=0
voice_local=0
latest_release=0
update_only=0
step_number=0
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
torch_backend=""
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
  --voice-local            Install local Whisper voice transcription support (not available on Android/Termux).
  --torch-backend VALUE    Use a uv PyTorch backend, such as cu130. Requires local voice.
  --rtk                    Install and configure RTK for the selected coding agents.
  --latest-release         Install the newest published release tag instead of tracking main.
  --update-only            Skip agent installs; only refresh luicode itself.
  --dry-run                Print commands without running them.
  --help                   Show this help text.
USAGE
}

fail() {
    printf 'error: %s\n' "$*" >&2
    exit 1
}

installer_is_interactive() {
    [ -t 1 ] && ( : </dev/tty ) 2>/dev/null
}

prompt_yes_no() {
    question=$1
    default_answer=${2:-yes}
    case "$default_answer" in
        yes) prompt='[Y/n]' ;;
        no) prompt='[y/N]' ;;
        *) fail "Unsupported prompt default: $default_answer" ;;
    esac

    while :; do
        printf '%s %s ' "$question" "$prompt" >&4
        if ! IFS= read -r answer <&3; then
            fail "Could not read the installer selection."
        fi
        case "$answer" in
            '')
                if [ "$default_answer" = "yes" ]; then
                    return 0
                fi
                return 1
                ;;
            [Yy]|[Yy][Ee][Ss]) return 0 ;;
            [Nn]|[Nn][Oo]) return 1 ;;
            *) printf 'Please answer Y or N.\n' >&4 ;;
        esac
    done
}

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

coding_agent_is_usable() {
    case "$1" in
        Working|Unknown) return 0 ;;
        *) return 1 ;;
    esac
}

coding_agent_is_broken() {
    # Unrecognized is deliberately excluded: a foreign program owning the
    # command name is simply not the agent, so the install prompt already covers
    # it and a repair offer would be misleading.
    case "$1" in
        Broken|VersionCheckFailed) return 0 ;;
        *) return 1 ;;
    esac
}

# A watchdog subshell enforces the deadline while `wait` supplies the real exit
# status. Deliberately not built on `timeout(1)`: macOS has no such command, so
# relying on it gave two code paths and only the unexercised one shipped bugs.
# Polling `kill -0` is not a valid alternative either, because it succeeds for a
# child that has exited but not yet been reaped, which would report every
# working agent as hung. Like `timeout`, this signals the probe process itself.
run_with_probe_timeout() {
    probe_path=$1
    shift

    probe_marker="${TMPDIR:-/tmp}/luicode-agent-probe.$$.marker"
    rm -f "$probe_marker"
    "$probe_path" "$@" &
    probe_pid=$!
    # The watchdog must never outlive this function, for two reasons. Its own
    # output is discarded so it cannot hold the caller's stdout pipe open: a
    # command substitution waits for every writer, so a watchdog that leaked
    # would stall until the timeout expired. And it traps TERM to reap its own
    # sleep, because killing the subshell does not reach the sleep it started.
    (
        sleep "$AGENT_PROBE_TIMEOUT_SECONDS" &
        watchdog_sleep=$!
        # Armed only after the pid is known: a trap that fired first would run
        # `kill 0` and signal the installer's whole process group.
        trap 'kill "$watchdog_sleep" 2>/dev/null || true; exit 0' TERM INT
        wait "$watchdog_sleep" 2>/dev/null || true
        : >"$probe_marker"
        kill -TERM "$probe_pid" 2>/dev/null || true
        sleep 1
        kill -KILL "$probe_pid" 2>/dev/null || true
    ) >/dev/null 2>&1 &
    probe_watchdog=$!

    probe_status=0
    wait "$probe_pid" || probe_status=$?
    kill -TERM "$probe_watchdog" 2>/dev/null || true
    wait "$probe_watchdog" 2>/dev/null || true
    if [ -e "$probe_marker" ]; then
        rm -f "$probe_marker"
        return 124
    fi
    return "$probe_status"
}

probe_command_version() {
    # Prints "<exit code>|<stdout first line>|<stderr first line>" and never
    # aborts, so one broken agent cannot stop the whole installation. Named by
    # pid rather than mktemp because detection runs before that prerequisite.
    probe_target=$1
    probe_output_file="${TMPDIR:-/tmp}/luicode-agent-probe.$$.out"
    probe_error_file="${TMPDIR:-/tmp}/luicode-agent-probe.$$.err"
    if [ "$dry_run" -eq 1 ]; then
        printf '0|dry run|'
        return 0
    fi

    set +e
    run_with_probe_timeout "$probe_target" --version >"$probe_output_file" 2>"$probe_error_file"
    probe_status=$?
    set -e
    probe_stdout=$(first_output_line "$probe_output_file")
    probe_stderr=$(first_output_line "$probe_error_file")
    rm -f "$probe_output_file" "$probe_error_file"
    printf '%s|%s|%s\n' "$probe_status" "$probe_stdout" "$probe_stderr"
}

first_output_line() {
    [ -f "$1" ] || return 0
    sed -n '/[^[:space:]]/{s/^[[:space:]]*//;s/[[:space:]]*$//;p;q;}' "$1"
}

coding_agent_is_recognized() {
    # Detects a different program that happens to own the command name.
    [ "$1" = pi ] || return 0
    if [ "$dry_run" -eq 1 ]; then
        return 0
    fi
    pi_help=$(run_with_probe_timeout "$2" --help 2>/dev/null) || return 1
    case "$pi_help" in
        *--extension*) ;;
        *) return 1 ;;
    esac
    case "$pi_help" in
        *--models*) return 0 ;;
        *) return 1 ;;
    esac
}

detect_coding_agent() {
    # Sets agent_state/agent_path/agent_version/agent_reason without leaking
    # PATH changes back into the installer.
    agent_command=$1
    agent_state=NotInstalled
    agent_path=""
    agent_version=""
    agent_reason=""

    agent_path=$(find_installed_coding_agent "$agent_command") || return 0
    if [ "$dry_run" -eq 1 ]; then
        agent_state=Unknown
        agent_reason="the dry run does not execute coding agents"
        return 0
    fi

    probe_result=$(probe_command_version "$agent_path") || {
        agent_state=Unknown
        agent_reason="could not start the command"
        return 0
    }
    probe_status=${probe_result%%|*}
    probe_rest=${probe_result#*|}
    probe_stdout=${probe_rest%%|*}
    probe_stderr=${probe_rest#*|}

    if [ "$probe_status" -eq 124 ]; then
        agent_state=VersionCheckFailed
        agent_reason="the command did not answer '--version' within $AGENT_PROBE_TIMEOUT_SECONDS seconds"
        return 0
    fi
    if [ "$probe_status" -ne 0 ]; then
        agent_state=Broken
        agent_reason="exit code $probe_status"
        if [ -n "$probe_stderr" ]; then
            agent_reason="$agent_reason: $probe_stderr"
        elif [ -n "$probe_stdout" ]; then
            agent_reason="$agent_reason: $probe_stdout"
        fi
        return 0
    fi
    if ! coding_agent_is_recognized "$agent_command" "$agent_path"; then
        agent_state=Unrecognized
        agent_reason="the command at this path is not the expected coding agent"
        return 0
    fi
    if [ -z "$probe_stdout" ]; then
        agent_state=VersionCheckFailed
        agent_reason="the command exited successfully but printed no version"
        return 0
    fi

    # Report exactly what the agent printed, so the value is traceable to the
    # tool rather than to installer-side parsing.
    agent_state=Working
    agent_version=$probe_stdout
}

coding_agent_display_name() {
    case "$1" in
        claude) printf 'Claude Code' ;;
        codex) printf 'Codex' ;;
        pi) printf 'Pi' ;;
        opencode) printf 'OpenCode' ;;
        cline) printf 'Cline CLI' ;;
        hermes) printf 'Hermes Agent' ;;
        dsh) printf 'DeepSeek Harness' ;;
        grok) printf 'Grok Build' ;;
        muse) printf 'Muse Code' ;;
        aider) printf 'Aider' ;;
        rtk) printf 'RTK' ;;
        *) printf '%s' "$1" ;;
    esac
}

coding_agent_catalog() {
    printf 'claude codex pi opencode cline dsh grok aider jcode'
    if [ "$TERMUX" -eq 0 ]; then
        printf ' hermes muse'
    fi
}

# Probes every supported agent once, prints the report, and caches each state
# for the prompts that follow. Positional parameters are read-only here, so the
# per-agent results are stored in dedicated variables instead.
print_coding_agent_report() {
    step "Detecting existing coding agents"

    report_working=0
    report_broken=0
    report_missing=0
    report_unknown=0
    for report_command in $(coding_agent_catalog); do
        detect_coding_agent "$report_command"
        case "$report_command" in
            claude) detected_claude=$agent_state ;;
            codex) detected_codex=$agent_state ;;
            pi) detected_pi=$agent_state ;;
            opencode) detected_opencode=$agent_state ;;
            cline) detected_cline=$agent_state ;;
            hermes) detected_hermes=$agent_state ;;
            dsh) detected_dsh=$agent_state ;;
            grok) detected_grok=$agent_state ;;
            muse) detected_muse=$agent_state ;;
            aider) detected_aider=$agent_state ;;
            jcode) detected_jcode=$agent_state ;;
        esac
        if [ "$agent_state" = NotInstalled ]; then
            report_missing=$((report_missing + 1))
            continue
        fi

        printf '\n%s\n' "$(coding_agent_display_name "$report_command")"
        case "$agent_state" in
            Working)
                report_working=$((report_working + 1))
                printf '  ok found and working\n'
                printf '  Version: %s\n' "$agent_version"
                ;;
            Unknown)
                report_unknown=$((report_unknown + 1))
                printf '  ?  found but could not be validated\n'
                printf '  Path: %s\n' "$agent_path"
                [ -z "$agent_reason" ] || printf '  Reason: %s\n' "$agent_reason"
                ;;
            Unrecognized)
                # A foreign program is treated as absent so it gets the normal
                # install prompt rather than a repair offer.
                report_missing=$((report_missing + 1))
                printf '  !  found but is not the expected application\n'
                printf '  Path: %s\n' "$agent_path"
                [ -z "$agent_reason" ] || printf '  Reason: %s\n' "$agent_reason"
                ;;
            *)
                report_broken=$((report_broken + 1))
                printf '  !  found but appears broken\n'
                printf '  Path: %s\n' "$agent_path"
                [ -z "$agent_reason" ] || printf '  Reason: %s\n' "$agent_reason"
                ;;
        esac
    done

    printf '\n'
    step "Existing agent summary"
    printf 'Working: %s\n' "$report_working"
    printf 'Broken: %s\n' "$report_broken"
    printf 'Not installed: %s\n' "$report_missing"
    if [ "$report_unknown" -gt 0 ]; then
        printf 'Undetermined: %s\n' "$report_unknown"
    fi
    printf '\n'
    printf 'A broken optional coding agent does not prevent luicode from installing.\n'
}

read_coding_agent_selection() {
    # Reuses the cached state so a reselected agent is not probed again.
    selection_state=$1
    selection_display=$2
    selection_luicode_command=$3
    selection_default=${4:-yes}

    if coding_agent_is_usable "$selection_state"; then
        if [ "$selection_state" = Working ]; then
            printf '%s already installed and working.\n' "$selection_display"
        else
            printf '%s found on PATH; it will be verified during installation.\n' "$selection_display"
        fi
        return 0
    fi
    if coding_agent_is_broken "$selection_state"; then
        # Never overwrite a broken installation on the user's behalf. Reporting
        # and continuing keeps a stale launcher from blocking luicode.
        printf '[WARNING] %s was detected but failed validation.\n' "$selection_display"
        printf 'luicode does not depend on %s.\n' "$selection_display"
        if ! prompt_yes_no "Would you like luicode to attempt to repair $selection_display?" no; then
            printf 'Continuing without %s.\n' "$selection_display"
            return 1
        fi
    fi
    prompt_yes_no "Install $selection_display for $selection_luicode_command?" "$selection_default"
}

choose_coding_agents() {
    selection_input=$1
    selection_output=$2
    exec 3<"$selection_input"
    exec 4>"$selection_output"

    if [ "$TERMUX" -eq 1 ]; then
        printf '\nNote: Running on Android/Termux.\n' >&4
        printf 'The following are NOT supported on Android:\n' >&4
        printf '  - Local Whisper voice transcription (use NVIDIA NIM remote instead)\n' >&4
        printf '  - Hermes Agent (no ARM64 Linux release)\n' >&4
        printf '  - Muse Code (no Android/Termux support)\n' >&4
        printf '  - Browser automation (no embeddable Chromium in Termux)\n' >&4
        printf '\n' >&4
        install_hermes=0
        install_muse=0
    fi

    # Probe once up front so the report and the prompts agree on every agent.
    # POSIX sh has no portable string-keyed array, so each result is kept in a
    # dedicated variable and read back through a case lookup.
    cached_state_of() {
        case "$1" in
            claude) printf '%s' "$detected_claude" ;;
            codex) printf '%s' "$detected_codex" ;;
            pi) printf '%s' "$detected_pi" ;;
            opencode) printf '%s' "$detected_opencode" ;;
            cline) printf '%s' "$detected_cline" ;;
            hermes) printf '%s' "$detected_hermes" ;;
            dsh) printf '%s' "$detected_dsh" ;;
            grok) printf '%s' "$detected_grok" ;;
            muse) printf '%s' "$detected_muse" ;;
            aider) printf '%s' "$detected_aider" ;;
            jcode) printf '%s' "$detected_jcode" ;;
            *) printf 'NotInstalled' ;;
        esac
    }
    print_coding_agent_report

    while :; do
        step "Optional luicode coding agents"
        if read_coding_agent_selection "$(cached_state_of claude)" "Claude Code" luicode-claude; then
            install_claude=1
        else
            install_claude=0
        fi
        if read_coding_agent_selection "$(cached_state_of codex)" "Codex" luicode-codex; then
            install_codex=1
        else
            install_codex=0
        fi
        if read_coding_agent_selection "$(cached_state_of pi)" "Pi" luicode-pi; then
            install_pi=1
        else
            install_pi=0
        fi
        if read_coding_agent_selection "$(cached_state_of opencode)" "OpenCode" luicode-opencode; then
            install_opencode=1
        else
            install_opencode=0
        fi

        # Cline keeps its historical npm-aware default for a genuinely absent agent.
        if [ "$install_cline" -eq 1 ]; then
            cline_default=yes
        else
            cline_default=no
        fi
        if read_coding_agent_selection "$(cached_state_of cline)" "Cline CLI" luicode-cline "$cline_default"; then
            install_cline=1
        else
            install_cline=0
        fi

        if [ "$TERMUX" -eq 0 ]; then
            if [ "$install_hermes" -eq 1 ]; then
                hermes_default=yes
            else
                hermes_default=no
            fi
            if read_coding_agent_selection "$(cached_state_of hermes)" "Hermes Agent" luicode-hermes "$hermes_default"; then
                install_hermes=1
            else
                install_hermes=0
            fi
        fi

        if [ "$install_dsh" -eq 1 ]; then
            dsh_default=yes
        else
            dsh_default=no
        fi
        if read_coding_agent_selection "$(cached_state_of dsh)" "DeepSeek Harness" luicode-dsh "$dsh_default"; then
            install_dsh=1
        else
            install_dsh=0
        fi

        if [ "$install_grok" -eq 1 ]; then
            grok_default=yes
        else
            grok_default=no
        fi
        if read_coding_agent_selection "$(cached_state_of grok)" "Grok Build" luicode-grok "$grok_default"; then
            install_grok=1
        else
            install_grok=0
        fi

        if [ "$TERMUX" -eq 0 ]; then
            if [ "$install_muse" -eq 1 ]; then
                muse_default=yes
            else
                muse_default=no
            fi
            if read_coding_agent_selection "$(cached_state_of muse)" "Muse Code" luicode-muse "$muse_default"; then
                install_muse=1
            else
                install_muse=0
            fi
        fi

        if [ "$install_aider" -eq 1 ]; then
            aider_default=yes
        else
            aider_default=no
        fi
        if read_coding_agent_selection "$(cached_state_of aider)" "Aider" luicode-aider "$aider_default"; then
            install_aider=1
        else
            install_aider=0
        fi

        if [ "$install_jcode" -eq 1 ]; then
            jcode_default=yes
        else
            jcode_default=no
        fi
        # Declining still leaves the luicode-jcode wrapper in place, so this
        # prompt only decides whether the jcode binary itself is fetched.
        if read_coding_agent_selection "$(cached_state_of jcode)" "jcode" luicode-jcode "$jcode_default"; then
            install_jcode=1
        else
            install_jcode=0
        fi

        if [ "$install_claude" -eq 1 ] || [ "$install_codex" -eq 1 ] || [ "$install_pi" -eq 1 ] || [ "$install_opencode" -eq 1 ] || [ "$install_cline" -eq 1 ] || [ "$install_hermes" -eq 1 ] || [ "$install_dsh" -eq 1 ] || [ "$install_grok" -eq 1 ] || [ "$install_muse" -eq 1 ] || [ "$install_aider" -eq 1 ] || [ "$install_jcode" -eq 1 ]; then
            break
        fi
        printf 'Select at least one coding agent.\n\n' >&4
    done

    if [ "$enable_rtk" -eq 0 ]; then
        detect_coding_agent rtk
        if coding_agent_is_usable "$agent_state"; then
            printf 'RTK already installed; will verify.\n' >&4
            enable_rtk=1
        elif coding_agent_is_broken "$agent_state"; then
            printf '[WARNING] RTK was detected but failed validation.\n' >&4
            printf '  Path: %s\n' "$agent_path" >&4
            [ -z "$agent_reason" ] || printf '  Reason: %s\n' "$agent_reason" >&4
            printf 'luicode does not depend on RTK.\n' >&4
            if prompt_yes_no "Would you like luicode to attempt to repair RTK?" no; then
                printf 'Replacing RTK was accepted; the pinned release will be installed.\n' >&4
                enable_rtk=1
            fi
        elif prompt_yes_no "Enable RTK token optimization globally for the selected coding agents?" no; then
            enable_rtk=1
        fi
    fi

    exec 3<&-
    exec 4>&-
}

step() {
    step_number=$((step_number + 1))
    printf '\n==> [%d/6] %s\n' "$step_number" "$1"
}

quote_arg() {
    case "$1" in
        *[!A-Za-z0-9_./:@%+=,-]*|"")
            escaped=$(printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g')
            printf '"%s"' "$escaped"
            ;;
        *)
            printf '%s' "$1"
            ;;
    esac
}

print_command() {
    printf '+'
    for arg in "$@"; do
        printf ' '
        quote_arg "$arg"
    done
    printf '\n'
}

run() {
    print_command "$@"
    if [ "$dry_run" -eq 1 ]; then
        return 0
    fi

    if "$@"; then
        return 0
    else
        status=$?
    fi

    fail "Command failed with exit code $status: $1"
}

cleanup() {
    if [ -n "$temporary_file" ] && [ -e "$temporary_file" ]; then
        rm -f "$temporary_file"
    fi
    if [ -n "$temporary_binary" ] && [ -e "$temporary_binary" ]; then
        rm -f "$temporary_binary"
    fi
    for probe_leftover in "$probe_output_file" "$probe_error_file" "$probe_marker"; do
        if [ -n "$probe_leftover" ] && [ -e "$probe_leftover" ]; then
            rm -f "$probe_leftover"
        fi
    done
}

trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' HUP TERM

add_path_entry() {
    [ -n "$1" ] || return 0
    case ":$PATH:" in
        *":$1:"*) ;;
        *) PATH="$1:$PATH" ;;
    esac
}

prioritize_path_entry() {
    [ -n "$1" ] || return 0
    PATH="$1:$PATH"
    export PATH
    hash -r 2>/dev/null || true
}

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

add_uv_tool_bin_directory() {
    print_command uv tool dir --bin
    if tool_bin=$(uv tool dir --bin); then
        :
    else
        status=$?
        fail "Could not determine the uv tool bin directory (exit code $status)."
    fi
    [ -n "$tool_bin" ] || fail "uv returned an empty tool bin directory."

    add_path_entry "$tool_bin"
    export PATH
    hash -r 2>/dev/null || true
}

add_npm_bin_directories() {
    [ "$dry_run" -eq 0 ] || return 0
    add_known_bin_directories
    if command -v npm >/dev/null 2>&1; then
        pi_npm_prefix=$(npm prefix -g 2>/dev/null || npm config get prefix 2>/dev/null || true)
        if [ -n "$pi_npm_prefix" ]; then
            add_path_entry "$pi_npm_prefix/bin"
            export PATH
            hash -r 2>/dev/null || true
        fi
    fi
}

luicode_process_ids() {
    command_name=$1

    if command -v pgrep >/dev/null 2>&1; then
        {
            pgrep -x "$command_name" 2>/dev/null || true
            pgrep -f "(^|/)${command_name}([[:space:]]|$)" 2>/dev/null || true
        } | sort -nu
        return 0
    fi

    ps -A -o pid= -o args= 2>/dev/null |
        awk -v command_name="$command_name" '
            BEGIN {
                pattern = "(^|/)" command_name "([[:space:]]|$)"
            }
            {
                process_id = $1
                sub(/^[[:space:]]*[0-9]+[[:space:]]+/, "")
                if ($0 ~ pattern) {
                    print process_id
                }
            }
        ' || true
}

assert_no_luicode_processes_running() {
    running=""
    for command_name in $LUICODE_COMMANDS; do
        process_ids=$(luicode_process_ids "$command_name")
        [ -n "$process_ids" ] || continue

        for process_id in $process_ids; do
            process="$command_name (PID $process_id)"
            if [ -n "$running" ]; then
                running="$running, $process"
            else
                running=$process
            fi
        done
    done

    if [ -n "$running" ]; then
        fail "luicode is still running ($running). Stop those processes, then rerun the installer."
    fi
}

require_command() {
    if [ "$dry_run" -eq 0 ] && ! command -v "$1" >/dev/null 2>&1; then
        fail "$1 is required. Install it first, then rerun this installer."
    fi
}

download_and_run() {
    url=$1
    interpreter=$2
    label=$3
    shift 3
    non_interactive=0
    if [ "$#" -gt 0 ]; then
        non_interactive=$1
        shift
    fi

    if [ "$dry_run" -eq 1 ]; then
        print_command curl -fsSL "$url" -o "<temporary-script>"
        if [ "$non_interactive" -eq 1 ]; then
            printf '+ CODEX_NON_INTERACTIVE=1 '
            quote_arg "$interpreter"
            printf ' <temporary-script>'
            for arg in "$@"; do
                printf ' '
                quote_arg "$arg"
            done
            printf '\n'
        else
            print_command "$interpreter" "<temporary-script>" "$@"
        fi
        return 0
    fi

    temporary_file=$(mktemp "${TMPDIR:-/tmp}/luicode-install.XXXXXX") || fail "Unable to create a temporary file for $label."
    print_command curl -fsSL "$url" -o "$temporary_file"
    if curl -fsSL "$url" -o "$temporary_file"; then
        :
    else
        status=$?
        fail "Could not download the $label installer (curl exit code $status)."
    fi

    if [ ! -s "$temporary_file" ]; then
        fail "The downloaded $label installer was empty."
    fi

    if [ "$non_interactive" -eq 1 ]; then
        printf '+ CODEX_NON_INTERACTIVE=1 '
        quote_arg "$interpreter"
        printf ' '
        quote_arg "$temporary_file"
        for arg in "$@"; do
            printf ' '
            quote_arg "$arg"
        done
        printf '\n'
        if CODEX_NON_INTERACTIVE=1 "$interpreter" "$temporary_file" "$@"; then
            :
        else
            status=$?
            fail "$label installation failed with exit code $status."
        fi
    else
        print_command "$interpreter" "$temporary_file" "$@"
        if "$interpreter" "$temporary_file" "$@"; then
            :
        else
            status=$?
            fail "$label installation failed with exit code $status."
        fi
    fi

    rm -f "$temporary_file"
    temporary_file=""
}

verify_command() {
    command_name=$1
    display_name=$2

    if [ "$dry_run" -eq 1 ]; then
        print_command "$command_name" --version
        return 0
    fi

    command_path=$(command -v "$command_name" 2>/dev/null) || fail "$display_name was installed, but '$command_name' is not available on PATH."
    run "$command_path" --version
}

pi_command_is_compatible() {
    pi_command_path=$(command -v pi 2>/dev/null) || return 1
    pi_help=$("$pi_command_path" --help 2>/dev/null) || return 1
    case "$pi_help" in
        *--extension*) ;;
        *) return 1 ;;
    esac
    case "$pi_help" in
        *--models*) return 0 ;;
        *) return 1 ;;
    esac
}

verify_pi_command() {
    if [ "$dry_run" -eq 1 ]; then
        printf '+ pi --help (verify --extension and --models support)\n'
        print_command pi --version
        return 0
    fi

    pi_command_path=$(command -v pi 2>/dev/null) || fail "Pi was installed, but 'pi' is not available on PATH."
    pi_command_is_compatible || fail "The 'pi' command at $pi_command_path is not a compatible Pi Coding Agent."
    run "$pi_command_path" --version
}

verify_rtk_command() {
    if [ "$dry_run" -eq 1 ]; then
        print_command env RTK_TELEMETRY_DISABLED=1 rtk --version
        print_command env RTK_TELEMETRY_DISABLED=1 rtk gain
        return 0
    fi

    rtk_path=$(command -v rtk 2>/dev/null) || fail "RTK was installed, but 'rtk' is not available on PATH."
    print_command env RTK_TELEMETRY_DISABLED=1 "$rtk_path" --version
    if ! RTK_TELEMETRY_DISABLED=1 "$rtk_path" --version; then
        fail "The 'rtk' command at $rtk_path is not a compatible Rust Token Killer installation. Remove the conflicting command from PATH, then rerun the installer."
    fi

    print_command env RTK_TELEMETRY_DISABLED=1 "$rtk_path" gain
    if ! RTK_TELEMETRY_DISABLED=1 "$rtk_path" gain; then
        fail "The 'rtk' command at $rtk_path is not a compatible Rust Token Killer installation. Remove the conflicting command from PATH, then rerun the installer."
    fi
}

select_rtk_release() {
    rtk_platform=$(uname -s)
    rtk_architecture=$(uname -m)
    case "$rtk_platform:$rtk_architecture" in
        Linux:x86_64|Linux:amd64)
            rtk_asset_name="rtk-x86_64-unknown-linux-musl.tar.gz"
            rtk_asset_sha256="d94cc2a3e57fa534892b5235a726e7eeb7523f205a5f8f48f853bfcae7be7e33"
            ;;
        Linux:aarch64|Linux:arm64)
            rtk_asset_name="rtk-aarch64-unknown-linux-gnu.tar.gz"
            rtk_asset_sha256="5cd3f7fa2697faf9e5b77a10ce4e699006e02d4752d792f06550697eb4b8e8a9"
            ;;
        Darwin:x86_64|Darwin:amd64)
            rtk_asset_name="rtk-x86_64-apple-darwin.tar.gz"
            rtk_asset_sha256="636f808db86b2cefab7db7dd9393da8b6e4721bb2ffaa0644e3ffa52d3420d81"
            ;;
        Darwin:aarch64|Darwin:arm64)
            rtk_asset_name="rtk-aarch64-apple-darwin.tar.gz"
            rtk_asset_sha256="b7c2218eca538b54e63fa594a8ce58bd3716851b01b3b0dc026515323baf6393"
            ;;
        *)
            fail "RTK $RTK_VERSION does not provide a release for $rtk_platform $rtk_architecture."
            ;;
    esac
}

install_rtk() {
    select_rtk_release
    rtk_archive_url="$RTK_RELEASE_BASE_URL/$rtk_asset_name"
    if [ "$dry_run" -eq 1 ]; then
        print_command curl -fsSL "$rtk_archive_url" -o "<temporary-archive>"
        printf '+ verify pinned SHA-256 for %s\n' "$rtk_asset_name"
        printf '+ extract rtk to %s\n' "${HOME:-~}/.local/bin/rtk"
        return 0
    fi

    [ -n "${HOME:-}" ] || fail "HOME is required to install RTK."
    temporary_file=$(mktemp "${TMPDIR:-/tmp}/luicode-rtk.XXXXXX") || fail "Unable to create a temporary RTK archive."
    print_command curl -fsSL "$rtk_archive_url" -o "$temporary_file"
    if curl -fsSL "$rtk_archive_url" -o "$temporary_file"; then
        :
    else
        status=$?
        fail "Could not download RTK $RTK_VERSION (curl exit code $status)."
    fi
    [ -s "$temporary_file" ] || fail "The downloaded RTK archive was empty."

    if command -v sha256sum >/dev/null 2>&1; then
        print_command sha256sum "$temporary_file"
        rtk_actual_sha256=$(sha256sum "$temporary_file") || fail "Could not hash the downloaded RTK archive."
    elif command -v shasum >/dev/null 2>&1; then
        print_command shasum -a 256 "$temporary_file"
        rtk_actual_sha256=$(shasum -a 256 "$temporary_file") || fail "Could not hash the downloaded RTK archive."
    else
        fail "RTK installation requires sha256sum or shasum for checksum verification."
    fi
    rtk_actual_sha256=${rtk_actual_sha256%% *}
    [ "$rtk_actual_sha256" = "$rtk_asset_sha256" ] || fail "RTK checksum verification failed for $rtk_asset_name."

    if rtk_archive_entries=$(tar -tzf "$temporary_file"); then
        :
    else
        fail "The verified RTK archive could not be inspected."
    fi
    [ "$rtk_archive_entries" = "rtk" ] || fail "The verified RTK archive did not contain exactly one root rtk executable."

    rtk_install_directory="$HOME/.local/bin"
    run mkdir -p "$rtk_install_directory"
    temporary_binary=$(mktemp "$rtk_install_directory/.rtk.XXXXXX") || fail "Unable to create a temporary RTK executable."
    print_command tar -xOzf "$temporary_file" rtk
    if tar -xOzf "$temporary_file" rtk >"$temporary_binary"; then
        :
    else
        fail "The verified RTK archive could not be extracted."
    fi
    [ -s "$temporary_binary" ] || fail "The verified RTK executable was empty."
    run chmod +x "$temporary_binary"
    run mv "$temporary_binary" "$rtk_install_directory/rtk"
    temporary_binary=""
    rm -f "$temporary_file"
    temporary_file=""
}

ensure_rtk() {
    if command -v rtk >/dev/null 2>&1; then
        printf 'RTK already found on PATH; verifying it without updating it.\n'
    else
        install_rtk
        add_known_bin_directories
    fi

    verify_rtk_command
}

run_rtk_init() {
    print_command env RTK_TELEMETRY_DISABLED=1 rtk "$@"
    if [ "$dry_run" -eq 1 ]; then
        return 0
    fi

    if RTK_TELEMETRY_DISABLED=1 "$rtk_path" "$@"; then
        return 0
    else
        status=$?
    fi

    fail "RTK configuration failed with exit code $status. Correct the reported RTK error, then rerun the installer."
}

ensure_rtk_claude_config_directory() {
    if [ -n "${CLAUDE_CONFIG_DIR:-}" ]; then
        rtk_claude_config_directory=$CLAUDE_CONFIG_DIR
    else
        [ -n "${HOME:-}" ] || fail "HOME is required to configure RTK for Claude Code."
        rtk_claude_config_directory="$HOME/.claude"
    fi
    run mkdir -p "$rtk_claude_config_directory"
}

configure_rtk_for_selected_agents() {
    [ "$enable_rtk" -eq 1 ] || return 0

    step "Installing and configuring RTK token optimization"
    ensure_rtk

    if [ "$install_claude" -eq 1 ]; then
        ensure_rtk_claude_config_directory
        run_rtk_init init --global --auto-patch
    fi
    if [ "$install_codex" -eq 1 ]; then
        run_rtk_init init --global --codex
    fi
    if [ "$install_pi" -eq 1 ] && [ "$pi_available" -eq 1 ]; then
        run_rtk_init init --global --agent pi
    fi
    if [ "$install_cline" -eq 1 ]; then
        printf 'Optional for each project: cd <project> && RTK_TELEMETRY_DISABLED=1 rtk init --agent cline\n'
    fi
}

ensure_claude() {
    if command -v claude >/dev/null 2>&1; then
        printf 'Claude Code already found on PATH; verifying it.\n'
    else
        download_and_run "$CLAUDE_INSTALL_URL" bash "Claude Code"
        add_known_bin_directories
    fi

    verify_command claude "Claude Code"
}

ensure_codex() {
    if command -v codex >/dev/null 2>&1; then
        printf 'Codex already found on PATH; verifying it.\n'
    else
        download_and_run "$CODEX_INSTALL_URL" sh "Codex" 1
        add_known_bin_directories
    fi

    verify_command codex "Codex"
}

ensure_pi() {
    pi_available=0
    add_npm_bin_directories
    existing_pi_path=$(command -v pi 2>/dev/null || true)

    if [ "$dry_run" -eq 1 ] && command -v pi >/dev/null 2>&1; then
        printf 'Pi already found on PATH; verifying it.\n'
    elif pi_command_is_compatible; then
        printf 'Pi already found on PATH; verifying it.\n'
    else
        if [ -n "$existing_pi_path" ]; then
            printf "The existing 'pi' command at %s is not Pi Coding Agent; installing Pi.\n" "$existing_pi_path"
        fi
        download_and_run "$PI_INSTALL_URL" sh "Pi"
        add_npm_bin_directories

        if [ "$dry_run" -eq 0 ]; then
            current_pi_path=$(command -v pi 2>/dev/null || true)
            if [ -z "$current_pi_path" ] ||
                { [ -n "$existing_pi_path" ] &&
                    [ "$current_pi_path" = "$existing_pi_path" ] &&
                    ! pi_command_is_compatible; }; then
                printf 'Pi was not installed; continuing without it.\n'
                return 0
            fi
        fi
    fi

    verify_pi_command
    pi_available=1
}

opencode_version() {
    opencode_output=$("$1" --version) || return 1
    printf '%s\n' "$opencode_output" | sed -nE 's/^[[:space:]]*(opencode([[:space:]]+version)?[[:space:]]+)?v?([0-9]+\.[0-9]+\.[0-9]+)(\+[0-9A-Za-z.-]+)?[[:space:]]*$/\3\4/p'
}

opencode_rtk_plugin() {
    opencode_plugin_path="$HOME/.config/opencode/plugins/rtk.ts"
    if [ ! -e "$opencode_plugin_path" ] && [ ! -L "$opencode_plugin_path" ]; then
        return 0
    fi
    [ -f "$opencode_plugin_path" ] && [ ! -L "$opencode_plugin_path" ] ||
        fail "Disable or migrate the RTK plugin at $opencode_plugin_path manually, then rerun the installer."
    # The backup lives in .config/opencode; check its parents as well as the
    # plugin directory so a linked parent cannot redirect either mutation.
    for opencode_parent in "$HOME/.config" "$HOME/.config/opencode" "$HOME/.config/opencode/plugins"; do
        [ ! -L "$opencode_parent" ] ||
            fail "The RTK plugin directory is linked: $opencode_parent. Disable or migrate it manually, then rerun the installer."
    done
    if command -v sha256sum >/dev/null 2>&1; then
        opencode_plugin_hash=$(sha256sum "$opencode_plugin_path") || return 1
    elif command -v shasum >/dev/null 2>&1; then
        opencode_plugin_hash=$(shasum -a 256 "$opencode_plugin_path") || return 1
    else
        fail "Checking the old OpenCode RTK plugin requires sha256sum or shasum."
    fi
    [ "${opencode_plugin_hash%% *}" = "6530c131946c84892f9522abd68d4e513e1e658d8ddbad1f59388c86ebbcb6bb" ] ||
        fail "The RTK plugin at $opencode_plugin_path was modified or is unrecognized. Disable or migrate it manually, then rerun the installer."
    printf '%s\n' "$opencode_plugin_path"
}

assert_no_opencode_processes_running() {
    [ -z "$(luicode_process_ids opencode)$(luicode_process_ids opencode2)" ] ||
        fail "Close OpenCode before replacing its executable or RTK plugin, then rerun the installer."
}

run_opencode_installer() {
    # Recheck after the script download. Upstream owns the actual installation.
    assert_no_opencode_processes_running
    VERSION= bash "$@"
}

ensure_opencode() {
    [ -n "${HOME:-}" ] || fail "HOME is required to install OpenCode."
    opencode_native="$HOME/.opencode/bin/opencode"
    opencode_path=${original_opencode_path:-$(command -v opencode || true)}
    if [ "$dry_run" -eq 1 ]; then
        print_command opencode --version
        printf 'Install stable OpenCode 2 if absent, or migrate v1 at %s; external v1 requires manual upgrade.\n' "$opencode_native"
        printf 'Check and back up the recognized old OpenCode RTK plugin if present.\n'
        if [ -z "$opencode_path" ]; then
            download_and_run "$OPENCODE_INSTALL_URL" bash "OpenCode"
        fi
        return 0
    fi

    opencode_install=1
    if [ -n "$opencode_path" ]; then
        opencode_current=$(opencode_version "$opencode_path") ||
            fail "Could not read OpenCode version at $opencode_path. Correct that installation, then rerun the installer."
        case "$opencode_current" in
            2.*) opencode_install=0 ;;
            1.*)
                [ "$opencode_path" = "$opencode_native" ] ||
                    fail "OpenCode 1 at $opencode_path requires manual migration. Remove it with its package manager (npm: npm uninstall -g opencode-ai), then rerun this installer. See https://opencode.ai/v2/docs/migrate-v1/"
                ;;
            *) fail "OpenCode at $opencode_path is not a recognized stable v1 or v2. Correct that installation, then rerun the installer. See https://opencode.ai/v2/docs/migrate-v1/" ;;
        esac
    fi
    opencode_plugin=$(opencode_rtk_plugin) || return $?
    if [ "$opencode_install" -eq 1 ] || [ -n "$opencode_plugin" ]; then
        assert_no_opencode_processes_running
    fi
    if [ "$opencode_install" -eq 1 ]; then
        for opencode_target in "$HOME/.opencode" "$HOME/.opencode/bin" "$opencode_native"; do
            [ ! -L "$opencode_target" ] || fail "OpenCode installation path is linked: $opencode_target. Migrate it manually."
        done
        download_and_run "$OPENCODE_INSTALL_URL" run_opencode_installer "OpenCode"
        add_known_bin_directories
        hash -r 2>/dev/null || true
        opencode_installed=$(opencode_version "$opencode_native") || fail "Could not verify installed OpenCode at $opencode_native."
        case "$opencode_installed" in
            2.*) ;;
            *) fail "The OpenCode installer did not install stable OpenCode 2. See https://opencode.ai/v2/docs/" ;;
        esac
    fi
    # Check the command selected after the installer's PATH additions.
    hash -r 2>/dev/null || true
    opencode_path=$(command -v opencode || true)
    [ -n "$opencode_path" ] || fail "OpenCode is not available on PATH after installation."
    opencode_current=$(opencode_version "$opencode_path") || fail "Could not verify OpenCode at $opencode_path."
    case "$opencode_current" in
        2.*) printf 'Verified OpenCode %s at %s.\n' "$opencode_current" "$opencode_path" ;;
        *) fail "OpenCode at $opencode_path is not stable OpenCode 2. Correct PATH, then rerun the installer." ;;
    esac
    if [ -n "$opencode_plugin" ]; then
        opencode_plugin=$(opencode_rtk_plugin) || return $?
        [ -n "$opencode_plugin" ] || return 0
        assert_no_opencode_processes_running
        opencode_backup=$(mktemp "$HOME/.config/opencode/rtk-v1-XXXXXX") || fail "Could not create an RTK plugin backup."
        if mv "$opencode_plugin" "$opencode_backup"; then
            printf 'OpenCode 2 RTK support is unavailable; the old plugin was saved at %s.\n' "$opencode_backup"
        else
            rm -f "$opencode_backup"
            fail "Could not disable the old RTK plugin at $opencode_plugin."
        fi
    fi
}

ensure_cline() {
    add_npm_bin_directories

    if command -v cline >/dev/null 2>&1; then
        printf 'Cline already found on PATH; verifying it.\n'
    else
        command -v npm >/dev/null 2>&1 || fail "Cline installation requires npm. Install Node.js from https://nodejs.org/en/download, then rerun the installer."
        run npm install -g cline
        add_npm_bin_directories
    fi

    verify_command cline "Cline"
}

hermes_platform_is_supported() {
    if [ "$TERMUX" -eq 1 ]; then
        return 1
    fi
    hermes_platform=$(uname -s)
    hermes_architecture=$(uname -m)
    case "$hermes_platform:$hermes_architecture" in
        Linux:x86_64|Linux:amd64|Linux:aarch64|Linux:arm64|Darwin:aarch64|Darwin:arm64)
            return 0
            ;;
        *)
            return 1
            ;;
    esac
}

confirm_hermes_platform() {
    if hermes_platform_is_supported; then
        return 0
    fi
    fail "Hermes Agent does not provide a supported release for $hermes_platform $hermes_architecture."
}

install_hermes() {
    confirm_hermes_platform
    download_and_run "$HERMES_INSTALL_URL" bash "Hermes Agent" 0 --non-interactive --skip-setup
    add_known_bin_directories
}

ensure_hermes() {
    if command -v hermes >/dev/null 2>&1; then
        printf 'Hermes Agent already found on PATH; verifying it.\n'
    else
        install_hermes
    fi

    verify_command hermes "Hermes Agent"
}

current_dsh_version() {
    if output=$(dsh --version 2>/dev/null); then
        :
    else
        return 1
    fi

    version=$(printf '%s\n' "$output" | awk '
        match($0, /[0-9]+\.[0-9]+\.[0-9]+-[0-9A-Za-z][0-9A-Za-z.-]*/) {
            print substr($0, RSTART, RLENGTH)
            exit
        }
    ')
    [ -n "$version" ] || return 1
    printf '%s\n' "$version"
}

current_node_version() {
    if output=$(node --version 2>/dev/null); then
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

dsh_node_version_is_supported() {
    version=$1
    major=${version%%.*}
    rest=${version#*.}
    [ "$rest" != "$version" ] || return 1
    minor=${rest%%.*}
    case "$major:$minor" in
        *[!0-9:]*|:*) return 1 ;;
    esac
    if [ "$major" -eq 22 ]; then
        [ "$minor" -ge 19 ]
        return
    fi
    [ "$major" -ge 24 ]
}

dsh_toolchain_is_supported() {
    command -v node >/dev/null 2>&1 || return 1
    command -v npm >/dev/null 2>&1 || return 1
    version=$(current_node_version) || return 1
    dsh_node_version_is_supported "$version"
}

require_dsh_toolchain() {
    command -v node >/dev/null 2>&1 || fail "DeepSeek Harness requires Node.js ^22.19.0 or >=24.0.0 and npm. Install Node.js, then rerun the installer."
    command -v npm >/dev/null 2>&1 || fail "DeepSeek Harness requires npm. Install npm, then rerun the installer."
    version=$(current_node_version) || fail "DeepSeek Harness requires a readable Node.js version."
    dsh_node_version_is_supported "$version" || fail "DeepSeek Harness requires Node.js ^22.19.0 or >=24.0.0; found Node.js $version."
}

verify_dsh_command() {
    if [ "$dry_run" -eq 1 ]; then
        print_command dsh --version
        return 0
    fi

    command -v dsh >/dev/null 2>&1 || fail "DeepSeek Harness was installed, but 'dsh' is not available on PATH."
    version=$(current_dsh_version) || fail "DeepSeek Harness is present, but 'dsh --version' did not return its preview semantic version."
    [ "$version" = "$DSH_VERSION" ] || fail "DeepSeek Harness $DSH_VERSION is required; found $version after installation."
    printf 'Verified DeepSeek Harness %s.\n' "$version"
}

install_dsh_package() {
    require_dsh_toolchain
    run npm install -g "$DSH_PACKAGE"
    add_npm_bin_directories
}

ensure_dsh() {
    add_npm_bin_directories

    if [ "$dry_run" -eq 1 ]; then
        if command -v dsh >/dev/null 2>&1; then
            print_command dsh --version
            printf 'The exact supported DeepSeek Harness preview will be preserved; another version will be replaced.\n'
        else
            command -v node >/dev/null 2>&1 || fail "DeepSeek Harness requires Node.js ^22.19.0 or >=24.0.0 and npm. Install Node.js, then rerun the installer."
            command -v npm >/dev/null 2>&1 || fail "DeepSeek Harness requires npm. Install npm, then rerun the installer."
            print_command npm install -g "$DSH_PACKAGE"
        fi
        verify_dsh_command
        return 0
    fi

    require_dsh_toolchain
    if command -v dsh >/dev/null 2>&1; then
        version=$(current_dsh_version) || fail "DeepSeek Harness is present, but 'dsh --version' did not return its preview semantic version."
        if [ "$version" = "$DSH_VERSION" ]; then
            printf 'DeepSeek Harness %s already matches the supported preview; leaving it unchanged.\n' "$version"
            return 0
        fi
        printf 'DeepSeek Harness %s does not match %s; replacing it with the supported preview.\n' "$version" "$DSH_VERSION"
    fi

    install_dsh_package
    verify_dsh_command
}

install_grok_build() {
    download_and_run "$GROK_INSTALL_URL" bash "Grok Build"
    add_known_bin_directories
}

ensure_grok() {
    if command -v grok >/dev/null 2>&1; then
        printf 'Grok Build already found on PATH; verifying it.\n'
    else
        install_grok_build
    fi

    verify_command grok "Grok Build"
}

install_muse_code() {
    case "$(uname -s)" in
        Darwin|Linux)
            if [ "$TERMUX" -eq 1 ]; then
                fail "Muse Code is not supported on Android/Termux."
            fi
            ;;
        *) fail "Meta's official Muse Code installer supports macOS, Linux, and WSL only." ;;
    esac
    download_and_run "$MUSE_INSTALL_URL" bash "Muse Code"
    add_known_bin_directories
}

ensure_muse() {
    if command -v muse >/dev/null 2>&1; then
        printf 'Muse Code already found on PATH; verifying it.\n'
    else
        install_muse_code
    fi

    verify_command muse "Muse Code"
}

install_aider_cli() {
    run uv tool install --force --python python3.12 --with pip aider-chat@latest
}

ensure_aider() {
    if ! command -v aider >/dev/null 2>&1 && [ "$dry_run" -eq 0 ]; then
        add_uv_tool_bin_directory
    fi

    if command -v aider >/dev/null 2>&1; then
        printf 'Aider already found on PATH; verifying it.\n'
    else
        install_aider_cli
    fi

    verify_command aider "Aider"
}

install_jcode_cli() {
    if [ "$TERMUX" -eq 1 ]; then
        # jcode ships a glibc-linked binary that patchelf must retarget, so
        # both packages are required before its installer runs.
        printf 'jcode needs glibc and patchelf on Android/Termux.\n'
        run pkg install -y glibc patchelf
    fi
    download_and_run "$JCODE_INSTALL_URL" bash "jcode"
}

ensure_jcode() {
    if command -v jcode >/dev/null 2>&1; then
        printf 'jcode already found on PATH; verifying it.\n'
    else
        install_jcode_cli
    fi

    verify_command jcode "jcode"
}

ensure_selected_coding_agents() {
    if [ "$install_claude" -eq 1 ]; then
        step "Ensuring Claude Code is installed"
        ensure_claude
    fi

    if [ "$install_codex" -eq 1 ]; then
        step "Ensuring Codex is installed"
        ensure_codex
    fi

    if [ "$install_pi" -eq 1 ]; then
        step "Checking or installing Pi"
        ensure_pi
    fi

    if [ "$install_opencode" -eq 1 ]; then
        step "Ensuring OpenCode is installed"
        ensure_opencode
    fi

    if [ "$install_cline" -eq 1 ]; then
        step "Ensuring Cline CLI is installed"
        ensure_cline
    fi

    if [ "$install_hermes" -eq 1 ]; then
        step "Ensuring Hermes Agent is installed"
        ensure_hermes
    fi

    if [ "$install_dsh" -eq 1 ]; then
        step "Ensuring DeepSeek Harness is installed"
        ensure_dsh
    fi

    if [ "$install_grok" -eq 1 ]; then
        step "Ensuring Grok Build is installed"
        ensure_grok
    fi

    if [ "$install_muse" -eq 1 ]; then
        step "Ensuring Muse Code is installed"
        ensure_muse
    fi

    if [ "$install_aider" -eq 1 ]; then
        step "Ensuring Aider is installed"
        ensure_aider
    fi

    if [ "$install_jcode" -eq 1 ]; then
        step "Ensuring jcode is installed"
        ensure_jcode
    fi

    if [ "$install_claude" -eq 0 ] && [ "$install_codex" -eq 0 ] && [ "$pi_available" -eq 0 ] && [ "$install_opencode" -eq 0 ] && [ "$install_cline" -eq 0 ] && [ "$install_hermes" -eq 0 ] && [ "$install_dsh" -eq 0 ] && [ "$install_grok" -eq 0 ] && [ "$install_muse" -eq 0 ] && [ "$install_aider" -eq 0 ] && [ "$install_jcode" -eq 0 ]; then
        fail "No selected coding agent was installed. Re-run the installer and choose at least one."
    fi
}

current_uv_version() {
    if output=$(uv --version); then
        :
    else
        return 1
    fi

    case "$output" in
        uv\ *) version=${output#uv } ;;
        *) version=$output ;;
    esac
    version=${version%% *}

    case "$version" in
        [0-9]*.[0-9]*.[0-9]*) printf '%s\n' "$version" ;;
        *) return 1 ;;
    esac
}

stable_version_is_supported() {
    case "$1" in
        *-*) return 1 ;;
    esac

    current=${1%%+*}
    minimum=${2%%+*}

    old_ifs=$IFS
    IFS=.
    set -- $current
    current_major=${1:-0}
    current_minor=${2:-0}
    current_patch=${3:-0}
    set -- $minimum
    minimum_major=${1:-0}
    minimum_minor=${2:-0}
    minimum_patch=${3:-0}
    IFS=$old_ifs

    case "$current_major$current_minor$current_patch$minimum_major$minimum_minor$minimum_patch" in
        *[!0-9]*) return 1 ;;
    esac

    [ "$current_major" -gt "$minimum_major" ] && return 0
    [ "$current_major" -lt "$minimum_major" ] && return 1
    [ "$current_minor" -gt "$minimum_minor" ] && return 0
    [ "$current_minor" -lt "$minimum_minor" ] && return 1
    [ "$current_patch" -ge "$minimum_patch" ]
}

verify_uv() {
    if [ "$dry_run" -eq 1 ]; then
        print_command uv --version
        return 0
    fi

    command -v uv >/dev/null 2>&1 || fail "uv was installed, but it is not available on PATH."
    version=$(current_uv_version) || fail "uv is present, but 'uv --version' did not return a valid version."
    if ! stable_version_is_supported "$version" "$MIN_UV_VERSION"; then
        fail "Stable uv $MIN_UV_VERSION or newer is required; found uv $version after installation."
    fi

    printf 'Verified uv %s.\n' "$version"
}

uv_installer_home_directory() {
    if [ -n "${HOME:-}" ]; then
        printf '%s\n' "$HOME"
        return 0
    fi

    if [ -n "${USER:-}" ]; then
        user_name=$USER
    else
        user_name=$(id -un) || fail "Could not determine the current user for uv installation."
    fi
    home_directory=$(getent passwd "$user_name" | cut -d: -f6)
    [ -n "$home_directory" ] || fail "Could not determine the home directory for uv installation."
    printf '%s\n' "$home_directory"
}

uv_install_bin_directory() {
    force_install_directory=""
    if [ -n "${UV_INSTALL_DIR:-}" ]; then
        force_install_directory=$UV_INSTALL_DIR
    elif [ -n "${UV_UNMANAGED_INSTALL:-}" ]; then
        force_install_directory=$UV_UNMANAGED_INSTALL
    fi

    if [ -n "$force_install_directory" ]; then
        inferred_home=$(uv_installer_home_directory)
        cargo_home=${CARGO_HOME:-$inferred_home/.cargo}
        if [ "$force_install_directory" = "$cargo_home" ]; then
            printf '%s/bin\n' "$force_install_directory"
        else
            printf '%s\n' "$force_install_directory"
        fi
    elif [ -n "${XDG_BIN_HOME:-}" ]; then
        printf '%s\n' "$XDG_BIN_HOME"
    elif [ -n "${XDG_DATA_HOME:-}" ]; then
        printf '%s/../bin\n' "$XDG_DATA_HOME"
    else
        inferred_home=$(uv_installer_home_directory)
        printf '%s/.local/bin\n' "$inferred_home"
    fi
}

ensure_uv() {
    if [ "$TERMUX" -eq 1 ]; then
        step "Ensuring uv is installed via pkg (Termux)"
        if [ "$dry_run" -eq 1 ]; then
            print_command pkg install uv
            return 0
        fi
        run pkg update
        run pkg install uv
        verify_uv
        return 0
    fi

    if [ "$dry_run" -eq 1 ]; then
        if command -v uv >/dev/null 2>&1; then
            print_command uv --version
            printf 'A compatible existing uv will be left unchanged; an obsolete one will be replaced by the standalone installer.\n'
        else
            printf 'uv is not installed; the current standalone uv would be installed.\n'
            download_and_run "$UV_INSTALL_URL" sh "uv"
            verify_uv
        fi
        return 0
    fi

    if command -v uv >/dev/null 2>&1; then
        version=$(current_uv_version) || fail "uv is present, but 'uv --version' did not return a valid version."
        if stable_version_is_supported "$version" "$MIN_UV_VERSION"; then
            printf 'uv %s already satisfies >=%s; leaving it unchanged.\n' "$version" "$MIN_UV_VERSION"
            return 0
        fi
        printf 'uv %s does not satisfy stable >=%s; installing the current standalone uv.\n' "$version" "$MIN_UV_VERSION"
    else
        printf 'uv is not installed; installing the current standalone uv.\n'
    fi

    printf 'Downloading uv from %s\n' "$UV_INSTALL_URL"
    download_and_run "$UV_INSTALL_URL" sh "uv"
    uv_bin=$(uv_install_bin_directory) || return $?
    prioritize_path_entry "$uv_bin"
    verify_uv
}

# ---------------------------------------------------------------------------
# Android/Termux one-command installer
# ---------------------------------------------------------------------------
# Termux cannot use the uv tool flow used everywhere else: uv ships no managed
# CPython build for Android, so the package is installed with the interpreter
# from `pkg` against a checkout kept in a user-owned directory. Every path here
# is POSIX sh, needs no root, and never writes outside $HOME.
LUICODE_REPO_URL="https://github.com/$REPO_SLUG.git"
# Deliberately not $HOME/.luicode: that is the live config/data directory
# (config/paths.py LUICODE_CONFIG_DIRNAME) and scripts/uninstall.sh purges it
# with `rm -rf`, which would destroy the checkout and the user's config.
# Guarded so an unset HOME cannot break the non-Termux flow under `set -u`;
# detect_platform rejects an unset HOME before this value is used.
LUICODE_SRC_DIR="${LUICODE_SRC_DIR:-${HOME:-}/.luicode-src}"
# Config/data directory (config/paths.py LUICODE_CONFIG_DIRNAME). A release pin
# recorded here lets a later main-tracking run explain that it is moving the user
# back to main. Both uninstallers purge this directory, so the pin never outlives
# the install. Guarded for the same unset-HOME reason as LUICODE_SRC_DIR.
LUICODE_CONFIG_DIR="${LUICODE_CONFIG_DIR:-${HOME:-}/.luicode}"
LUICODE_RELEASE_PIN_FILE="$LUICODE_CONFIG_DIR/.release-pin"
LUICODE_RELEASE_TAG=""
LUICODE_MIN_PYTHON_VERSION="3.14.0"
# Built-in Settings defaults (src/luicode/config/settings.py). Used only to
# report the web URL when the effective settings cannot be loaded.
LUICODE_DEFAULT_PORT="8082"
PATH_MARKER_BEGIN="# >>> LUICode PATH >>>"
PATH_MARKER_END="# <<< LUICode PATH <<<"
# luicode-run commands. `luicode` and `luicode-init` are also listed in
# LUICODE_COMMANDS above so stale copies from older releases are replaced.
LUICODE_TERMUX_COMMANDS="luicode luicode-server"
PYTHON=""

print_termux_banner() {
    cat <<'BANNER'
========================================
      LUICode Installer for Android
========================================
BANNER
}

detect_platform() {
    print_termux_banner
    if [ -n "${TERMUX_VERSION:-}" ]; then
        printf 'Detected Termux %s on Android.\n' "$TERMUX_VERSION"
    else
        printf 'Detected Termux on Android (TERMUX_VERSION is not set).\n'
    fi
    if [ "$(id -u 2>/dev/null || echo 0)" = "0" ]; then
        fail "This installer must not run as root. Run it as your normal Termux user without sudo."
    fi
    [ -n "${HOME:-}" ] ||
        fail "HOME is not set. LUICode must be installed in your home directory."
    printf 'Home directory: %s\n' "$HOME"
    printf 'Source directory: %s\n\n' "$LUICODE_SRC_DIR"
}

run_pkg() {
    # Like run, but reports a Termux-specific remedy when pkg fails.
    pkg_hint=$1
    shift
    print_command "$@"
    if [ "$dry_run" -eq 1 ]; then
        return 0
    fi
    if "$@"; then
        return 0
    else
        pkg_status=$?
    fi
    fail "\"$*\" failed with exit code $pkg_status. $pkg_hint"
}

install_termux_dependencies() {
    step "Updating Termux packages"
    run_pkg \
        'Refresh the package lists with "pkg update", check your network, then rerun this installer.' \
        pkg update -y
    if [ "$dry_run" -eq 1 ]; then
        run_pkg 'Refresh the package lists with "pkg update", then rerun this installer.' \
            pkg upgrade -y
    elif print_command pkg upgrade -y && pkg upgrade -y; then
        printf 'Termux packages upgraded.\n'
    else
        # A failing upgrade must not block installing LUICode itself.
        printf 'warning: "pkg upgrade -y" failed; continuing with the installed packages.\n' >&2
    fi

    step "Ensuring python, git, and curl are installed"
    if [ "$dry_run" -eq 1 ]; then
        run_pkg 'Refresh the package lists with "pkg update", then rerun this installer.' \
            pkg install -y python git curl
        return 0
    fi

    missing_packages=""
    for package_name in python git curl; do
        if ! command -v "$package_name" >/dev/null 2>&1; then
            missing_packages="$missing_packages $package_name"
        fi
    done
    if [ -n "$missing_packages" ]; then
        printf 'Missing Termux packages:%s\n' "$missing_packages"
        run_pkg \
            "Termux could not install$missing_packages. Refresh the package lists with \"pkg update\", check your network, then rerun this installer." \
            pkg install -y $missing_packages
    else
        printf 'python, git, and curl are already installed.\n'
    fi
}

termux_python_version() {
    "$PYTHON" -c 'import sys; print("%d.%d.%d" % sys.version_info[:3])' 2>/dev/null
}

detect_python() {
    step "Detecting Python"
    if [ "$dry_run" -eq 1 ]; then
        return 0
    fi

    for python_candidate in python python3; do
        if command -v "$python_candidate" >/dev/null 2>&1; then
            PYTHON=$python_candidate
            break
        fi
    done
    [ -n "$PYTHON" ] ||
        fail "Python was not found. Run \"pkg install python\", then rerun this installer."

    printf 'Using interpreter: %s\n' "$PYTHON"
    "$PYTHON" --version 2>&1 ||
        fail "\"$PYTHON --version\" failed. Reinstall Python with \"pkg reinstall python\", then rerun this installer."

    python_version=$(termux_python_version) ||
        fail "Could not read the version of $PYTHON. Reinstall it with \"pkg reinstall python\", then rerun this installer."
    stable_version_is_supported "$python_version" "$LUICODE_MIN_PYTHON_VERSION" ||
        fail "LUICode requires Python $LUICODE_MIN_PYTHON_VERSION or newer; $PYTHON is $python_version. Run \"pkg upgrade python\", then rerun this installer."
    printf 'Python %s satisfies the >=%s requirement.\n' "$python_version" "$LUICODE_MIN_PYTHON_VERSION"
}

upgrade_pip() {
    step "Ensuring pip is available"
    if [ "$dry_run" -eq 1 ]; then
        printf 'Would upgrade pip with the detected interpreter.\n'
        return 0
    fi

    "$PYTHON" -m pip --version >/dev/null 2>&1 ||
        fail "pip is not available for $PYTHON. Run \"pkg reinstall python\", then rerun this installer."

    if "$PYTHON" -m pip install --upgrade pip; then
        printf 'pip is up to date.\n'
    else
        # Termux marks its Python package as externally managed, so a global
        # pip upgrade can be refused. The bundled pip still installs packages.
        printf 'warning: could not upgrade pip; continuing with the pip bundled with %s.\n' "$PYTHON" >&2
    fi
}

sync_luicode_source() {
    step "Fetching the luicode source into $LUICODE_SRC_DIR"
    if [ "$dry_run" -eq 1 ]; then
        if [ -d "$LUICODE_SRC_DIR/.git" ]; then
            print_command git -C "$LUICODE_SRC_DIR" pull --ff-only
        else
            print_command git clone "$LUICODE_REPO_URL" "$LUICODE_SRC_DIR"
        fi
        return 0
    fi

    if [ -d "$LUICODE_SRC_DIR/.git" ]; then
        # Untracked build artifacts (egg-info) are ignored so an editable
        # install does not permanently block updates. --ff-only never discards
        # tracked work either, so nothing needs to be stashed to stay safe.
        if [ -n "$(git -C "$LUICODE_SRC_DIR" status --porcelain --untracked-files=no 2>/dev/null)" ]; then
            printf 'warning: %s has uncommitted changes; skipping the update so nothing is discarded.\n' "$LUICODE_SRC_DIR" >&2
            printf 'Commit or stash those changes, then rerun this installer to update.\n' >&2
            return 0
        fi
        run git -C "$LUICODE_SRC_DIR" pull --ff-only
        return 0
    fi

    if [ -e "$LUICODE_SRC_DIR" ]; then
        fail "$LUICODE_SRC_DIR already exists but is not a git checkout. Move it aside, then rerun this installer."
    fi

    run git clone "$LUICODE_REPO_URL" "$LUICODE_SRC_DIR"
}

install_luicode_from_source() {
    step "Installing the luicode package"
    if [ "$dry_run" -eq 1 ]; then
        if [ -f "$LUICODE_SRC_DIR/pyproject.toml" ]; then
            print_command "$PYTHON" -m pip install -e .
        elif [ -f "$LUICODE_SRC_DIR/requirements.txt" ]; then
            print_command "$PYTHON" -m pip install -r "$LUICODE_SRC_DIR/requirements.txt"
        fi
        return 0
    fi

    assert_no_luicode_processes_running

    if [ -f "$LUICODE_SRC_DIR/pyproject.toml" ]; then
        source_directory=$PWD
        cd "$LUICODE_SRC_DIR" || fail "Could not enter $LUICODE_SRC_DIR."
        run "$PYTHON" -m pip install -e .
        cd "$source_directory" || fail "Could not return to $source_directory."
    elif [ -f "$LUICODE_SRC_DIR/requirements.txt" ]; then
        run "$PYTHON" -m pip install -r "$LUICODE_SRC_DIR/requirements.txt"
    else
        fail "Neither pyproject.toml nor requirements.txt exists in $LUICODE_SRC_DIR. Move the directory aside, then rerun this installer."
    fi
}

resolve_luicode_bin_dir() {
    LUICODE_BIN_DIR=""
    if [ "$dry_run" -eq 1 ]; then
        if [ -n "${HOME:-}" ]; then
            LUICODE_BIN_DIR="$HOME/.local/bin"
        fi
        return 0
    fi

    scripts_directory=$("$PYTHON" -c 'import sysconfig; print(sysconfig.get_path("scripts"))' 2>/dev/null || true)
    user_base=$("$PYTHON" -m site --user-base 2>/dev/null || true)

    # Ordered candidates, most specific first.
    set --
    if [ -n "${XDG_BIN_HOME:-}" ]; then
        set -- "$@" "$XDG_BIN_HOME"
    fi
    if [ -n "$scripts_directory" ]; then
        set -- "$@" "$scripts_directory"
    fi
    if [ -n "$user_base" ]; then
        set -- "$@" "$user_base/bin"
    fi
    if [ -n "${HOME:-}" ]; then
        set -- "$@" "$HOME/.local/bin"
    fi

    # Prefer the directory pip actually wrote the entry points to.
    for candidate_directory in "$@"; do
        if [ -x "$candidate_directory/luicode-server" ]; then
            LUICODE_BIN_DIR=$candidate_directory
            return 0
        fi
    done
    for candidate_directory in "$@"; do
        if [ -d "$candidate_directory" ]; then
            LUICODE_BIN_DIR=$candidate_directory
            return 0
        fi
    done

    fail "Could not find a directory for the luicode entry points. Looked in: $*"
}

termux_rc_file() {
    case "${SHELL:-}" in
        *zsh) termux_rc="$HOME/.zshrc" ;;
        *bash) termux_rc="$HOME/.bashrc" ;;
        *) termux_rc="$HOME/.profile" ;;
    esac
    if [ ! -e "$termux_rc" ]; then
        # Never create a stray rc file when the user's real one already exists.
        for termux_alternative in "$HOME/.zshrc" "$HOME/.bashrc" "$HOME/.profile"; do
            if [ -e "$termux_alternative" ]; then
                termux_rc=$termux_alternative
                break
            fi
        done
    fi
    printf '%s\n' "$termux_rc"
}

termux_rc_file_is_configured() {
    [ -e "$1" ] || return 1
    grep -q -F "$PATH_MARKER_BEGIN" "$1" 2>/dev/null || return 1
    grep -q -F "export PATH=\"$LUICODE_BIN_DIR:\$PATH\"" "$1" 2>/dev/null || return 1
    return 0
}

termux_write_rc_block() {
    rc_target=$1
    rc_temporary=$(mktemp "$rc_target.luicode-XXXXXX" 2>/dev/null) ||
        fail "Could not create a temporary file next to $rc_target."

    # Drop any previous managed block, keeping every other line untouched.
    if [ -e "$rc_target" ]; then
        # Pure shell implementation: filter out the managed block between
        # markers. Reads its file operand only, so it can never block on an
        # inherited stdin.
        skipping=0
        # `read` returns non-zero on a final line with no trailing newline while
        # still assigning it, so the guard is what keeps that line from being
        # silently dropped. `line` is pre-set because `set -u` would otherwise
        # trip on a file whose first read hits end of file immediately.
        line=""
        while IFS= read -r line || [ -n "$line" ]; do
            if [ "$line" = "$PATH_MARKER_BEGIN" ]; then
                skipping=1
                continue
            fi
            if [ "$line" = "$PATH_MARKER_END" ]; then
                skipping=0
                continue
            fi
            if [ "$skipping" = 1 ]; then
                continue
            fi
            printf '%s\n' "$line"
        done < "$rc_target" > "$rc_temporary" ||
            fail "Could not rewrite $rc_target."
    else
        : > "$rc_temporary"
    fi

    # The separating blank line lives inside the block so repeated runs replace
    # it instead of stacking newlines. The surviving content is copied into
    # $rc_target first, then the block is appended to $rc_target: building it in
    # one command group over $rc_temporary would read and append the same file.
    cat "$rc_temporary" > "$rc_target" ||
        fail "Could not update $rc_target."

    {
        printf '\n%s\n' "$PATH_MARKER_BEGIN"
        printf '# Managed by the luicode installer; changes inside this block are overwritten.\n'
        printf 'export PATH="%s:$PATH"\n' "$LUICODE_BIN_DIR"
        printf '%s\n' "$PATH_MARKER_END"
    } >> "$rc_target" ||
        fail "Could not write the PATH block to $rc_target."

    rm -f "$rc_temporary"
}

configure_path() {
    step "Configuring PATH"
    resolve_luicode_bin_dir
    [ -n "$LUICODE_BIN_DIR" ] ||
        fail "Could not determine where the luicode entry points are installed."

    # Make the commands usable in this session so verification below is real.
    add_path_entry "$LUICODE_BIN_DIR"
    prioritize_path_entry "$LUICODE_BIN_DIR"
    printf 'Entry point directory: %s\n' "$LUICODE_BIN_DIR"

    luicode_rc_file=$(termux_rc_file)
    [ -n "$luicode_rc_file" ] ||
        fail "Could not determine which shell rc file to update."

    if [ "$dry_run" -eq 1 ]; then
        printf 'Would export %s from %s.\n' "$LUICODE_BIN_DIR" "$luicode_rc_file"
        return 0
    fi

    if termux_rc_file_is_configured "$luicode_rc_file"; then
        printf '%s already exports %s; leaving it unchanged.\n' "$luicode_rc_file" "$LUICODE_BIN_DIR"
        return 0
    fi

    termux_write_rc_block "$luicode_rc_file"
    printf 'Added %s to PATH in %s.\n' "$LUICODE_BIN_DIR" "$luicode_rc_file"
}

verify_installation() {
    step "Verifying the installation"
    if [ "$dry_run" -eq 1 ]; then
        for entry_point in $LUICODE_TERMUX_COMMANDS; do
            print_command "$entry_point" --version
        done
        return 0
    fi

    hash -r 2>/dev/null || true
    for entry_point in $LUICODE_TERMUX_COMMANDS; do
        entry_point_path=$(command -v "$entry_point" 2>/dev/null) ||
            fail "$entry_point is installed but is not on PATH. Add $LUICODE_BIN_DIR to PATH in $luicode_rc_file, then open a new Termux session."
        printf 'Found %s at %s\n' "$entry_point" "$entry_point_path"
        # --version is the supported non-starting check. `luicode-server --help`
        # is not handled by luicode.cli.entrypoints.serve and would start the
        # server, blocking the installer.
        entry_point_output=$("$entry_point_path" --version 2>&1) ||
            fail "$entry_point is installed but failed to run: $entry_point_output"
        printf 'Verified %s: %s\n' "$entry_point" "$entry_point_output"
    done
}

luicode_web_urls() {
    # Read the effective settings so the reported URL matches what the server
    # will actually bind, including a PORT override in ~/.luicode/.env.
    url_output=$(cd "$LUICODE_SRC_DIR" && "$PYTHON" -c '
from luicode.config.loader import get_settings
from luicode.config.server_urls import local_admin_url, local_proxy_root_url

settings = get_settings()
print(local_proxy_root_url(settings))
print(local_admin_url(settings))
' 2>&1) || return 1

    printf '%s\n' "$url_output" | sed -n '1p;2p'
}

print_success() {
    web_root_url=""
    web_admin_url=""
    if [ "$dry_run" -eq 0 ]; then
        if web_urls=$(luicode_web_urls); then
            web_root_url=$(printf '%s\n' "$web_urls" | sed -n '1p')
            web_admin_url=$(printf '%s\n' "$web_urls" | sed -n '2p')
        else
            # Settings default: HOST 127.0.0.1 (loopback only), which is the
            # address this same-device browser uses.
            web_root_url="http://127.0.0.1:$LUICODE_DEFAULT_PORT"
            web_admin_url="$web_root_url/admin"
        fi
    fi

    cat <<'SUMMARY'
========================================
       LUICode Installation Complete
========================================
SUMMARY
    printf '\n'
    printf 'Termux detected\n'
    printf 'Python installed\n'
    printf 'Git installed\n'
    printf 'LUICode installed in %s\n' "$LUICODE_SRC_DIR"
    printf 'CLI commands configured in %s\n' "$LUICODE_BIN_DIR"
    printf 'Installation verified\n'

    if [ "$dry_run" -eq 1 ]; then
        printf '\nDry run complete. No changes were made.\n'
        return 0
    fi

    printf '\nCommands:\n\n'
    for entry_point in $LUICODE_TERMUX_COMMANDS; do
        printf '  %s\n' "$entry_point"
    done
    printf '\nWeb interface:\n\n'
    printf '  %s\n' "$web_root_url"
    printf '  Admin UI: %s\n' "$web_admin_url"
    printf '\nFor long-running servers:\n\n'
    printf '  termux-wake-lock\n'
    printf '\nEnjoy LUICode!\n'
}

run_termux_installer() {
    step "Checking installation prerequisites"
    # awk, grep, mktemp, and sed ship with Termux's bootstrap termux-tools
    # package, so they are safe to require before any pkg call. git and python
    # are not, so they are ensured by install_termux_dependencies instead.
    require_command awk
    require_command grep
    require_command sed
    require_command mktemp

    install_termux_dependencies
    command -v git >/dev/null 2>&1 ||
        fail "git is still unavailable after \"pkg install git\". Check your Termux package sources with \"pkg update\", then rerun this installer."
    detect_python
    upgrade_pip
    sync_luicode_source
    install_luicode_from_source
    configure_path
    verify_installation

    step "Reporting Android notes"
    cat <<'NOTES'
The following are NOT supported on Android:
  - Local Whisper voice transcription (use NVIDIA NIM remote instead)
  - Hermes Agent (no ARM64 Linux release)
  - Muse Code (no Android/Termux support)
  - Browser automation (no embeddable Chromium in Termux)
NOTES

    print_success
}

parse_args() {
    while [ "$#" -gt 0 ]; do
        case "$1" in
            --voice-local)
                voice_local=1
                ;;
            --torch-backend)
                shift
                [ "$#" -gt 0 ] || fail "--torch-backend requires a value."
                torch_backend=$1
                [ -n "$torch_backend" ] || fail "--torch-backend requires a non-empty value."
                ;;
            --torch-backend=*)
                torch_backend=${1#*=}
                [ -n "$torch_backend" ] || fail "--torch-backend requires a non-empty value."
                ;;
            --rtk)
                enable_rtk=1
                ;;
            --latest-release)
                latest_release=1
                ;;
            --update-only)
                update_only=1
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
    if [ -n "$torch_backend" ] && [ "$voice_local" -ne 1 ]; then
        fail "--torch-backend requires --voice-local."
    fi
    if [ "$TERMUX" -eq 1 ] && [ "$voice_local" -eq 1 ]; then
        fail "--voice-local is not supported on Android/Termux (no local Whisper support). Use NVIDIA NIM remote transcription instead."
    fi
    if [ "$TERMUX" -eq 1 ] && [ -n "$torch_backend" ]; then
        fail "--torch-backend is not supported on Android/Termux."
    fi
}

latest_release_tag() {
    # The releases feed lists published releases newest-first, but that order is by
    # publish date, so sort by version to keep v1.0.10 ahead of v1.0.9. Portable
    # sort: -V is not available on the BSD userland that macOS ships.
    printf 'Downloading %s\n' "$REPO_RELEASES_FEED_URL"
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
    pinned=$(cat "$LUICODE_RELEASE_PIN_FILE" 2>/dev/null || true)
    [ -n "$pinned" ] || return 0
    printf 'warning: this installation is pinned to release %s.\n' "$pinned" >&2
    printf "luicode-update installs from the main branch, so you will move back to main.\n" >&2
}

record_release_pin() {
    [ -n "${HOME:-}" ] || return 0
    if [ -z "$LUICODE_RELEASE_TAG" ]; then
        if [ "$dry_run" -eq 1 ]; then
            print_command "rm -f $LUICODE_RELEASE_PIN_FILE"
        else
            rm -f "$LUICODE_RELEASE_PIN_FILE"
        fi
        return 0
    fi
    if [ "$dry_run" -eq 1 ]; then
        print_command mkdir -p "$LUICODE_CONFIG_DIR"
        print_command "record $LUICODE_RELEASE_TAG in $LUICODE_RELEASE_PIN_FILE"
        return 0
    fi
    mkdir -p "$LUICODE_CONFIG_DIR"
    printf '%s\n' "$LUICODE_RELEASE_TAG" > "$LUICODE_RELEASE_PIN_FILE"
    printf 'Recorded release pin %s in %s\n' "$LUICODE_RELEASE_TAG" "$LUICODE_RELEASE_PIN_FILE"
}

package_spec() {
    # NVIDIA NIM voice ships in the standard install, so only the local Whisper
    # extra is selectable. The spec points at a GitHub archive rather than PyPI so
    # the install works on platforms with no trusted-publishing support, including
    # Android/Termux. A release upgrade swaps the branch archive for a tag archive.
    # On Android/Termux, local Whisper is not supported.
    archive_url=$REPO_ARCHIVE_URL
    if [ "$latest_release" -eq 1 ] || [ "$update_only" -eq 1 ]; then
        archive_url="https://github.com/$REPO_SLUG/archive/refs/tags/$LUICODE_RELEASE_TAG.zip"
    fi
    if [ "$voice_local" -eq 1 ] && [ "$TERMUX" -eq 0 ]; then
        printf 'luicode[voice_local] @ %s' "$archive_url"
    else
        printf 'luicode @ %s' "$archive_url"
    fi
    # Warn about main-tracking reproducibility
    if [ "$latest_release" -eq 0 ] && [ "$update_only" -eq 0 ] && [ "$dry_run" -eq 0 ]; then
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
            if [ -n "$torch_backend" ]; then
                print_command uv tool install --force --python 3.14 --torch-backend "$torch_backend" luicode "$spec"
            else
                print_command uv tool install --force --python 3.14 luicode "$spec"
            fi
            return 0
        fi
        run pkg install python nodejs
        run uv tool install --force --python 3.14 luicode "$spec"
        return 0
    fi

    if [ -n "$torch_backend" ]; then
        printf 'Downloading luicode from %s\n' "$archive_url"
        run uv tool install --force --python 3.14 --torch-backend "$torch_backend" luicode "$spec"
    else
        printf 'Downloading luicode from %s\n' "$archive_url"
        run uv tool install --force --python 3.14 luicode "$spec"
    fi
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
    executable_path="$executable_dir/luicode-desktop"
    resources_dir="$contents_dir/Resources"
    icon_path="$resources_dir/AppIcon.icns"
    desktop_dir="$HOME/Desktop"
    desktop_link="$desktop_dir/luicode.app"

    if [ -e "$app_dir" ] || [ -L "$app_dir" ]; then
        macos_app_is_luicode_owned "$app_dir" ||
            fail "An app not managed by luicode already exists at $app_dir. Move it, then rerun the installer."
    fi

    if [ "$dry_run" -eq 1 ]; then
        print_command mkdir -p "$executable_dir" "$resources_dir" "$desktop_dir"
        print_command luicode-desktop --export-icon "$icon_path"
        printf '+ write %s, %s, and %s\n' "$owner_file" "$contents_dir/Info.plist" "$executable_path"
        print_command ln -s "$app_dir" "$desktop_link"
        return 0
    fi

    mkdir -p "$executable_dir" "$resources_dir" "$desktop_dir"
    run "$tool_bin/luicode-desktop" --export-icon "$icon_path"
    [ -f "$icon_path" ] || fail "luicode did not export its macOS app icon to $icon_path."
    printf '%s\n' "$LUICODE_MACOS_BUNDLE_ID" > "$owner_file"
    cat > "$contents_dir/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleDisplayName</key>
    <string>luicode</string>
    <key>CFBundleExecutable</key>
    <string>luicode-desktop</string>
    <key>CFBundleIdentifier</key>
    <string>com.luicode.desktop</string>
    <key>CFBundleIconFile</key>
    <string>AppIcon</string>
    <key>CFBundleName</key>
    <string>luicode</string>
    <key>CFBundlePackageType</key>
    <string>APPL</string>
    <key>LSMultipleInstancesProhibited</key>
    <true/>
    <key>LSUIElement</key>
    <true/>
</dict>
</plist>
PLIST
    desktop_command=$(shell_quote "$tool_bin/luicode-desktop")
    {
        printf '%s\n' '#!/bin/sh'
        printf 'exec %s\n' "$desktop_command"
    } > "$executable_path"
    chmod +x "$executable_path"

    if [ -L "$desktop_link" ]; then
        if [ "$(readlink "$desktop_link")" = "$app_dir" ]; then
            rm -f "$desktop_link"
        else
            printf 'A non-LUICODE link already exists at %s; leaving it unchanged.\n' "$desktop_link"
            return 0
        fi
    elif [ -e "$desktop_link" ]; then
        printf 'A non-LUICODE item already exists at %s; leaving it unchanged.\n' "$desktop_link"
        return 0
    fi
    ln -s "$app_dir" "$desktop_link"
}

parse_args "$@"
validate_args

# Preserve the user's winning command before adding installer search paths.
original_opencode_path=$(command -v opencode || true)
add_known_bin_directories

if [ "$update_only" -eq 1 ] || [ "$latest_release" -eq 1 ]; then
    require_command curl
    resolve_latest_release
    # After add_known_bin_directories so the installed luicode-server answers.
    stop_if_already_on_latest_release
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

# npm availability alone must not force Cline on: the detection report now
# distinguishes a genuinely absent agent from a broken launcher already on PATH.
if command -v cline >/dev/null 2>&1 || command -v npm >/dev/null 2>&1; then
    install_cline=1
fi
if [ "$TERMUX" -eq 0 ] && ! command -v hermes >/dev/null 2>&1 && ! hermes_platform_is_supported; then
    install_hermes=0
fi
step "Checking for running luicode processes"
assert_no_luicode_processes_running

if ! installer_is_interactive && ! command -v dsh >/dev/null 2>&1; then
    if [ "$dry_run" -eq 1 ] && command -v node >/dev/null 2>&1 && command -v npm >/dev/null 2>&1; then
        install_dsh=1
    elif ! dsh_toolchain_is_supported; then
        install_dsh=0
    fi
fi

if [ "$update_only" -eq 0 ] && installer_is_interactive; then
    step "Choosing coding agents"
    choose_coding_agents /dev/tty /dev/tty
fi

step "Checking installation prerequisites"
require_command curl
if [ "$install_claude" -eq 1 ] || [ "$install_opencode" -eq 1 ] || [ "$install_hermes" -eq 1 ] || [ "$install_grok" -eq 1 ] || [ "$install_muse" -eq 1 ]; then
    require_command bash
fi
require_command sh
require_command mktemp
if [ "$enable_rtk" -eq 1 ] && ! command -v rtk >/dev/null 2>&1; then
    require_command tar
    if [ "$dry_run" -eq 0 ] &&
        ! command -v sha256sum >/dev/null 2>&1 &&
        ! command -v shasum >/dev/null 2>&1; then
        fail "RTK installation requires sha256sum or shasum for checksum verification."
    fi
fi

step "Ensuring uv $MIN_UV_VERSION or newer is installed"
ensure_uv

if [ "$update_only" -eq 0 ]; then
    ensure_selected_coding_agents
    configure_rtk_for_selected_agents
fi

step "Installing or updating luicode"
install_luicode

step "Configuring PATH and verifying luicode"
configure_and_verify_luicode

# Recorded only after verification passed, so a failed upgrade leaves no pin.
record_release_pin

if [ "$(uname -s)" = "Darwin" ]; then
    step "Installing the luicode desktop launcher"
    install_macos_desktop_app
fi

if [ "$dry_run" -eq 1 ]; then
    printf '\nDry run complete. No changes were made.\n'
else
    if [ "$(uname -s)" = "Darwin" ]; then
        printf '\nluicode is installed and verified. Open luicode from Applications or the desktop to run it in the background.\n'
        printf 'For terminal use, start the proxy with: luicode-server\n'
    elif [ "$TERMUX" -eq 1 ]; then
        printf '\nluicode is installed and verified. Start the proxy with: luicode-server\n'
        printf '\nAndroid/Termux notes:\n'
        printf '  - Run "termux-wake-lock" to prevent Android from killing the server when backgrounded.\n'
        printf '  - Disable battery optimization for Termux (Settings > Apps > Termux > Battery > Unrestricted).\n'
        printf '  - For auto-start on boot, install Termux:Boot and add "luicode-server" to ~/.termux/boot/.\n'
        printf '  - For a persistent notification, install Termux:API and use "termux-notification".\n'
        printf '  - Open the Admin UI with: termux-open-url http://127.0.0.1:<port>\n'
        printf '  - To access from another device on LAN, bind to 0.0.0.0 and enable Proxy Authentication.\n'
    else
        printf '\nluicode is installed and verified. Start the proxy with: luicode-server\n'
    fi
    if [ "$install_claude" -eq 1 ]; then
        printf 'Run Claude Code with: luicode-claude\n'
    fi
    if [ "$install_codex" -eq 1 ]; then
        printf 'Run Codex with: luicode-codex\n'
    fi
    if [ "$pi_available" -eq 1 ]; then
        printf 'Run Pi with: luicode-pi\n'
    fi
    if [ "$install_opencode" -eq 1 ]; then
        printf 'Run OpenCode with: luicode-opencode\n'
    fi
    if [ "$install_cline" -eq 1 ]; then
        printf 'Run Cline with: luicode-cline\n'
    else
        printf 'The luicode-cline wrapper is ready after you install Cline CLI.\n'
    fi
    if [ "$install_hermes" -eq 1 ]; then
        printf 'Run Hermes Agent with: luicode-hermes\n'
    else
        printf 'The luicode-hermes wrapper is ready after you install Hermes Agent.\n'
    fi
    if [ "$install_dsh" -eq 1 ]; then
        printf 'Run DeepSeek Harness with: luicode-dsh\n'
    else
        printf 'The luicode-dsh wrapper is ready after you install DeepSeek Harness %s.\n' "$DSH_VERSION"
    fi
    if [ "$install_grok" -eq 1 ]; then
        printf 'Run Grok Build with: luicode-grok\n'
    else
        printf 'The luicode-grok wrapper is ready after you install Grok Build.\n'
    fi
    if [ "$install_muse" -eq 1 ]; then
        printf 'Run Muse Code with: luicode-muse\n'
    else
        printf 'The luicode-muse wrapper is ready after you install Muse Code.\n'
    fi
    if [ "$install_aider" -eq 1 ]; then
        printf 'Run Aider with: luicode-aider\n'
    else
        printf 'The luicode-aider wrapper is ready after you install Aider.\n'
    fi
    if [ "$install_jcode" -eq 1 ]; then
        printf 'Run jcode with: luicode-jcode\n'
    else
        printf 'The luicode-jcode wrapper is ready after you install jcode.\n'
    fi
fi
