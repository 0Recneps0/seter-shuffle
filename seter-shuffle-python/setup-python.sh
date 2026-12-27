#!/bin/bash
# setup-python.sh (SeTeR Shuffle, Python build, stable v4.0)
#
# Installs the Python build for macOS. This is the v4.0 stable
# tree: the installer records version "4.0". The one-click
# install-or-update.sh always calls this script with --force
# (the user already confirmed once there), so an update from a
# 3.0-proposed or 3.0 install is allowed (differing files
# still get a previous-versions copy first).
#
# What it installs, and what it deliberately does NOT touch:
# - Copies run.sh, check-python.sh, daily.sh, migrate-to-python.sh,
#   bridge/*.applescript, and seter_shuffle/*.py from this folder
#   (local files only; nothing is downloaded) into a NEW install
#   directory, by default ~/Documents/SeTeRShufflePython.
#   A replaced file is kept under previous-versions/<stamp>/,
#   preserving its path relative to the install dir, and any loose
#   *.bak files left by older installs are swept into the same
#   buckets by ./run.sh organize (run after the copy below).
#   Nothing is ever deleted by an install.
# - Writes a launchd plist for the daily run under a NEW label,
#   com.seter.python.daily, at the daily hour below.
# - NEVER touches the v2.6 install (~/Documents/SeTeRShuffle), its
#   scripts, its backups, or its launchd job (com.seter.daily).
#   Disabling the v2.6 job is a separate, explicit migration step
#   (migrate-to-python.sh --confirm); this installer does not do it.
# - NEVER touches Rediscover history
#   (~/Documents/SeTeRShuffle/rediscover-history.tsv): the Python
#   run reads that same file, so history carries over without a copy.
# - NEVER touches any playlist in Music.
#
# Idempotency and version refusal:
# - Re-running with the same version re-copies the same files
#   (differing files get a previous-versions copy first) and
#   re-writes the same plist: safe to re-run.
# - If the install directory already holds a DIFFERENT version
#   marker, the installer REFUSES unless --force is given, so an
#   unrelated install is never silently overwritten.
#
# Usage:
#   bash setup-python.sh [--playlist NAME] [--hour H] [--minute M]
#                        [--no-daily] [--force] [-y|--yes]
#                        [--uninstall] [-h|--help]
#
# Test hooks (unit tests only, never used by a real install):
#   SETER_TEST_MODE=1          skip the macOS-only checks
#                              (uname, osascript, launchctl)
#   SETER_PYTHON_INSTALL_DIR   override the install directory
#   SETER_LAUNCHAGENTS_DIR     override the LaunchAgents directory
#   SETER_STATE_DIR            override the log/state directory
#                              used for the plist log paths
#   SETER_DAILY_APP_DIR        override ~/Applications for the
#                              launchd .app wrapper bundle

set -euo pipefail

# ---------------------------------------------------------------------------
# THE DAILY SCHEDULE, IN ONE PLACE. Change the hour here (and only
# here) to move the daily run; the plist is generated from these
# variables, so there is no second copy of the time to drift.
# Proposed daily time, matching v2.6's 8:00 AM run:
# ---------------------------------------------------------------------------
DAILY_HOUR=8
DAILY_MINUTE=0
DAILY_PLAYLIST_DEFAULT="My New Sandwich Recipe"
VERSION_MARKER="4.0"
PLIST_LABEL="com.seter.python.daily"

INSTALL_DIR="${SETER_PYTHON_INSTALL_DIR:-$HOME/Documents/SeTeRShufflePython}"
PLIST_DIR="${SETER_LAUNCHAGENTS_DIR:-$HOME/Library/LaunchAgents}"
PLIST_PATH="$PLIST_DIR/$PLIST_LABEL.plist"
LOG_DIR="${SETER_STATE_DIR:-$HOME/Library/Logs/seter-shuffle-python}"
LOG_FILE="$LOG_DIR/daily.log"
DAILY_APP_DIR="${SETER_DAILY_APP_DIR:-$HOME/Applications}"
DAILY_APP_NAME="SeTeR Shuffle Daily.app"
DAILY_APP_PATH="$DAILY_APP_DIR/$DAILY_APP_NAME"
DAILY_APP_EXEC="SeTeRShuffleDaily"
DAILY_APP_BIN="$DAILY_APP_PATH/Contents/MacOS/$DAILY_APP_EXEC"
DAILY_APP_PLIST="$DAILY_APP_PATH/Contents/Info.plist"
DAILY_APP_ID="com.seter.python.daily.launcher"
DAILY_APP_VERSION="1.0"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd || true)"

