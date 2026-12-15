"""Safe standalone v16 CSI replay inference for WiFi Fall Monitor.

Uses exact v16 pipeline from evaluate_v16_heldout.py. By default writes only
state/v16_preview.json. The --publish flag explicitly updates state/latest.json
for local REPLAY UI testing; it does not trigger continuous monitoring.

This is NOT a medical/safety-ready fall detection service.
"""
import argparse
import hashlib
import json
import os
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import torch

from evaluate_v16_heldout import (
    Upgraded_My_CNN_BiLSTM,
    make_v16_tensor,
    read_custom_csv_bytes,
    safe_checkpoint_load,
    tinh_xac_suat_nga,
)


def load_v16(weights, stats):
    if not weights.is_file():
        raise FileNotFoundError(f"Missing v16 checkpoint: {weights}")
    if not stats.is_file():
        raise FileNotFoundError(f"Missing v16 train stats: {stats}")
    with np.load(stats, allow_pickle=False) as z:
        required = {'train_means_3', 'train_stds_3', 'checkpoint_sha256', 'threshold'}
        if not required.issubset(z.files):
            raise ValueError(f"Stats file missing {required.difference(z.files)}")
        means = z['train_means_3'].astype(np.float32)
        stds = z['train_stds_3'].astype(np.float32)
        threshold = float(z['threshold'])
        expected_sha = str(z['checkpoint_sha256'].item())
        if 'zscore_clip_val' in z.files and abs(float(z['zscore_clip_val'])-8.0)>1e-6:
            raise ValueError('v16 preprocessing requires zscore_clip_val=8')
    if not np.isfinite(means).all() or not np.isfinite(stds).all() or (stds<=0).any():
        raise ValueError('Invalid means/stds')
    if not (0 < threshold < 1):
        raise ValueError('Invalid threshold')
    h = hashlib.sha256()
    with weights.open('rb') as f:
        for b in iter(lambda: f.read(1024*1024), b''):
            h.update(b)
    if h.hexdigest() != expected_sha:
        raise ValueError('Checkpoint/stats SHA256 mismatch: wrong version pair')
    ckpt = safe_checkpoint_load(weights)
    if not {'model_seed42', 'model_seed102', 'config'}.issubset(ckpt):
        raise ValueError('Checkpoint missing ensemble/config')
    cfg = ckpt['config']
    kwargs = {k: cfg[k] for k in ('num_cnn_layers', 'kernel_sizes', 'base_filters', 'lstm_hidden', 'dropout_rate')}
    models = []
    for key in ('model_seed42', 'model_seed102'):
        m = Upgraded_My_CNN_BiLSTM(in_channels=141, **kwargs)
        m.load_state_dict(ckpt[key], strict=True)
        m.eval()
        models.append(m)
    return models, means, stds, threshold, expected_sha


def load_raw(args):
    if args.csv:
        path = Path(args.csv)
        raw = path.read_bytes()
        if len(raw) > 20*1024*1024:
            raise ValueError('CSV over 20 MiB; refusing')
        return raw, path.name, str(path)
    path = Path(args.zip)
    with zipfile.ZipFile(path) as archive:
        if args.member not in archive.namelist():
            raise FileNotFoundError(f'{args.member!r} not found in {path}')
        info = archive.getinfo(args.member)
        if info.file_size > 20*1024*1024:
            raise ValueError('CSV over 20 MiB; refusing')
        raw = archive.read(args.member)
    return raw, Path(args.member).name, f'{path.name}:{args.member}'


def atomic_publish(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.tmp')
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(temp, path)


def main():
    p = argparse.ArgumentParser(description='Run v16 on one CSI capture without overwriting the v13 model')
    g = p.add_mutually_exclusive_group()
    g.add_argument('--csv', help='CSV capture path, e.g. captures/FA09.csv')
    g.add_argument('--zip', default=None, help='ZIP containing the capture, e.g. Test_v16_heldout_25.zip')
    p.add_argument('--member', default='FA/FA09.csv', help='Member inside ZIP (default FA/FA09.csv)')
    p.add_argument('--node', type=int, choices=(1, 2), default=1)
    p.add_argument('--weights', default='models/My_CNN_BiLSTM_Joint_Weights_v16.pth')
    p.add_argument('--stats', default='models/train_stats_joint_v16.npz')
    p.add_argument('--out', default='state/v16_preview.json', help='Preview path; does not affect API')
    p.add_argument('--publish', action='store_true', help='Explicitly publish result to state/latest.json for local REPLAY UI testing')
    args = p.parse_args()
    if args.zip is None and args.csv is None:
        args.zip = 'Test_v16_heldout_25.zip'
    raw, filename, location = load_raw(args)
    amp, ts = read_custom_csv_bytes(raw, filename, args.node)
    models, means, stds, threshold, sha = load_v16(Path(args.weights), Path(args.stats))
    x, repaired, shifted = make_v16_tensor(amp, ts, means, stds)
    with torch.inference_mode():
        inp = torch.from_numpy(x[None])
        scores = [float(tinh_xac_suat_nga(*model(inp)).item()) for model in models]
    score = float(np.mean(scores))
    if not np.isfinite(score):
        raise ValueError('Model returned a non-finite score')
    pred = int(score >= threshold)
    # Replaying the same capture uses same event_id: do not generate a new fall event identity.
    capture_digest = hashlib.sha256(raw).hexdigest()
    event_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f'v16|{sha}|RX{args.node}|{capture_digest}'))
    ts_diffs = np.diff(ts)
    positive = ts_diffs[ts_diffs > 0]
    span = (float(ts[-1] - ts[0]) / 1e6) if len(ts)>1 else 0.0
    effective_span = (float(np.sum(np.where(ts_diffs > 0, ts_diffs, np.median(positive)))) / 1e6) if len(positive) else 0.0
    result = {
        'prediction': pred,
        'label': 'fall' if pred else 'normal',
        'timestamp': datetime.now(timezone.utc).isoformat(),
        'source': 'replay',
        'device_id': 'ROOM-01',
        'node_id': args.node,
        'event_id': event_id,
        'fall_probability': score,
        'threshold': threshold,
        'capture_file': filename,
        'model_version': 'v16',
        'quality': {
            'rows': int(amp.shape[0]),
            'span_s': round(effective_span if repaired else span, 4),
            'estimated_hz': round((len(ts)-1) / max(effective_span if repaired else span, 1e-6), 3),
            'timestamp_repaired': bool(repaired),
            'fftshift_applied': bool(shifted),
        },
    }
    target = Path('state/latest.json') if args.publish else Path(args.out)
    atomic_publish(target, result)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print(f'Wrote: {target}')
    if args.publish:
        print('WARNING: Published historical REPLAY prediction, not a LIVE safety alert.')
    else:
        print('Preview only. API state/latest.json was not modified.')

if __name__ == '__main__':
    main()
