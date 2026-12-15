"""Standalone CSI v20 replay. Preview by default; --publish feeds existing alerts.

Uses exact v20 feature extraction/model from the Colab notebook and the paired
trained weights/stats generated in Colab. Does not run training or alter v16.
Note: this is research/demo software, not a certified safety system.
"""
import argparse
import csv
import hashlib
import io
import json
import math
import os
import tempfile
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import torch

from model_v20_arch import DualBranch_GatedSE_CNN_BiLSTM_v20, tinh_xac_suat_nga
from model_v20_preprocess import (
    NUM_SEQ_FEATURES_V20, NUM_GLOB_FEATURES_V20, TARGET_TIMESTEPS,
    doc_csi_thong_nhat_47, chuan_hoa_cua_so_850, trich_xuat_dac_trung_v20,
)

MAX_CSV_BYTES = 20 * 1024 * 1024
ARCH_KWARGS = ('seq_channels', 'glob_features', 'num_cnn_layers', 'kernel_sizes',
               'base_filters', 'lstm_hidden', 'fuse_dim', 'glob_dim', 'dropout_rate')


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as file:
        for block in iter(lambda: file.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def read_capture(args):
    if args.csv:
        path = Path(args.csv)
        if not path.is_file() or path.stat().st_size > MAX_CSV_BYTES:
            raise ValueError('CSV must exist and be <= 20 MiB')
        raw = path.read_bytes()
        return raw, path.name, str(path)
    path = Path(args.zip)
    with zipfile.ZipFile(path) as z:
        if args.member not in z.namelist():
            raise FileNotFoundError(f'ZIP member missing: {args.member}')
        meta = z.getinfo(args.member)
        if meta.file_size > MAX_CSV_BYTES:
            raise ValueError('CSV inside ZIP is over 20 MiB')
        return z.read(args.member), Path(args.member).name, f'{path.name}:{args.member}'


def filter_node(raw, node):
    """Keep RX1/RX2 separate, unlike the Colab aggregate dataset reader."""
    text = raw.decode('utf-8-sig')
    f = io.StringIO(text)
    reader = csv.DictReader(f)
    if not reader.fieldnames:
        raise ValueError('CSV header is missing')
    if 'node_id' not in reader.fieldnames:
        return raw, None
    outbuf = io.StringIO(newline='')
    writer = csv.DictWriter(outbuf, fieldnames=reader.fieldnames, lineterminator='\n')
    writer.writeheader()
    count = 0
    for row in reader:
        if str(row.get('node_id', '')).strip() == str(node):
            writer.writerow(row)
            count += 1
    if count < 10:
        raise ValueError(f'RX{node}: fewer than 10 CSI packets ({count}); cannot infer')
    return outbuf.getvalue().encode('utf-8'), count


def read_model(weights_path, stats_path):
    if not weights_path.is_file() or not stats_path.is_file():
        raise FileNotFoundError('Missing v20 trained weights and/or stats in models/. Download BOTH from Colab/MyDrive')
    with np.load(stats_path, allow_pickle=False) as stats:
        required = {'train_seq_mean', 'train_seq_std', 'train_glob_mean', 'train_glob_std',
                    'threshold', 'prob_alpha', 'zscore_clip_val', 'checkpoint_sha256',
                    'num_seq_features', 'num_glob_features'}
        absent = required - set(stats.files)
        if absent:
            raise ValueError(f'v20 stats missing keys: {sorted(absent)}')
        expected = str(stats['checkpoint_sha256'].item())
        arrays = {k: stats[k].astype(np.float32) for k in
                  ('train_seq_mean', 'train_seq_std', 'train_glob_mean', 'train_glob_std')}
        threshold = float(stats['threshold'])
        alpha = float(stats['prob_alpha'])
        clip = float(stats['zscore_clip_val'])
        if int(stats['num_seq_features']) != 56 or int(stats['num_glob_features']) != 32:
            raise ValueError('Expected 56 sequence and 32 global features')
    actual = sha256_file(weights_path)
    if expected != actual:
        raise ValueError('Weights and stats SHA256 do not match; get the two files from the same v20 training run')
    for k, arr in arrays.items():
        if not np.isfinite(arr).all() or ('std' in k and np.any(arr <= 0)):
            raise ValueError(f'Invalid stats array: {k}')
    if arrays['train_seq_mean'].shape != (1,56,1) or arrays['train_seq_std'].shape != (1,56,1):
        raise ValueError('Bad v20 seq normalization dimensions')
    if arrays['train_glob_mean'].shape != (1,32) or arrays['train_glob_std'].shape != (1,32):
        raise ValueError('Bad v20 global normalization dimensions')
    if not (0 < threshold < 1 and 0 < alpha < 1 and 0 < clip <= 20):
        raise ValueError('Invalid threshold / alpha / zscore_clip')
    # Checkpoint contains NumPy arrays and config, requiring weights_only=False.
    # Only load the .pth saved by YOUR trusted Colab, never an unknown checkpoint.
    checkpoint = torch.load(weights_path, map_location='cpu', weights_only=False)
    if not isinstance(checkpoint, dict) or not {'config', 'models_state_dict', 'version'}.issubset(checkpoint):
        raise ValueError('Not a v20 checkpoint created by the supplied notebook')
    if str(checkpoint['version']) != 'v20_4datasets_adaptive_gated_svd_optuna':
        raise ValueError('Checkpoint version is not v20_4datasets_adaptive_gated_svd_optuna')
    cfg = checkpoint['config']
    if not isinstance(cfg, dict) or any(k not in cfg for k in ARCH_KWARGS):
        raise ValueError('Missing v20 network architecture config')
    if cfg['seq_channels'] != 56 or cfg['glob_features'] != 32:
        raise ValueError('Wrong v20 architecture dimensions')
    models = []
    model_states = checkpoint['models_state_dict']
    if not isinstance(model_states, dict) or not model_states:
        raise ValueError('No ensemble states in v20 checkpoint')
    for seed_name, state in model_states.items():
        m = DualBranch_GatedSE_CNN_BiLSTM_v20(**{k:cfg[k] for k in ARCH_KWARGS})
        m.load_state_dict(state, strict=True)
        m.eval()
        models.append(m)
    return models, arrays, threshold, alpha, clip, actual


def atomically_write(path, data):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp = path.with_name(path.name+'.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2),encoding='utf-8')
    os.replace(tmp,path)


def inference(args):
    raw, filename, location = read_capture(args)
    filtered, rows = filter_node(raw, args.node)
    with tempfile.TemporaryDirectory(prefix='wifi_v20_') as directory:
        path = Path(directory)/'input.csv'
        path.write_bytes(filtered)
        # Exactly the v20 Colab preprocessing path, for custom CSV captures.
        amp47, ts, repaired, shifted = doc_csi_thong_nhat_47(str(path), is_custom=True)
        if len(amp47) < 10 or amp47.shape[1] != 47:
            raise ValueError('Invalid CSI capture after parsing')
        amp850 = chuan_hoa_cua_so_850(amp47, ts, target_len=TARGET_TIMESTEPS)
        seq, glob, event_center = trich_xuat_dac_trung_v20(amp850)
    if seq.shape != (NUM_SEQ_FEATURES_V20, TARGET_TIMESTEPS) or glob.shape != (NUM_GLOB_FEATURES_V20,):
        raise ValueError(f'Unexpected features: {seq.shape}, {glob.shape}')
    if not np.isfinite(seq).all() or not np.isfinite(glob).all():
        raise ValueError('Non-finite v20 features: quality gate failed')
    models, stats, threshold, alpha, clip, checksum = read_model(Path(args.weights), Path(args.stats))
    seq_t = np.clip((seq[None] - stats['train_seq_mean']) / stats['train_seq_std'], -clip, clip).astype(np.float32)
    glob_t = np.clip((glob[None] - stats['train_glob_mean']) / stats['train_glob_std'], -clip, clip).astype(np.float32)
    with torch.inference_mode():
        scores = []
        for model in models:
            logits5, logits_bin = model(torch.from_numpy(seq_t),torch.from_numpy(glob_t))
            scores.append(float(tinh_xac_suat_nga(logits5,logits_bin,prob_alpha=alpha).item()))
    probability = float(np.mean(scores))
    if not math.isfinite(probability):
        raise ValueError('Non-finite v20 probability')
    pred = int(probability >= threshold)
    idseed = f'v20|{checksum}|RX{args.node}|{hashlib.sha256(raw).hexdigest()}'
    result = {
        'prediction': pred,
        'label': 'fall' if pred else 'normal',
        'timestamp': datetime.now(timezone.utc).isoformat(),
        'source': 'replay',
        'device_id': 'ROOM-01',
        'node_id': args.node,
        'event_id': str(uuid.uuid5(uuid.NAMESPACE_URL,idseed)),
        'fall_probability': probability,
        'threshold': threshold,
        'capture_file': filename,
        'model_version': 'v20',
        'quality': {
            'rows': rows if rows is not None else int(len(amp47)),
            'timestamp_repaired': bool(repaired),
            'fftshift_applied': bool(shifted),
            'event_center': int(event_center),
        },
    }
    out = Path('state/latest.json') if args.publish else Path(args.out)
    atomically_write(out,result)
    print(json.dumps(result,ensure_ascii=False,indent=2))
    print(f'Wrote: {out}')
    print('WARNING: Historical CSI REPLAY, NOT a live fall alert.')
    return pred


def main():
    p=argparse.ArgumentParser(description='Inference v20 from Colab; --publish updates state/latest.json for FCM/Telegram/Zalo')
    g=p.add_mutually_exclusive_group()
    g.add_argument('--csv',help='Path to captured CSI CSV')
    g.add_argument('--zip',help='Path to a ZIP of CSV captures')
    p.add_argument('--member',default='FA/FA17.csv',help='Member name inside ZIP')
    p.add_argument('--node',type=int,choices=(1,2),default=1)
    p.add_argument('--weights',default='models/My_CNN_BiLSTM_Joint_Weights_v20_4Datasets_T018.pth')
    p.add_argument('--stats',default='models/train_stats_joint_v20_4Datasets_T018.npz')
    p.add_argument('--out',default='state/v20_preview.json')
    p.add_argument('--publish',action='store_true',help='Publish new event to state/latest.json: triggers existing alert senders if patched')
    args=p.parse_args()
    if not args.csv and not args.zip:
        args.zip='Test_v16_heldout_25.zip'
    try:
        inference(args)
    except (OSError, ValueError, KeyError, RuntimeError) as exc:
        p.exit(2,f'ERROR: {type(exc).__name__}: {exc}\n')

if __name__=='__main__':
    main()