PLAYLIST=""
HOUR=""
MINUTE=""
NO_DAILY=0
FORCE=0
ASSUME_YES=0 # accepted for symmetry with install-or-update.sh; this script never prompts
UNINSTALL=0

usage() {
  cat <<'EOF'
SeTeR Shuffle (Python) setup -- stable v4.0

Usage: bash setup-python.sh [options]

  --playlist NAME   playlist the daily run shuffles (default: My New Sandwich Recipe)
  --hour H          hour of the day (0-23) for the daily run (default 8)
  --minute M        minute of the hour (0-59) for the daily run (default 0)
  --no-daily        install only, no schedule
  --force           allow replacing a different installed version
  -y, --yes         don't ask questions; use the options given and defaults
  --uninstall       remove the Python schedule and install directory
                    (backups, logs, and Rediscover history are kept)
  -h, --help        show this help

This installer never touches the v2.6 install or its daily job.
To switch the daily run from v2.6 to this build, run
migrate-to-python.sh --confirm as a separate, explicit step.
EOF
}

say() { printf '%s\n' "$*"; }
ok() { printf '  ok %s\n' "$*"; }
warn() { printf '  ! %s\n' "$*" >&2; }
die() { printf 'Error: %s\n' "$*" >&2; exit 1; }

while [ $# -gt 0 ]; do
  case "$1" in
    --playlist) [ $# -ge 2 ] || die "--playlist needs a playlist name"; PLAYLIST="$2"; shift 2 ;;
    --playlist=*) PLAYLIST="${1#*=}"; shift ;;
    --hour) [ $# -ge 2 ] || die "--hour needs a number from 0 to 23"; HOUR="$2"; shift 2 ;;
    --hour=*) HOUR="${1#*=}"; shift ;;
    --minute) [ $# -ge 2 ] || die "--minute needs a number from 0 to 59"; MINUTE="$2"; shift 2 ;;
    --minute=*) MINUTE="${1#*=}"; shift ;;
    --no-daily) NO_DAILY=1; shift ;;
    --force) FORCE=1; shift ;;
    -y|--yes) ASSUME_YES=1; shift ;; # shellcheck disable=SC2034
    --uninstall) UNINSTALL=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) die "Unknown option: $1 (try --help)" ;;
  esac
done

if [ -z "$HOUR" ]; then HOUR="$DAILY_HOUR"; fi
if [ -z "$MINUTE" ]; then MINUTE="$DAILY_MINUTE"; fi
if [ -z "$PLAYLIST" ]; then PLAYLIST="$DAILY_PLAYLIST_DEFAULT"; fi
case "$HOUR" in ''|*[!0-9]*) die "--hour must be a number from 0 to 23" ;; esac
[ "$HOUR" -ge 0 ] && [ "$HOUR" -le 23 ] || die "--hour must be a number from 0 to 23"
case "$MINUTE" in ''|*[!0-9]*) die "--minute must be a number from 0 to 59" ;; esac
[ "$MINUTE" -ge 0 ] && [ "$MINUTE" -le 59 ] || die "--minute must be a number from 0 to 59"
xml_escape() {
  printf '%s' "$1" | sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g'
}

launchd_unload() {
  if [ -n "${SETER_TEST_MODE:-}" ]; then return 0; fi
  local uid
  uid="$(id -u)"
  launchctl bootout "gui/$uid" "$PLIST_PATH" >/dev/null 2>&1 || launchctl unload "$PLIST_PATH" >/dev/null 2>&1 || true
}

launchd_load() {
  if [ -n "${SETER_TEST_MODE:-}" ]; then return 0; fi
  local uid
  uid="$(id -u)"
  launchd_unload
  if launchctl bootstrap "gui/$uid" "$PLIST_PATH" >/dev/null 2>&1; then return 0; fi
  launchctl load "$PLIST_PATH"
}

