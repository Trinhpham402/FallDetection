"""v16 held-out evaluation using exact preprocessing/model functions extracted from Kiên's v16 notebook.
No Flutter edits, no API writes, no checkpoint overwrites. Run in CSI_AI_Starter with matching v16 checkpoint and stats.
Only 25 held-out captures are scored; dataset itself was used to train this model (75 train,25 val,25 test).
"""
import argparse
import csv
import hashlib
import io
import json
import zipfile
from pathlib import Path
import numpy as np
import torch
import torch.nn as nn
from scipy.signal import butter, filtfilt, savgol_filter
from scipy.ndimage import median_filter
USE_AGC_COMPENSATION = True
ZSCORE_CLIP_VAL = 8.0

NULL_PILOT_INDICES = {0, 1, 2, 3, 4, 5, 11, 25, 31, 32, 33, 39, 53, 60, 61, 62, 63}


SUBCARRIERS_47_CLEAN = sorted(list(set(range(64)) - NULL_PILOT_INDICES))


TARGET_TIMESTEPS = 850


STATIC_STEPS = 180


FS = 50.0


NYQ = 0.5 * FS
B_LOW6, A_LOW6 = butter(3, 6.0 / NYQ, btype="low", analog=False)
B_IMF1, A_IMF1 = butter(3, [3.0 / NYQ, 8.0 / NYQ], btype="band", analog=False)
B_IMF2, A_IMF2 = butter(3, [1.2 / NYQ, 3.0 / NYQ], btype="band", analog=False)


def parse_iq_string(s):
    if isinstance(s, (list, tuple, np.ndarray)):
        return [float(x) for x in s]
    txt = str(s).strip()
    try:
        return json.loads(txt)
    except Exception:
        txt_clean = txt.strip("[]() ").replace(",", " ")
        return [float(x) for x in txt_clean.split() if x]


def sua_timestamp_don_dieu(ts_raw):
    '''Nếu ESP32 reboot giữa file làm timestamp nhảy lùi, nối lại liên tục bằng khoảng dt trung vị.'''
    ts = np.asarray(ts_raw, dtype=np.float64)
    if len(ts) < 2:
        return ts, False
    diffs = np.diff(ts)
    if np.all(diffs >= 0):
        return ts, False
    pos_diffs = diffs[diffs > 0]
    med_dt = float(np.median(pos_diffs)) if len(pos_diffs) > 0 else (1e6 / FS)
    fixed_diffs = np.where((diffs <= 0) | (diffs > 20.0 * med_dt), med_dt, diffs)
    ts_fixed = np.concatenate([[0.0], np.cumsum(fixed_diffs)])
    return ts_fixed, True


def kiem_tra_fftshift_chuan(amp_64):
    '''Điều kiện bền vững cho cả Bài báo (có gai DC ở idx 0) lẫn ESP32 tự thu.'''
    mean_sc = amp_64.mean(axis=0)
    edge_amp = float(np.mean(mean_sc[[1, 2, 3, 61, 62, 63]]))
    mid_guard = float(np.mean(mean_sc[[29, 30, 31, 32, 33, 34, 35]]))
    return bool(edge_amp > 2.0 * max(mid_guard, 1e-4))


