#!/usr/bin/env bash
# Notify about the actual exit status of a build or upload command.
set -u -o pipefail

usage() {
  echo "Usage: $0 --label NAME [--report BUILD_REPORT_JSON] [--pbf-summary] -- COMMAND [ARG ...]" >&2
  exit 2
}

label=
report=
pbf_summary=0
while (( $# )); do
  case "$1" in
    --label) (( $# >= 2 )) || usage; label=$2; shift 2 ;;
    --pbf-summary) pbf_summary=1; shift ;;
    --report) (( $# >= 2 )) || usage; report=$2; shift 2 ;;
    --) shift; break ;;
    *) usage ;;
  esac
done
[[ -n "$label" && $# -gt 0 ]] || usage

log_file=$(mktemp) || exit 1
start_marker=$(mktemp) || { rm -f "$log_file"; exit 1; }
trap 'rm -f "$log_file" "$start_marker"' EXIT
started=$SECONDS

progress_script="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../src/flussdiagramme" && pwd)/console_progress.py"
progress_flags=()
if [[ "$label" == Upload ]]; then
  progress_flags+=(--upload)
fi
for argument in "$@"; do
  if [[ "$argument" == -v || "$argument" == --verbose ]]; then
    progress_flags+=(--verbose)
  fi
done
if (( pbf_summary )) && [[ ${FLUSSDIAGRAMME_PBF_COMPACT:-0} == 1 ]]; then
  progress_flags+=(--compact-pbf)
fi
FLUSSDIAGRAMME_PROGRESS_RELAY=1 "$@" 2>&1 | python3 "$progress_script" "$log_file" ${progress_flags[@]+"${progress_flags[@]}"}
status=${PIPESTATUS[0]}
elapsed=$((SECONDS - started))
report_summary=
render_errors=0

if (( status == 0 )) && [[ -n "$report" ]]; then
  # macOS Bash 3.2 compares only whole seconds with -nt.
  if [[ ! -f "$report" ]] || ! python3 -c '
import os, sys
raise SystemExit(os.stat(sys.argv[1]).st_mtime_ns <= os.stat(sys.argv[2]).st_mtime_ns)
' "$report" "$start_marker"; then
    status=1
    printf 'Fehler: Build-Report wurde nicht neu geschrieben: %s\n' "$report" | tee -a "$log_file" >&2
  else
    report_summary=$(python3 - "$report" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as stream:
    report = json.load(stream)
    summary = report["summary"]
reused = summary.get("reused_rivers", (report.get("cache") or {}).get("reused", 0))
new = summary.get("newly_rendered_rivers", summary["rendered_rivers"] - reused)
print(f"{new} neu gebaut, {reused} wiederverwendet, "
      f"{summary['failed_rivers']} Fehler, "
      f"{summary['requested_rivers']} verarbeitet")
if summary.get("deferred_rivers") or summary.get("review_required_rivers"):
    print(f"{summary.get('deferred_rivers', 0)} zurückgestellt, "
          f"{summary.get('review_required_rivers', 0)} erneut prüfen")
cleanup = report.get("cleanup")
if cleanup:
    print(f"Fluss-Cache: {cleanup['removed']} Verzeichnisse entfernt, "
          f"{cleanup['freed_bytes'] / 1024:.1f} KiB freigegeben")
phase = report.get("slowest_phase")
if phase:
    print(f"Langsamste Phase: {phase['name']} ({phase['seconds']:.1f} s)")
print(summary["failed_rivers"])
PY
    ) || status=1
    if (( status == 0 )); then
      render_errors=${report_summary##*$'\n'}
      report_summary=${report_summary%$'\n'*}
    else
      printf 'Fehler: Build-Report lässt sich nicht auswerten: %s\n' "$report" | tee -a "$log_file" >&2
    fi
  fi
fi

if (( pbf_summary )); then
  report_summary=$(python3 - "$log_file" "$status" <<'PY'
import re
import sys

updated, unchanged = [], []
error = None
# Universal newline reading also splits curl's carriage-return progress.
with open(sys.argv[1], encoding="utf-8", errors="replace") as stream:
    for line in stream:
        line = line.strip()
        if line.startswith("Aktualisiert: "):
            updated.append(line.removeprefix("Aktualisiert: "))
        elif line.startswith("Unverändert: "):
            unchanged.append(line.removeprefix("Unverändert: "))
        elif line.startswith("Fehler:") or re.match(r"^curl: \(\d+\)", line):
            error = line[:400]
print(f"{len(updated)} aktualisiert, {len(unchanged)} unverändert.")
for label, names in (("Aktualisiert", updated), ("Unverändert", unchanged)):
    if names:
        suffix = f" (+{len(names) - 5} weitere)" if len(names) > 5 else ""
        print(f"{label}: {', '.join(names[:5])}{suffix}")
if sys.argv[2] != "0":
    print(error or "Update abgebrochen; Details in der Konsolenausgabe.")
PY
  )
fi

if (( pbf_summary )); then
  if (( status != 0 )); then
    title="$label fehlgeschlagen (Exit $status)"
  else
    title="$label erfolgreich"
  fi
  body="Laufzeit: ${elapsed} s. ${report_summary}"
elif (( status != 0 )); then
  title="$label fehlgeschlagen (Exit $status)"
  detail=$(tail -n 8 "$log_file")
  if (( ${#detail} > 1500 )); then
    detail=${detail: -1500}
  fi
  body="Laufzeit: ${elapsed} s. Letzte Ausgabe:"$'\n'"${detail}"
elif (( render_errors > 0 )); then
  title="$label mit $render_errors Gewässerfehlern"
  body="Laufzeit: ${elapsed} s. ${report_summary}. Details: ${report}"
else
  title="$label erfolgreich"
  detail=${report_summary:-$(tail -n 3 "$log_file")}
  body="Laufzeit: ${elapsed} s. ${detail}"
fi

# Keep notification bodies bounded even if a command prints a long traceback.
body=${body:0:1800}
# Apprise hides warnings by default; include them for failed-delivery diagnosis.
if apprise --verbose --title "$title" --body "$body"; then
  :
else
  notification_status=$?
  printf 'Warnung: Apprise-Benachrichtigung fehlgeschlagen (Exit %s); Auftragsstatus unverändert.\n' "$notification_status" >&2
fi
# Keep the actual result visible as the last line, including in the admin log.
if (( ! pbf_summary || status != 0 )) || [[ ${FLUSSDIAGRAMME_PBF_COMPACT:-0} != 1 ]]; then
  printf 'Abschluss: %s\n' "$title"
fi
exit "$status"