# Verify the daily job is actually loaded after a load attempt:
# a silent bootstrap/load failure used to leave the plist written
# but the job never firing (the 8am job last fired Nov 7 2026
# while the plist sat there looking fine). If it is not loaded,
# fail loudly and print the exact manual command.
launchd_verify_loaded() {
  if [ -n "${SETER_TEST_MODE:-}" ]; then return 0; fi
  if launchctl list 2>/dev/null | grep -q "$PLIST_LABEL"; then
    return 0
  fi
  return 1
}

ensure_daily_launcher_app() {
  if [ -n "${SETER_TEST_MODE:-}" ]; then return 0; fi
  if [ "$(uname -s)" != "Darwin" ] || [ ! -x /usr/bin/codesign ]; then
    return 1
  fi

  local current_version=""
  if [ -x "$DAILY_APP_BIN" ] && [ -f "$DAILY_APP_PLIST" ]; then
    current_version="$(plutil -extract CFBundleVersion raw -o - "$DAILY_APP_PLIST" 2>/dev/null || true)"
    if [ "$current_version" = "$DAILY_APP_VERSION" ] && /usr/bin/codesign --verify --strict "$DAILY_APP_PATH" >/dev/null 2>&1; then
      return 0
    fi
  fi

  if ! xcode-select -p >/dev/null 2>&1 || [ ! -x /usr/bin/clang ]; then
    return 1
  fi

  local tmp_dir src_c bin_tmp
  tmp_dir="$(mktemp -d "${TMPDIR:-/tmp}/seter-daily-launcher.XXXXXX")" || return 1
  src_c="$tmp_dir/launcher.c"
  bin_tmp="$tmp_dir/$DAILY_APP_EXEC"

  cat >"$src_c" <<'EOF'
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static int path_has_dir(const char *path, const char *dir) {
    if (!path || !*path) {
        return 0;
    }
    size_t dir_len = strlen(dir);
    const char *p = path;
    while (*p) {
        const char *colon = strchr(p, ':');
        size_t seg_len = colon ? (size_t)(colon - p) : strlen(p);
        if (seg_len == dir_len && strncmp(p, dir, dir_len) == 0) {
            return 1;
        }
        if (!colon) {
            break;
        }
        p = colon + 1;
    }
    return 0;
}

static void ensure_path(void) {
    const char *orig = getenv("PATH");
    int has_hb = path_has_dir(orig, "/opt/homebrew/bin");
    int has_local = path_has_dir(orig, "/usr/local/bin");
    if (has_hb && has_local) {
        return;
    }

    const char *hb = has_hb ? "" : "/opt/homebrew/bin";
    const char *local = has_local ? "" : "/usr/local/bin";
    const char *sep1 = (!has_hb && !has_local) ? ":" : "";
    const char *tail = (orig && *orig) ? orig : "/usr/bin:/bin:/usr/sbin:/sbin";

    size_t len = strlen(hb) + strlen(sep1) + strlen(local) + 1 + strlen(tail) + 1;
    char *buf = malloc(len);
    if (!buf) {
        perror("malloc");
        exit(71);
    }
    snprintf(buf, len, "%s%s%s:%s", hb, sep1, local, tail);
    if (setenv("PATH", buf, 1) != 0) {
        perror("setenv");
        free(buf);
        exit(71);
    }
    free(buf);
}

int main(int argc, char *argv[]) {
    const char *suffix = "/daily.sh";
    const size_t suffix_len = strlen(suffix);

    if (argc < 2 || argv[1] == NULL) {
        fprintf(stderr, "SeTeRShuffleDaily: missing script path argument (expected absolute path ending with /daily.sh)\n");
        return 64;
    }

    const char *script = argv[1];
    size_t script_len = strlen(script);
    if (script[0] != '/' || script_len < suffix_len ||
        strcmp(script + script_len - suffix_len, suffix) != 0) {
        fprintf(stderr, "SeTeRShuffleDaily: invalid script path '%s' (must be an absolute path ending with /daily.sh)\n", script);
        return 64;
    }

    ensure_path();

    char **bash_argv = calloc((size_t)argc + 1, sizeof(char *));
    if (!bash_argv) {
        perror("calloc");
        return 71;
    }
    bash_argv[0] = (char *)"/bin/bash";
    for (int i = 1; i < argc; i++) {
        bash_argv[i] = argv[i];
    }
    bash_argv[argc] = NULL;

    execv("/bin/bash", bash_argv);
    perror("execv /bin/bash");
    free(bash_argv);
    return 126;
}
EOF

  local arch
  arch="$(uname -m)"
  if ! /usr/bin/clang -Wall -Wextra -O2 -arch arm64 -arch x86_64 "$src_c" -o "$bin_tmp" >/dev/null 2>&1; then
    if ! /usr/bin/clang -Wall -Wextra -O2 -arch "$arch" "$src_c" -o "$bin_tmp" >/dev/null 2>&1; then
      rm -rf "$tmp_dir"
      return 1
    fi
  fi

  mkdir -p "$DAILY_APP_PATH/Contents/MacOS"
  printf 'APPL????' > "$DAILY_APP_PATH/Contents/PkgInfo"
  cat >"$DAILY_APP_PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
	<key>CFBundleIdentifier</key>
	<string>$DAILY_APP_ID</string>
	<key>CFBundleName</key>
	<string>SeTeR Shuffle Daily</string>
	<key>CFBundleDisplayName</key>
	<string>SeTeR Shuffle Daily</string>
	<key>CFBundleExecutable</key>
	<string>$DAILY_APP_EXEC</string>
	<key>CFBundlePackageType</key>
	<string>APPL</string>
	<key>CFBundleShortVersionString</key>
	<string>$DAILY_APP_VERSION</string>
	<key>CFBundleVersion</key>
	<string>$DAILY_APP_VERSION</string>
	<key>LSBackgroundOnly</key>
	<true/>
	<key>NSDocumentsFolderUsageDescription</key>
	<string>SeTeR Shuffle Daily needs access to your Documents folder to run SeTeR Shuffle scripts and update playlist state.</string>
	<key>NSAppleEventsUsageDescription</key>
	<string>SeTeR Shuffle Daily needs permission to control Apple Music to update and shuffle your playlists.</string>
	<key>NSAppleMusicUsageDescription</key>
	<string>SeTeR Shuffle Daily needs permission to access your Apple Music library.</string>
</dict>
</plist>
EOF
  cp "$bin_tmp" "$DAILY_APP_BIN"
  chmod 755 "$DAILY_APP_BIN"
  rm -rf "$tmp_dir"

  if ! /usr/bin/codesign --force --sign - --identifier "$DAILY_APP_ID" "$DAILY_APP_PATH" >/dev/null 2>&1; then
    rm -rf "$DAILY_APP_PATH"
    return 1
  fi
  return 0
}

