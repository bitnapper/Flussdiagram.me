"""Read the build counters for notify-job.sh without retaining river records."""
import sys

import ijson


_FIELDS = {
    'summary': {'rendered_rivers', 'reused_rivers', 'newly_rendered_rivers',
                'failed_rivers', 'requested_rivers', 'deferred_rivers', 'review_required_rivers'},
    'cache': {'reused'},
    'cleanup': {'removed', 'freed_bytes'},
    'slowest_phase': {'name', 'seconds'},
}


def _skip(events, start):
    # The parser checks nesting. Only containers of the same kind can
    # produce the closing event we are looking for.
    end = 'end_map' if start == 'start_map' else 'end_array'
    depth = 1
    for event, _ in events:
        if event == end:
            depth -= 1
            if not depth:
                return
        elif event == start:
            depth += 1
    raise ValueError('Unvollständiger Build-Report')


def _fields(events, wanted):
    result = {}
    for event, key in events:
        if event == 'end_map':
            return result
        kind, value = next(events)
        if key in wanted:
            if kind == 'start_map' and isinstance(wanted, dict):
                result[key] = _fields(events, wanted[key])
            elif kind in ('start_map', 'start_array'):
                raise ValueError(f'Ungültiges Feld im Build-Report: {key}')
            else:
                result[key] = value
        elif kind in ('start_map', 'start_array'):
            _skip(events, kind)
    raise ValueError('Unvollständiger Build-Report')


def _read_report(stream, *, use_float):
    # Small blocks limit the number of short-lived event tuples per batch.
    events = ijson.basic_parse(stream, buf_size=4096, use_float=use_float)
    if next(events)[0] != 'start_map':
        raise ValueError('Ungültiger Build-Report')
    report = _fields(events, _FIELDS)
    # Consume EOF so malformed data after the summary still fails the job.
    if next(events, None) is not None:
        raise ValueError('Zusätzliche Daten im Build-Report')
    return report


def read_report(stream):
    try:
        return _read_report(stream, use_float=True)
    except (ijson.JSONError, OverflowError) as exc:
        # Some backends also limit integers to 64 bits in float mode.
        if not isinstance(exc, OverflowError) and 'overflow' not in str(exc).lower():
            raise
        stream.seek(0)
        return _read_report(stream, use_float=False)


def print_summary(report):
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
        print(f"Langsamste Phase: {phase['name']} ({float(phase['seconds']):.1f} s)")
    print(summary["failed_rivers"])


if __name__ == '__main__':
    with open(sys.argv[1], 'rb') as stream:
        print_summary(read_report(stream))
