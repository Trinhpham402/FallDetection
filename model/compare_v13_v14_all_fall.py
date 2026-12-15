"""Compare true model scores from Kiên v13 and v14 on Trình's 5 CSI captures.

Copy alongside existing CSI_AI_Starter/check_csv.py, preprocess_v13.py,
model_v13.py, models/*, captures/FA01.csv..FA05.csv.

Does NOT overwrite state/latest.json, Flutter, either model, or any source CSV.
Requires the actual v14 weights AND stats from Kiên, and trusted checkpoints.
Based on v14 Colab source: My_CNN_BiLSTM_JointTrain_Paper_Custom_v14.ipynb.
"""
import argparse
import csv
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import torch

from check_csv import read_csv, report
from model_v13 import Upgraded_My_CNN_BiLSTM, tinh_xac_suat_nga
from preprocess_v13 import make_input

GROUND_TRUTH = {'FA01': 1, 'FA02': 1, 'FA03': 1, 'FA04': 1, 'FA05': 1}
# From the *executed output* of the v14 notebook, not inferred from filenames.
V14_SPLIT = {'FA01': 'TRAIN', 'FA02': 'TEST', 'FA03': 'TRAIN',
             'FA04': 'TRAIN', 'FA05': 'TEST'}


def digest(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def stats_to_3x47(a, name):
    a = np.asarray(a, dtype=np.float32)
    a = np.squeeze(a)
    if a.shape != (3, 47):
        raise ValueError(f'{name}: expected squeeze-to-(3,47), found {a.shape}')
    if not np.isfinite(a).all():
        raise ValueError(f'{name}: non-finite entries')
    return a


def _trusted_numpy_allowlist():
    # Use weights_only=True. Safe globals only for the NumPy objects recorded in
    # Kiên's trusted checkpoint; no untrusted arbitrary pickle execution.
    from numpy._core.multiarray import _reconstruct
    allow = [_reconstruct, np.ndarray, np.dtype]
    if hasattr(np, 'dtypes'):
        for name in ('Float32DType', 'Float64DType', 'Int64DType'):
            obj = getattr(np.dtypes, name, None)
            if obj is not None:
                allow.append(obj)
    return allow


def load_version(version, weights, stats):
    weights, stats = Path(weights), Path(stats)
    for path in (weights, stats):
        if not path.is_file():
            raise FileNotFoundError(
                f'Missing {version} file: {path}. Obtain the model and matching stats from Kiên.'
            )
    with np.load(stats, allow_pickle=False) as z:
        keys = set(z.files)
        required = {'train_means_3', 'train_stds_3', 'threshold', 'checkpoint_sha256'}
        if missing := required - keys:
            raise ValueError(f'{version} stats missing keys: {sorted(missing)}')
        means = stats_to_3x47(z['train_means_3'], f'{version}.mean')
        stds = stats_to_3x47(z['train_stds_3'], f'{version}.std')
        threshold = float(z['threshold'])
        expected_hash = str(z['checkpoint_sha256'].item()).lower()
    if (stds <= 0).any() or not (0.0 <= threshold <= 1.0):
        raise ValueError(f'{version}: invalid std/threshold')
    actual_hash = digest(weights)
    if actual_hash != expected_hash:
        raise ValueError(f'{version}: checkpoint SHA256 does not match stats')

    with torch.serialization.safe_globals(_trusted_numpy_allowlist()):
        ckpt = torch.load(weights, map_location='cpu', weights_only=True)
    cfg = ckpt['config']
    models = []
    for key in ('model_seed42', 'model_seed102'):
        model = Upgraded_My_CNN_BiLSTM(
            in_channels=141,
            **{name: cfg[name] for name in
               ('num_cnn_layers', 'kernel_sizes', 'base_filters',
                'lstm_hidden', 'dropout_rate')}
        )
        model.load_state_dict(ckpt[key], strict=True)
        model.eval()
        models.append(model)
    print(f'Loaded {version}: 2 members; threshold={threshold:.5f}; stats={means.shape}')
    return {'models': models, 'means': means, 'stds': stds, 'threshold': threshold}


def v14_adjust_amplitude(amp):
    """Identical conditional fftshift and AGC compensation to Kiên v14 cell 4."""
    amp = np.asarray(amp, dtype=np.float32).copy()
    if amp.ndim != 2 or amp.shape[1] != 64:
        raise ValueError(f'v14 expects N x 64 amplitude, got {amp.shape}')

    mean_sc = amp.mean(axis=0)
    if (np.all(mean_sc[[0, 29, 30, 34, 35]] < 1e-3)
            and np.mean(mean_sc[[1, 2, 3, 61, 62, 63]]) > 1.0):
        amp = np.fft.fftshift(amp, axes=1)

    # USE_AGC_COMPENSATION=True in notebook v14.
    nz = amp.mean(axis=0) > 1e-3
    if np.any(nz):
        pkt_mean = amp[:, nz].mean(axis=1, keepdims=True)
        amp = amp / np.maximum(pkt_mean, 1e-4) * np.median(pkt_mean)
    return amp.astype(np.float32)


def score_models(versions, amp, ts):
    out = {}
    for version, obj in versions.items():
        a = v14_adjust_amplitude(amp) if version == 'v14' else amp
        x = make_input(a, ts, obj['means'], obj['stds'])
        if x.shape != (141, 850):
            raise RuntimeError(f'{version}: wrong model input shape {x.shape}')
        tensor = torch.from_numpy(x[None])
        with torch.inference_mode():
            scores = [float(tinh_xac_suat_nga(*m(tensor)).item())
                      for m in obj['models']]
        score = float(sum(scores) / len(scores))
        if not np.isfinite(score):
            raise ValueError(f'{version}: invalid model score')
        out[version] = {'score': score, 'threshold': obj['threshold'],
                        'prediction': int(score >= obj['threshold'])}
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--node', type=int, choices=(1, 2), default=1)
    p.add_argument('--captures', default='captures')
    p.add_argument('--models-dir', default='models')
    p.add_argument('--out', default='state/compare_v13_v14.csv')
    args = p.parse_args()
    d = Path(args.models_dir)
    versions = {
        'v13': load_version('v13', d / 'My_CNN_BiLSTM_Optimal_Weights.pth',
                            d / 'train_stats_v13.npz'),
        'v14': load_version('v14', d / 'My_CNN_BiLSTM_Joint_Weights_v14.pth',
                            d / 'train_stats_joint_v14.npz'),
    }
    result = []
    for name, actual in GROUND_TRUTH.items():
        filename = Path(args.captures) / f'{name}.csv'
        groups = read_csv(filename)
        if args.node not in groups:
            raise ValueError(f'{filename}: RX{args.node} absent')
        rows = groups[args.node]
        quality = report(rows)
        if (len(rows) < 10 or quality['non_increasing_timestamps']
                or len(quality['macs']) != 1 or
                not (15 <= quality['span_s'] <= 18 and
                     45 <= quality['estimated_hz'] <= 55)):
            raise ValueError(f'{filename}: capture quality gate failed: {quality}')
        ts = np.asarray([r[0] for r in rows], dtype=np.float64)
        iq = np.asarray([r[3] for r in rows], dtype=np.float32)
        amp = np.sqrt(iq[:, 0::2] ** 2 + iq[:, 1::2] ** 2)
        scores = score_models(versions, amp, ts)
        old, new = scores['v13'], scores['v14']
        row = {
            'file': filename.name, 'ground_truth_user': actual,
            'v14_data_split': V14_SPLIT[name],
            'v13_prediction': old['prediction'],
            'v13_fall_score': round(old['score'], 6),
            'v13_threshold': old['threshold'],
            'v13_correct': old['prediction'] == actual,
            'v14_prediction': new['prediction'],
            'v14_fall_score': round(new['score'], 6),
            'v14_threshold': new['threshold'],
            'v14_correct': new['prediction'] == actual,
        }
        result.append(row)
        print(f"{row['file']:>8}  ACTUAL={actual}  "
              f"v13={old['prediction']} ({old['score']:.4f})  "
              f"v14={new['prediction']} ({new['score']:.4f})  "
              f"v14_split={V14_SPLIT[name]}", flush=True)
    dest = Path(args.out)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open('w', newline='', encoding='utf-8-sig') as f:
        w = csv.DictWriter(f, fieldnames=list(result[0].keys()))
        w.writeheader(); w.writerows(result)
    for version in ('v13', 'v14'):
        n = sum(1 for r in result if r[f'{version}_correct'])
        tp = sum(1 for r in result if r['ground_truth_user'] == 1 and
                 r[f'{version}_prediction'] == 1)
        print(f'{version}: correct={n}/5; detected falls={tp}/5; recall_on_5={tp/5:.1%}')
    print('Ground truth confirmed: all five FA01..FA05 are FALL (1).')
    print('Caution: v14 used FA01/FA03/FA04 for TRAIN and only FA02/FA05 for TEST. '
          'Recall on all five FA samples is NOT an independent holdout metric for v14.')
    v14_holdout = [r for r in result if r['v14_data_split'] == 'TEST']
    holdout_tp = sum(int(r['v14_prediction'] == 1) for r in v14_holdout)
    print(f'v14 holdout (FA02, FA05): detected falls={holdout_tp}/{len(v14_holdout)}')
    print(f'Saved comparison: {dest.resolve()}')


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print(f'ERROR: {type(exc).__name__}: {exc}', file=sys.stderr)
        sys.exit(1)