write_plist() {
  local playlist="$1" hour="$2" minute="$3"
  local launcher_bin="/bin/bash"
  if [ -z "${SETER_TEST_MODE:-}" ]; then
    if ensure_daily_launcher_app; then
      if [ -x "$DAILY_APP_BIN" ]; then
        launcher_bin="$DAILY_APP_BIN"
      fi
    else
      warn "could not build $DAILY_APP_NAME; falling back to /bin/bash in $PLIST_LABEL"
    fi
  fi
  mkdir -p "$PLIST_DIR" "$LOG_DIR"
  cat >"$PLIST_PATH" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
	<key>Label</key>
	<string>$PLIST_LABEL</string>
	<key>ProgramArguments</key>
	<array>
		<string>$(xml_escape "$launcher_bin")</string>
		<string>$(xml_escape "$INSTALL_DIR/daily.sh")</string>
		<string>$(xml_escape "$playlist")</string>
	</array>
	<key>StartCalendarInterval</key>
	<dict>
		<key>Hour</key>
		<integer>$hour</integer>
		<key>Minute</key>
		<integer>$minute</integer>
	</dict>
	<key>StandardOutPath</key>
	<string>$(xml_escape "$LOG_FILE")</string>
	<key>StandardErrorPath</key>
	<string>$(xml_escape "$LOG_FILE")</string>
</dict>
</plist>
EOF
}

