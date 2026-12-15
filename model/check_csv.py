"""Read CSI captures from FallDetection with either 5 or 6 CSV columns.

Accepted schema:
  timestamp,node_id,mac,len,buf                  (legacy)
  timestamp,csi_seq,node_id,mac,len,buf          (new)

This tool does not modify the source CSV. It does NOT fabricate missing
CSI sequence numbers. Its time statistics assume timestamp is RX microseconds;
verify that convention for older files before model inference.
"""
import argparse
import csv
import json
import statistics
from collections import defaultdict

FIELDS_NEW = ['timestamp', 'csi_seq', 'node_id', 'mac', 'len', 'buf']
FIELDS_OLD = ['timestamp', 'node_id', 'mac', 'len', 'buf']


def read_csv(path):
    groups = defaultdict(list)
    with open(path, encoding='utf-8-sig', newline='') as f:
        reader = csv.DictReader(f)
        if reader.fieldnames not in (FIELDS_OLD, FIELDS_NEW):
            raise ValueError(
                f'Unexpected CSV header: {reader.fieldnames!r}; '
                f'expected either {FIELDS_OLD!r} or {FIELDS_NEW!r}'
            )
        has_seq = reader.fieldnames == FIELDS_NEW
        for number, record in enumerate(reader, 2):
            try:
                node = int(record['node_id'])
                timestamp = int(record['timestamp'])
                seq = int(record['csi_seq']) if has_seq else None
                size = int(record['len'])
                buf = json.loads(record['buf'])
                mac = record['mac'].strip().upper()
                if node not in (1, 2) or timestamp < 0:
                    raise ValueError('invalid node or timestamp')
                if seq is not None and not (0 <= seq < 2**32):
                    raise ValueError('invalid csi_seq')
                if size != 128 or not isinstance(buf, list) or len(buf) != 128:
                    raise ValueError('expected 128 signed CSI I/Q values')
                if any(type(value) is not int or not -128 <= value <= 127 for value in buf):
                    raise ValueError('invalid signed I/Q value')
                if not mac:
                    raise ValueError('missing MAC')
                groups[node].append((timestamp, seq, mac, buf))
            except (ValueError, TypeError, KeyError, AttributeError) as exc:
                raise ValueError(f'CSV line {number}: {exc}') from exc
    if not groups:
        raise ValueError('No CSI rows')
    return dict(groups)


def report(rows):
    timestamps = [row[0] for row in rows]
    seq = [row[1] for row in rows]
    dt = [(right-left)/1e6 for left, right in zip(timestamps, timestamps[1:])]
    span = (timestamps[-1] - timestamps[0])/1e6
    rate = (len(rows)-1)/span if span > 0 else None
    return {
        'rows': len(rows),
        'span_s': round(span, 4),
        'estimated_hz': round(rate, 3) if rate is not None else None,
        'non_increasing_timestamps': sum(delta <= 0 for delta in dt),
        'max_gap_s': round(max(dt), 4) if dt else None,
        'median_gap_s': round(statistics.median(dt), 4) if dt else None,
        'sequence_discontinuities': (
            sum((right-left) % 2**32 != 1 for left, right in zip(seq, seq[1:]))
            if all(value is not None for value in seq) else None
        ),
        'has_csi_seq': all(value is not None for value in seq),
        'macs': sorted({row[2] for row in rows}),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('csv')
    args = parser.parse_args()
    groups = read_csv(args.csv)
    for node, rows in sorted(groups.items()):
        print(f'RX{node}: ' + json.dumps(report(rows), ensure_ascii=False))
    if any(row[1] is None for rows in groups.values() for row in rows):
        print('NOTE: Legacy CSV does not contain csi_seq; continuity cannot be checked by sequence.')
    print('NOTE: Time statistics assume RX timestamps are in microseconds; verify for legacy CSV.')
    print('NOTE: No per-row invalid-first-word metadata. CSV inspection does not validate fall-detection accuracy.')


if __name__ == '__main__':
    main()