def xu_ly_nhieu_chuan_v16_47x850(amp_47, ts_raw, target_len=TARGET_TIMESTEPS):
    if len(ts_raw) >= 10 and np.all(np.diff(ts_raw) >= 0) and (ts_raw[-1] > ts_raw[0]):
        _, u_idx = np.unique(ts_raw, return_index=True)
        if len(u_idx) >= 10:
            ts_u = ts_raw[u_idx]
            amp_u = amp_47[u_idx]
            so_luong = min(max(len(ts_u), target_len), 1000)
            ts_grid = np.linspace(ts_u[0], ts_u[-1], so_luong)
            amp_interp = np.empty((so_luong, 47), dtype=np.float32)
            for c in range(47):
                amp_interp[:, c] = np.interp(ts_grid, ts_u, amp_u[:, c])
            amp_47 = amp_interp

    so_dong = amp_47.shape[0]
    if so_dong >= target_len:
        cat_dau = (so_dong - target_len) // 2
        amp_850 = amp_47[cat_dau : cat_dau + target_len, :]
    else:
        thieu = target_len - so_dong
        amp_850 = np.pad(amp_47, ((thieu // 2, thieu - thieu // 2), (0, 0)), mode="edge")

    med = median_filter(amp_850, size=(7, 1), mode="nearest")
    diff = np.abs(amp_850 - med)
    mad = median_filter(diff, size=(7, 1), mode="nearest")
    amp_hampel = np.where(diff > 3.0 * 1.4826 * (mad + 1e-6), med, amp_850)

    amp_sg = savgol_filter(amp_hampel, window_length=11, polyorder=3, axis=0)
    amp_clean = filtfilt(B_LOW6, A_LOW6, amp_sg, axis=0).astype(np.float32)

    med_col = np.median(amp_clean[:STATIC_STEPS, :], axis=0, keepdims=True)
    amp_centered = amp_clean - med_col
    std_sample = float(np.std(amp_centered))
    amp_norm = amp_centered / max(std_sample, 1e-4)

    return amp_norm.astype(np.float32)


def phan_ra_imf_3_dai_tan(amp_norm_850x47):
    imf1 = filtfilt(B_IMF1, A_IMF1, amp_norm_850x47, axis=0).astype(np.float32)
    imf2 = filtfilt(B_IMF2, A_IMF2, amp_norm_850x47, axis=0).astype(np.float32)
    imf3 = (amp_norm_850x47 - imf1 - imf2).astype(np.float32)
    return np.stack([imf1.T, imf2.T, imf3.T], axis=0)

class ResidualCNNBlock(nn.Module):
    def __init__(self, in_ch, out_ch, kernel_size=5, dropout_rate=0.25):
        super().__init__()
        pad = (kernel_size - 1) // 2
        self.conv_block = nn.Sequential(
            nn.Conv1d(in_ch, out_ch, kernel_size=kernel_size, padding=pad, bias=False),
            nn.BatchNorm1d(out_ch),
            nn.ReLU(inplace=True),
            nn.Dropout(p=dropout_rate * 0.5),
            nn.Conv1d(out_ch, out_ch, kernel_size=kernel_size, padding=pad, bias=False),
            nn.BatchNorm1d(out_ch),
        )
        self.shortcut = (
            nn.Sequential(
                nn.Conv1d(in_ch, out_ch, kernel_size=1, bias=False),
                nn.BatchNorm1d(out_ch),
            )
            if in_ch != out_ch else nn.Identity()
        )
        self.act = nn.ReLU(inplace=True)
        self.pool = nn.AvgPool1d(kernel_size=2, stride=2)

    def forward(self, x):
        return self.pool(self.act(self.conv_block(x) + self.shortcut(x)))


class Upgraded_My_CNN_BiLSTM(nn.Module):
    def __init__(
        self,
        in_channels=141,
        num_cnn_layers=3,
        kernel_sizes=(11, 5, 7),
        base_filters=64,
        lstm_hidden=128,
        dropout_rate=0.25,
        num_classes=5,
    ):
        super().__init__()
        self.stem = nn.Sequential(
            nn.Conv1d(in_channels, base_filters, kernel_size=7, stride=2, padding=3, bias=False),
            nn.BatchNorm1d(base_filters),
            nn.ReLU(inplace=True),
        )
        cnn_layers = []
        c_in = base_filters
        channel_schedule = [base_filters, int(base_filters * 1.5), base_filters * 2, base_filters * 2]
        for i in range(num_cnn_layers):
            k_i = kernel_sizes[i] if isinstance(kernel_sizes, (list, tuple)) else int(kernel_sizes)
            c_out = channel_schedule[min(i, len(channel_schedule) - 1)]
            cnn_layers.append(ResidualCNNBlock(c_in, c_out, kernel_size=k_i, dropout_rate=dropout_rate))
            c_in = c_out

        self.cnn = nn.Sequential(*cnn_layers)
        self.lstm_input_size = c_in

        self.bilstm = nn.LSTM(
            input_size=self.lstm_input_size,
            hidden_size=lstm_hidden,
            num_layers=1,
            batch_first=True,
            bidirectional=True,
        )
        lstm_out_dim = lstm_hidden * 2
        self.seg_pool = nn.AdaptiveAvgPool1d(4)
        total_feat_dim = lstm_out_dim * 2 + (lstm_out_dim * 4)

        self.fc_shared = nn.Sequential(
            nn.LayerNorm(total_feat_dim),
            nn.Dropout(p=dropout_rate),
            nn.Linear(total_feat_dim, lstm_out_dim),
            nn.ReLU(inplace=True),
            nn.Dropout(p=dropout_rate * 0.5),
        )
        self.head_5cls = nn.Linear(lstm_out_dim, num_classes)
        self.head_bin = nn.Linear(lstm_out_dim, 2)

    def forward(self, x):
        h = self.stem(x)
        h = self.cnn(h)
        seq = h.transpose(1, 2)
        lstm_out, _ = self.bilstm(seq)

        gap_mean = torch.mean(lstm_out, dim=1)
        gap_max = torch.amax(lstm_out, dim=1)
        seg_feat = self.seg_pool(lstm_out.transpose(1, 2)).flatten(start_dim=1)

        feat = self.fc_shared(torch.cat([gap_mean, gap_max, seg_feat], dim=1))
        return self.head_5cls(feat), self.head_bin(feat)


def tinh_xac_suat_nga(l5, l2):
    p5_fa = torch.softmax(l5, dim=1)[:, 0]
    p2_fa = torch.softmax(l2, dim=1)[:, 1]
    return 0.55 * p5_fa + 0.45 * p2_fa

def read_custom_csv_bytes(data, name, node=1):
    f=io.TextIOWrapper(io.BytesIO(data),encoding='utf-8-sig',newline='')
    reader=csv.DictReader(f)
    req={'timestamp','node_id','buf'}
    if not req.issubset(reader.fieldnames or []):
        raise ValueError(f'{name}: missing columns {req - set(reader.fieldnames or [])}')
    ts, rows = [], []
    for i,row in enumerate(reader, start=2):
        if int(row['node_id'])!=node: continue
        vals = parse_iq_string(row['buf'])
        if len(vals) != 128: raise ValueError(f'{name}:{i} buf len {len(vals)} (expected 128)')
        ts.append(float(row['timestamp']))
        rows.append(vals)
    if len(rows)<10: raise ValueError(f'{name}: only {len(rows)} rows for RX{node}')
    arr=np.array(rows,dtype=np.float32)
    ts=np.array(ts,dtype=np.float64)
    return np.sqrt(arr[:,0::2]**2+arr[:,1::2]**2), ts


def make_v16_tensor(amp_64, ts_raw, means, stds):
    # Order MUST match notebook v16: timestamp repair -> fftshift -> 47 carriers -> AGC -> filters -> 3 bands -> training zscore and clipping.
    ts_raw, repaired=sua_timestamp_don_dieu(ts_raw)
    shifted=kiem_tra_fftshift_chuan(amp_64)
    if shifted: amp_64 = np.fft.fftshift(amp_64, axes=1)
    amp_47 = amp_64[:,SUBCARRIERS_47_CLEAN].copy()
    if USE_AGC_COMPENSATION:
        pkt_mean=amp_47.mean(axis=1,keepdims=True)
        med_pkt=float(np.median(pkt_mean))
        amp_47=amp_47/np.maximum(pkt_mean,1e-4)*max(med_pkt,1e-4)
    amp=xu_ly_nhieu_chuan_v16_47x850(amp_47,ts_raw)
    bands=phan_ra_imf_3_dai_tan(amp)
    if means.shape==(3,47):means=means[:,:,None]
    if stds.shape==(3,47):stds=stds[:,:,None]
    if means.shape!=(3,47,1) or stds.shape!=(3,47,1):raise ValueError(f'Unexpected stats shapes {means.shape}, {stds.shape}')
    bands=np.clip((bands-means)/stds, -ZSCORE_CLIP_VAL, ZSCORE_CLIP_VAL)
    a,b,c=bands
    x=np.concatenate([a+b+c,a+b,c],axis=0).astype(np.float32)
    if x.shape!=(141,850) or not np.isfinite(x).all():raise ValueError('Invalid v16 tensor')
    return x,repaired,shifted


def safe_checkpoint_load(path):
    # Restricted pickle globals used by the checkpoint's embedded NumPy statistics (no unrestricted weights_only=False fallback).
    import numpy as np
    allow=[np.ndarray,np.dtype]
    for dt in ['float16','float32','float64','int32','int64','uint8','bool']:
        allow.append(type(np.dtype(dt)))
    if hasattr(np,'dtypes'):
        for n in ['Float32DType','Float64DType','Int64DType','Int32DType','UInt8DType','BoolDType']:
            if hasattr(np.dtypes,n): allow.append(getattr(np.dtypes,n))
    try:
        from numpy._core.multiarray import _reconstruct
        allow.append(_reconstruct)
    except ImportError:
        from numpy.core.multiarray import _reconstruct
        allow.append(_reconstruct)
    torch.serialization.add_safe_globals(allow)
    return torch.load(path,map_location='cpu',weights_only=True)


def run(args):
    weight_path=Path(args.weights); stat_path=Path(args.stats); archive=Path(args.zip)
    for p in (weight_path,stat_path,archive):
        if not p.is_file():raise FileNotFoundError(f'Missing: {p}')
    with np.load(stat_path,allow_pickle=False) as z:
        keys=set(z.files)
        need={'train_means_3','train_stds_3','checkpoint_sha256','threshold'}
        if not need.issubset(keys):raise ValueError(f'Stats NPZ missing keys: {need-keys}')
        means=z['train_means_3'].astype(np.float32)
        stds=z['train_stds_3'].astype(np.float32)
        threshold=float(z['threshold'])
        sha_expected=str(z['checkpoint_sha256'].item())
        if 'zscore_clip_val' in keys:
            clip=float(z['zscore_clip_val'])
            if abs(clip-8.0)>1e-5:raise ValueError(f'Unsupported zscore clip: {clip}')
    if not np.isfinite(means).all() or not np.isfinite(stds).all() or np.any(stds<=0):raise ValueError('Invalid train means/stds')
    sha_actual=hashlib.sha256(weight_path.read_bytes()).hexdigest()
    if sha_actual!=sha_expected:raise ValueError('v16 PTH and NPZ SHA256 mismatch. Must use matching artifacts')
    ckpt=safe_checkpoint_load(weight_path)
    if not {'model_seed42','model_seed102','config'}.issubset(ckpt):raise ValueError('Missing v16 ensemble keys')
    cfg=ckpt['config']
    models=[]
    for key in ('model_seed42','model_seed102'):
        model=Upgraded_My_CNN_BiLSTM(in_channels=141, **{k:cfg[k] for k in ('num_cnn_layers','kernel_sizes','base_filters','lstm_hidden','dropout_rate')})
        model.load_state_dict(ckpt[key],strict=True)
        model.eval()
        models.append(model)
    acts=['FA','GU','LD','SD','WA']
    cls_id={s:i for i,s in enumerate(acts)}
    # Matches notebook v16: y5 classes ordered 0..4, 25 filenames per class sorted, RandomState(42) used ONCE across classes.
    rng=np.random.RandomState(42)
    tests={}
    for s in acts:
        perm=rng.permutation(np.arange(25))
        tests[s]=[f'{s}{i+1:02}.csv' for i in sorted(perm[:5])]
    results=[]
    with zipfile.ZipFile(archive) as z:
        archive_names=set(z.namelist())
        n_csv=len([x for x in archive_names if x.lower().endswith('.csv') and '/' in x and x.split('/')[0] in acts]);print(f'ZIP files: {n_csv}; v16 holdout 25')
        if n_csv not in (25,125):raise ValueError(f'Expected full Test.zip (125 CSV) or Test_v16_heldout_25.zip (25 CSV), got {n_csv}')
        for act in acts:
            for name in tests[act]:
                member=f'{act}/{name}'
                if member not in archive_names:raise FileNotFoundError(f'ZIP missing holdout file {member}')
                raw=z.read(member)
                amp,ts=read_custom_csv_bytes(raw,member,node=args.node)
                x,repaired,shifted=make_v16_tensor(amp,ts,means,stds)
                with torch.inference_mode():
                    xt=torch.from_numpy(x[None])
                    scores,prob5=[],[]
                    for model in models:
                        l5,l2=model(xt)
                        scores.append(float(tinh_xac_suat_nga(l5,l2).item()))
                        prob5.append(torch.softmax(l5,dim=1).numpy()[0])
                    score=float(np.mean(scores))
                    p5=np.mean(prob5,axis=0)
                pred=int(score>=threshold)
                actual=int(act=='FA')
                result={'file':name,'activity':act,'actual_fall':actual,'predicted_fall':pred,'fall_score':round(score,6),'threshold':threshold,'fiveclass_pred':acts[int(np.argmax(p5))],'correct_binary':int(pred==actual),'timestamp_repaired':int(repaired),'fftshift':int(shifted)}
                results.append(result)
                print(f'{name:9} actual={actual} pred={pred} score={score:.4f}  {"PASS" if pred==actual else "FAIL"}{" (timestamp repaired)" if repaired else ""}')
    output=Path(args.out);output.parent.mkdir(parents=True,exist_ok=True)
    with open(output,'w',newline='',encoding='utf-8-sig') as f:
        writer=csv.DictWriter(f,fieldnames=list(results[0].keys()));writer.writeheader();writer.writerows(results)
    tp=sum(r['actual_fall']==1 and r['predicted_fall']==1 for r in results)
    fn=sum(r['actual_fall']==1 and r['predicted_fall']==0 for r in results)
    tn=sum(r['actual_fall']==0 and r['predicted_fall']==0 for r in results)
    fp=sum(r['actual_fall']==0 and r['predicted_fall']==1 for r in results)
    acc=(tp+tn)/len(results)
    print(f'\nSummary: n={len(results)} TP={tp} FN={fn} TN={tn} FP={fp}; accuracy={acc:.1%}; fall recall={tp/(tp+fn):.1%}; threshold={threshold:.3f}')
    print('Report:',output.resolve())
    print('This evaluates recorded sessions only. Does not modify state/latest.json, backend, or Flutter.')

if __name__=='__main__':
    ap=argparse.ArgumentParser(description='Evaluate Kiên v16 on 25 held-out Test.zip captures, without modifying Flutter or backend')
    ap.add_argument('--zip',default='Test.zip',help='path to original 125-capture Test.zip')
    ap.add_argument('--weights',default='models/My_CNN_BiLSTM_Joint_Weights_v16.pth')
    ap.add_argument('--stats',default='models/train_stats_joint_v16.npz')
    ap.add_argument('--node',type=int,default=1,choices=[1,2])
    ap.add_argument('--out',default='state/v16_heldout_results.csv')
    args=ap.parse_args()
    run(args)