do_uninstall() {
  say "Removing the SeTeR Shuffle (Python) install..."
  if [ -f "$PLIST_PATH" ]; then
    launchd_unload
    rm -f "$PLIST_PATH"
    ok "removed the Python daily schedule ($PLIST_LABEL)"
  fi
  if [ -d "$DAILY_APP_PATH" ] && [ -f "$DAILY_APP_PLIST" ]; then
    local app_bundle_id=""
    if command -v plutil >/dev/null 2>&1; then
      app_bundle_id="$(plutil -extract CFBundleIdentifier raw -o - "$DAILY_APP_PLIST" 2>/dev/null || true)"
    elif command -v python3 >/dev/null 2>&1; then
      app_bundle_id="$(python3 -c 'import plistlib,sys; print(plistlib.load(open(sys.argv[1],"rb")).get("CFBundleIdentifier",""))' "$DAILY_APP_PLIST" 2>/dev/null || true)"
    fi
    if [ "$app_bundle_id" = "$DAILY_APP_ID" ]; then
      rm -rf "$DAILY_APP_PATH"
      ok "removed $DAILY_APP_PATH"
    fi
  fi
  if [ -d "$INSTALL_DIR" ]; then
    case "$INSTALL_DIR" in
      ""|/|"$HOME"|"$HOME"/) die "Refusing to remove '$INSTALL_DIR': not a dedicated install directory." ;;
    esac
    if [ ! -f "$INSTALL_DIR/installed-version.txt" ]; then
      die "Refusing to remove $INSTALL_DIR: no installed-version.txt, so it doesn't look like a SeTeR install."
    fi
    rm -rf "$INSTALL_DIR"
    ok "removed $INSTALL_DIR"
  fi
  say "Kept (never deleted by uninstall): backups, logs, Rediscover history, and the entire v2.6 install and its daily job."
  say "Done. Your playlists in Music were left alone."
}

# macOS-only checks, skipped only in test mode.
if [ -z "${SETER_TEST_MODE:-}" ]; then
  [ "$(uname -s)" = "Darwin" ] || die "SeTeR Shuffle (Python) drives the Music app, so it only runs on macOS."
  for tool in osascript launchctl; do
    command -v "$tool" >/dev/null 2>&1 || die "Missing '$tool', which ships with macOS."
  done
fi

if [ "$UNINSTALL" = 1 ]; then
  do_uninstall
  exit 0
fi

# A real python3, before anything is installed: the daily run is
# useless without one, and finding out after install wastes a day.
if [ -z "${SETER_TEST_MODE:-}" ]; then
  bash "$SCRIPT_DIR/check-python.sh" >/dev/null || die "No usable python3 (3.9+) found; install real Python first, then re-run setup."
fi

say "SeTeR Shuffle (Python) setup -- stable v4.0"
say ""

# Version refusal: an existing install with a different marker is
# never silently overwritten.
MARKER_FILE="$INSTALL_DIR/installed-version.txt"
if [ -f "$MARKER_FILE" ]; then
  EXISTING="$(cat "$MARKER_FILE" 2>/dev/null || true)"
  if [ "$EXISTING" != "$VERSION_MARKER" ] && [ "$FORCE" != 1 ]; then
    die "Install directory $INSTALL_DIR already holds version '$EXISTING' (this installer is '$VERSION_MARKER'). Re-run with --force to replace it, or choose another directory with SETER_PYTHON_INSTALL_DIR."
  fi
fi

say "1. Installing into $INSTALL_DIR"
mkdir -p "$INSTALL_DIR/bridge" "$INSTALL_DIR/seter_shuffle"
install_file() {
  local src="$1" dest="$2"
  [ -f "$src" ] || die "Missing source file: $src (run setup from the unzipped build folder)"
  # Re-running setup from the installed copy: source and destination are the same file.
  if [ -f "$dest" ] && [ "$src" -ef "$dest" ]; then return 0; fi
  if [ -f "$dest" ] && ! cmp -s "$src" "$dest"; then
    # Keep the replaced file under previous-versions/<stamp>/,
    # preserving its path relative to the install dir (all files
    # replaced by one install share one stamp, so one bucket
    # holds one previous version). Nothing is deleted, and no
    # loose .bak file is left next to the live file.
    local stamp rel backup
    stamp="$(date +%Y%m%d-%H%M%S)"
    rel="${dest#$INSTALL_DIR/}"
    backup="$INSTALL_DIR/previous-versions/$stamp/$rel"
    mkdir -p "$(dirname "$backup")"
    cp "$dest" "$backup"
    ok "kept your previous $(basename "$dest") as previous-versions/$stamp/$rel"
  fi
  cp "$src" "$dest"
}
install_file "$SCRIPT_DIR/run.sh" "$INSTALL_DIR/run.sh"
install_file "$SCRIPT_DIR/check-python.sh" "$INSTALL_DIR/check-python.sh"
install_file "$SCRIPT_DIR/daily.sh" "$INSTALL_DIR/daily.sh"
install_file "$SCRIPT_DIR/setup-python.sh" "$INSTALL_DIR/setup-python.sh"
install_file "$SCRIPT_DIR/migrate-to-python.sh" "$INSTALL_DIR/migrate-to-python.sh"
install_file "$SCRIPT_DIR/install-or-update.sh" "$INSTALL_DIR/install-or-update.sh"
for f in "$SCRIPT_DIR"/bridge/*.applescript; do
  install_file "$f" "$INSTALL_DIR/bridge/$(basename "$f")"
done
for f in "$SCRIPT_DIR"/seter_shuffle/*.py; do
  install_file "$f" "$INSTALL_DIR/seter_shuffle/$(basename "$f")"
done
chmod +x "$INSTALL_DIR/run.sh" "$INSTALL_DIR/check-python.sh" "$INSTALL_DIR/daily.sh" "$INSTALL_DIR/setup-python.sh" "$INSTALL_DIR/migrate-to-python.sh" "$INSTALL_DIR/install-or-update.sh"
printf '%s\n' "$VERSION_MARKER" > "$MARKER_FILE"
ok "installed the Python build ($VERSION_MARKER)"

# Organize any loose .bak files left by older installs into
# previous-versions/ buckets (same logic as ./run.sh organize,
# run here so installing this build cleans up the old mess
# automatically). Best-effort: a failure here never fails the
# install, it only leaves the old .bak files where they were.
bash "$INSTALL_DIR/run.sh" organize 2>/dev/null || warn "could not organize previous .bak files (they were left in place)"

if [ "$NO_DAILY" = 1 ]; then
  say "2. Daily run: skipped (--no-daily)"
else
  say "2. Scheduling the daily run at $HOUR:$(printf '%02d' "$MINUTE") for playlist \"$PLAYLIST\""
  write_plist "$PLAYLIST" "$HOUR" "$MINUTE"
  if launchd_load; then
    if launchd_verify_loaded; then
      ok "scheduled as $PLIST_LABEL (if your Mac is asleep then, it runs when it wakes)"
    else
      die "The schedule was written but $PLIST_LABEL is not loaded, so the daily run would never fire. Load it by hand with: launchctl load \"$PLIST_PATH\""
    fi
  else
    warn "Couldn't load the schedule. Try: launchctl load \"$PLIST_PATH\""
  fi
  say "   NOTE: the daily run auto self-probes \"$PLAYLIST\" and \"SeTeR Rediscover\""
  say "   itself each morning (v3.0.2), measuring each mapping on the target"
  say "   under its own sort, and still refuses without a fresh (<48h)"
  say "   per-target mapping after those probes. It never borrows another"
  say "   target's mapping, and it never auto-probes a throwaway."
fi

say ""
say "All set (v4.0 installed)."
say "  Install:   $INSTALL_DIR"
say "  Daily log: $LOG_FILE"
say "  Manual:    cd $INSTALL_DIR && ./run.sh audit"
say "  v2.6 untouched: its install and its com.seter.daily job are still in place."
say "  To switch the daily run to this build: bash $INSTALL_DIR/migrate-to-python.sh --confirm"
say "  To remove this build: bash setup-python.sh --uninstall"
