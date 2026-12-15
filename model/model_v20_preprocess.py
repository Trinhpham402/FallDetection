"""V20 feature extraction copied from the user-supplied v20 Colab notebook.
Training and dataset-loading cells are intentionally excluded.
"""
import json
import numpy as np
import pandas as pd
USE_AGC_COMPENSATION = True
from scipy.signal import butter, filtfilt, savgol_filter, stft
from scipy.ndimage import median_filter, uniform_filter1d
from sklearn.model_selection import train_test_split
from tqdm import tqdm

# ==============================================================================
# PIPELINE TIỀN XỬ LÝ ADAPTIVE-FLOOR & BẤT BIẾN HÌNH HỌC v20
# Đầu ra cho mỗi cửa sổ 17 giây (850 bước, 50 Hz):
#   1. seq_56  (56, 850): Chuỗi thời gian 56 kênh 100% bất biến sóng mang/phòng
#      - Nhóm A (16 ch): Động học Adaptive-SSFR, DeFall AC, Chiếu Tư thế p_net(t),
#                        Năng lượng Trực giao, 4 phân vị thứ tự Q25/50/75/90...
#      - Nhóm B (16 ch): 4 dải tần Adaptive-SSFR, Q90, Tỷ số, 4 kênh Local Sliding SVD
#      - Nhóm C (24 ch): 14 băng PCA-STFT (Adaptive p15 floor), PBC, Centroid, Entropy, Flux, PC1..4
#   2. glob_32 (32,)    : Bộ 32 đặc trưng vật lý toàn cục (kèm Overshoot, SVD, Stillness...)
#   3. event_center     : Tâm thời gian sự kiện để căn thẳng hàng khi Mixup
# ==============================================================================
NULL_PILOT_INDICES    = {0, 1, 2, 3, 4, 5, 11, 25, 31, 32, 33, 39, 53, 60, 61, 62, 63}
SUBCARRIERS_47_CLEAN  = sorted(list(set(range(64)) - NULL_PILOT_INDICES))
TARGET_TIMESTEPS      = 850
FS                    = 50.0
NYQ                   = 0.5 * FS
NUM_SEQ_FEATURES_V20  = 56
NUM_GLOB_FEATURES_V20 = 32
STFT_CH_START         = 32   # 14 kênh STFT nằm đúng tại chỉ số [32..45] của seq_56
STFT_CH_END           = 46
ZSCORE_CLIP_VAL       = 6.0

B_LOW10, A_LOW10 = butter(3, 10.0 / NYQ, btype="low", analog=False)
B_B1, A_B1 = butter(3, [3.0 / NYQ, 8.5 / NYQ], btype="band", analog=False)  # Va chạm ngã mạnh
B_B2, A_B2 = butter(3, [1.2 / NYQ, 3.0 / NYQ], btype="band", analog=False)  # Đổ người nhẹ / đột quỵ
B_B3, A_B3 = butter(3, [0.3 / NYQ, 1.2 / NYQ], btype="band", analog=False)  # Ngồi / nằm / chao đảo chậm

SEQ_FEATURE_NAMES_56 = (
    [
        "A00_Speed_AdaptSSFR", "A01_Accel_AdaptSSFR", "A02_Disp_AdaptSSFR", "A03_dDisp_dt",
        "A04_DeFall_AC_0.06s", "A05_DeFall_AC_0.20s", "A06_DeFall_AC_1.00s",
        "A07_NetPosture_Proj", "A08_OrthoMotion_Energy",
        "A09_OrderStat_Q25", "A10_OrderStat_Q50", "A11_OrderStat_Q75", "A12_OrderStat_Q90",
        "A13_Q90_Vel_AdaptSSFR", "A14_ActiveSubcarrierFrac", "A15_RollingKineticRatio",
    ]
    + [
        "B00_Env_3_8.5Hz_SSFR", "B01_Env_1.2_3Hz_SSFR", "B02_Env_0.3_1.2Hz_SSFR", "B03_Env_0_0.3Hz_SSFR",
        "B04_Q90_B1_SSFR", "B05_Q90_B2_SSFR",
        "B06_Ratio_B1", "B07_Ratio_B2", "B08_Ratio_B3", "B09_Ratio_B4",
        "B10_LogRatio_DynVsStat", "B11_LogRatio_HardVsSoft",
        "B12_LocalSVD_S1", "B13_LocalSVD_S2", "B14_LocalSVD_S3", "B15_LocalSVD_SpatialEntropy",
    ]
    + [f"C{i:02d}_PCA_STFT_AdaptSSFR_bin{i}" for i in range(14)]
    + [
        "C14_FallDeFi_PBC_SSFR", "C15_SpectralCentroid", "C16_SpectralEntropy", "C17_SpectralFlux",
        "C18_PC1_Aligned", "C19_PC2_Aligned",
        "C20_PC1_Env", "C21_PC2_Env", "C22_PC3_Env", "C23_PC4_Env",
    ]
)

GLOB_FEATURE_NAMES_32 = [
    "G00_Peak_Speed_SSFR", "G01_P95_Speed_SSFR", "G02_Peak_Accel_SSFR", "G03_Peak_Disp_SSFR",
    "G04_Tail_Disp_SSFR", "G05_Vel_CrestFactor", "G06_Log_Vel_Kurtosis", "G07_Active_Dur_Frac",
    "G08_PostEvent_Stillness", "G09_PreEvent_Quietness", "G10_PrePost_Asymmetry",
    "G11_Posture_Overshoot", "G12_Posture_PeakSpeed", "G13_Ortho_Peak", "G14_Log_Ortho_Ratio",
    "G15_SVD_S1_Peak", "G16_SVD_S2_Peak", "G17_SVD_S2S1_AtEvent", "G18_SVD_MeanEntropy",
    "G19_Peak_B1_SSFR", "G20_Peak_B2_SSFR", "G21_Peak_B3_SSFR",
    "G22_B1_Frac", "G23_B2_Frac", "G24_B3_Frac", "G25_B4_Frac",
    "G26_Peak_PBC_SSFR", "G27_Peak_SpecFlux", "G28_Mean_Centroid", "G29_Mean_Entropy",
    "G30_Peak_DeFall_AC06", "G31_PC1_VarRatio",
]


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
    mean_sc = amp_64.mean(axis=0)
    edge_amp = float(np.mean(mean_sc[[1, 2, 3, 61, 62, 63]]))
    mid_guard = float(np.mean(mean_sc[[29, 30, 31, 32, 33, 34, 35]]))
    return bool(edge_amp > 2.0 * max(mid_guard, 1e-4))


def doc_csi_tho_64(duong_dan):
    with open(duong_dan, "r", encoding="utf-8", errors="ignore") as f:
        dong_dulieu = [d.strip() for d in f.readlines() if d.strip()]
    ds_ts, ds_amp = [], []
    for dong in dong_dulieu:
        phan_tu = dong.split(",")
        if len(phan_tu) < 129:
            continue
        try:
            ts = float(phan_tu[0])
            gia_tri = [float(x) for x in phan_tu[1:129]]
            imag = np.array(gia_tri[0::2], dtype=np.float32)
            real = np.array(gia_tri[1::2], dtype=np.float32)
            ds_ts.append(ts)
            ds_amp.append(np.sqrt(imag**2 + real**2))
        except ValueError:
            continue
    if len(ds_amp) < 10:
        return np.zeros((TARGET_TIMESTEPS, 64), dtype=np.float32), np.arange(TARGET_TIMESTEPS, dtype=np.float64)
    return np.array(ds_amp, dtype=np.float32), np.array(ds_ts, dtype=np.float64)


def doc_csi_thong_nhat_47(duong_dan, is_custom=False, bu_agc=USE_AGC_COMPENSATION):
    amp_64, ts_raw = None, None
    if is_custom:
        try:
            df_tmp = pd.read_csv(duong_dan)
            csi_col = None
            for col in ["data", "buf", "csi_data", "CSI_DATA"]:
                if col in df_tmp.columns:
                    csi_col = col
                    break
            if csi_col is not None:
                ts_col = None
                for cand_ts in ["rx_local_us", "timestamp", "time", "ts", "local_timestamp"]:
                    if cand_ts in df_tmp.columns:
                        ts_col = cand_ts
                        break
                rows_iq, rows_ts = [], []
                csi_vals = df_tmp[csi_col].tolist()
                ts_vals = df_tmp[ts_col].tolist() if ts_col is not None else None
                for idx, raw_s in enumerate(csi_vals):
                    try:
                        vals = parse_iq_string(raw_s)
                        if len(vals) < 128:
                            continue
                        rows_iq.append(vals[:128])
                        rows_ts.append(float(ts_vals[idx]) if ts_vals is not None else float(idx) / FS)
                    except Exception:
                        continue
                if len(rows_iq) >= 10:
                    arrs = np.asarray(rows_iq, dtype=np.float32)
                    ts_raw = np.asarray(rows_ts, dtype=np.float64)
                    amp_64 = np.sqrt(arrs[:, 0::2]**2 + arrs[:, 1::2]**2)
        except Exception:
            amp_64 = None

    if amp_64 is None:
        amp_64, ts_raw = doc_csi_tho_64(duong_dan)

    ts_raw, da_sua_ts = sua_timestamp_don_dieu(ts_raw)
    da_shift = kiem_tra_fftshift_chuan(amp_64)
    if da_shift:
        amp_64 = np.fft.fftshift(amp_64, axes=1)

    amp_47 = amp_64[:, SUBCARRIERS_47_CLEAN].copy()

    if bu_agc:
        pkt_mean = amp_47.mean(axis=1, keepdims=True)
        med_pkt = float(np.median(pkt_mean))
        amp_47 = amp_47 / np.maximum(pkt_mean, 1e-4) * max(med_pkt, 1e-4)

    return amp_47.astype(np.float32), ts_raw, da_sua_ts, da_shift


def chuan_hoa_cua_so_850(amp_47, ts_raw, target_len=TARGET_TIMESTEPS):
    if len(ts_raw) >= 10 and np.all(np.diff(ts_raw) >= 0) and (ts_raw[-1] > ts_raw[0]):
        _, u_idx = np.unique(ts_raw, return_index=True)
        if len(u_idx) >= 10:
            ts_u = ts_raw[u_idx]
            amp_u = amp_47[u_idx]
            so_luong = min(max(len(ts_u), target_len), 1000)
            ts_grid = np.linspace(ts_u[0], ts_u[-1], so_luong)
            idx_hi = np.clip(np.searchsorted(ts_u, ts_grid, side="right"), 1, len(ts_u) - 1)
            idx_lo = idx_hi - 1
            denom = np.maximum(ts_u[idx_hi] - ts_u[idx_lo], 1e-9)
            w = ((ts_grid - ts_u[idx_lo]) / denom).astype(np.float32)[:, None]
            amp_47 = amp_u[idx_lo] * (1.0 - w) + amp_u[idx_hi] * w

    so_dong = amp_47.shape[0]
    if so_dong >= target_len:
        cat_dau = (so_dong - target_len) // 2
        amp_850 = amp_47[cat_dau : cat_dau + target_len, :]
    else:
        thieu = target_len - so_dong
        amp_850 = np.pad(amp_47, ((thieu // 2, thieu - thieu // 2), (0, 0)), mode="edge")
    return amp_850.astype(np.float32)


def _adaptive_quiet_floor(x_1d, win=75):
    """Ước lượng sàn nhiễu phòng từ cửa sổ 1,5s yên tĩnh nhất toàn file + phân vị p15."""
    roll = uniform_filter1d(np.maximum(x_1d, 0.0), size=win, mode="nearest")
    q_win = float(np.min(roll[win // 2 : len(roll) - win // 2]))
    q_p15 = float(np.percentile(x_1d, 15))
    p95   = float(np.percentile(x_1d, 95))
    return max(0.5 * (q_win + q_p15), 0.015 * p95, 1e-4)


def _log_ssfr_adaptive(x_1d, win=75):
    floor = _adaptive_quiet_floor(x_1d, win=win)
    return np.log1p(np.maximum(x_1d, 0.0) / floor).astype(np.float32)


def _safe_z1d(x):
    m = float(np.mean(x))
    s = float(np.std(x))
    return ((x - m) / max(s, 1e-5)).astype(np.float32)


def _cosine_dissim_lag(X, lag, quiet_norm_floor):
    out = np.zeros(X.shape[0], dtype=np.float32)
    A = X[lag:]
    B = X[:-lag]
    dot = np.sum(A * B, axis=1)
    na = np.linalg.norm(A, axis=1)
    nb = np.linalg.norm(B, axis=1)
    fl = max(quiet_norm_floor * 1.5, 1e-4)
    sim = (dot + fl * fl) / (np.sqrt(na * na + fl * fl) * np.sqrt(nb * nb + fl * fl))
    out[lag:] = np.clip(1.0 - sim, 0.0, 2.0)
    return out


def _fast_pca_top_k(X, k=4):
    C = X.T @ X
    eigvals, eigvecs = np.linalg.eigh(C)
    idx = np.argsort(eigvals)[::-1]
    all_vals = np.maximum(eigvals[idx], 0.0)
    top_vals = all_vals[:k]
    top_vecs = eigvecs[:, idx[:k]]
    pcs = X @ top_vecs
    return pcs.astype(np.float32), top_vals.astype(np.float32), all_vals.astype(np.float32)


def _sliding_svd_batched(X, win=50, stride=15):
    """Local Sliding-Window SVD vector hóa: 100% bất biến thứ tự, dấu pha và phép xoay trực giao 47 sóng mang."""
    T, _ = X.shape
    starts = np.arange(0, T - win + 1, stride)
    idx = starts[:, None] + np.arange(win)[None, :]
    W = X[idx]
    W = W - W.mean(axis=1, keepdims=True)
    G = np.einsum("nws,nwt->nst", W, W, optimize=True)
    ev = np.maximum(np.linalg.eigvalsh(G), 0.0)
    pw = ev[:, ::-1]
    sv = np.sqrt(pw)
    tot = np.sum(pw, axis=1, keepdims=True) + 1e-8
    p10 = pw[:, :10] / tot
    s_ent = (-np.sum(p10 * np.log(p10 + 1e-8), axis=1) / np.log(10.0)).astype(np.float32)
    centers = starts + win * 0.5
    grid = np.arange(T, dtype=np.float32)
    return (
        np.interp(grid, centers, sv[:, 0]).astype(np.float32),
        np.interp(grid, centers, sv[:, 1]).astype(np.float32),
        np.interp(grid, centers, sv[:, 2]).astype(np.float32),
        np.interp(grid, centers, s_ent).astype(np.float32),
    )


def trich_xuat_dac_trung_v20(amp_850):
    # 1. Lọc nhiễu 3 tầng không trễ pha (Hampel -> Savitzky-Golay -> Butterworth 10 Hz)
    med = median_filter(amp_850, size=(7, 1), mode="nearest")
    diff = np.abs(amp_850 - med)
    mad = median_filter(diff, size=(7, 1), mode="nearest")
    amp_hampel = np.where(diff > 3.0 * 1.4826 * (mad + 1e-6), med, amp_850)

    amp_sg = savgol_filter(amp_hampel, window_length=11, polyorder=3, axis=0)
    amp_clean = filtfilt(B_LOW10, A_LOW10, amp_sg, axis=0).astype(np.float32)

    # 2. Dò thích nghi: Nền tư thế trước sự kiện (pre), Sàn nhiễu yên tĩnh nhất toàn file (q), Tư thế kết thúc (post)
    d1_raw0 = np.zeros_like(amp_clean)
    d1_raw0[1:] = amp_clean[1:] - amp_clean[:-1]
    inst_vel0 = np.sqrt(np.mean(d1_raw0 ** 2, axis=1) + 1e-10)
    roll_vel0 = uniform_filter1d(inst_vel0, size=60, mode="nearest")

    event_center0 = int(40 + np.argmax(roll_vel0[40 : TARGET_TIMESTEPS - 40]))

    pre_search_end = int(np.clip(max(120, min(event_center0 - 30, 260)), 70, 300))
    pre_quiet_idx = int(30 + np.argmin(roll_vel0[30 : pre_search_end]))
    pre_lo, pre_hi = max(0, pre_quiet_idx - 30), min(TARGET_TIMESTEPS, pre_quiet_idx + 30)
    med_pre = np.median(amp_clean[pre_lo:pre_hi, :], axis=0, keepdims=True)

    roll_vel75 = uniform_filter1d(inst_vel0, size=75, mode="nearest")
    q_all_idx = int(38 + np.argmin(roll_vel75[38 : TARGET_TIMESTEPS - 38]))
    q_lo, q_hi = max(0, q_all_idx - 37), min(TARGET_TIMESTEPS, q_all_idx + 38)

    post_search_start = max(TARGET_TIMESTEPS - 250, min(event_center0 + 40, TARGET_TIMESTEPS - 90))
    post_quiet_idx = int(post_search_start + np.argmin(roll_vel0[post_search_start : TARGET_TIMESTEPS - 30]))
    post_lo, post_hi = max(0, post_quiet_idx - 30), min(TARGET_TIMESTEPS, post_quiet_idx + 30)

    amp_c = (amp_clean - med_pre).astype(np.float32)

    q_seg = amp_clean[q_lo:q_hi, :] - np.median(amp_clean[q_lo:q_hi, :], axis=0, keepdims=True)
    quiet_rms_floor = max(float(np.sqrt(np.mean(q_seg ** 2))), 0.015 * float(np.sqrt(np.mean(amp_c ** 2))), 1e-4)
    X_snr = (amp_c / quiet_rms_floor).astype(np.float32)

    frob = max(float(np.sqrt(np.mean(amp_c ** 2))), 1e-5)
    X = (amp_c / frob).astype(np.float32)
    quiet_norm_X = float(np.median(np.linalg.norm(X[q_lo:q_hi], axis=1)))

    # ---- NHÓM A (16 kênh): Động học Adaptive-SSFR, DeFall AC, Chiếu Tư thế p_net, Trực giao & Thứ tự Q25..90 ----
    d1_snr = np.zeros_like(X_snr)
    d1_snr[1:] = X_snr[1:] - X_snr[:-1]
    d2_snr = np.zeros_like(X_snr)
    d2_snr[2:] = d1_snr[2:] - d1_snr[1:-1]

    vel_raw  = np.sqrt(np.mean(d1_snr ** 2, axis=1) + 1e-10)
    acc_raw  = np.sqrt(np.mean(d2_snr ** 2, axis=1) + 1e-10)
    disp_raw = np.sqrt(np.mean(X_snr ** 2, axis=1) + 1e-10)

    vel_ssfr  = _log_ssfr_adaptive(vel_raw)
    acc_ssfr  = _log_ssfr_adaptive(acc_raw)
    disp_ssfr = _log_ssfr_adaptive(disp_raw)

    disp_frob = np.sqrt(np.mean(X ** 2, axis=1) + 1e-10)
    disp_smooth = uniform_filter1d(disp_frob, size=15, mode="nearest")
    d_disp = np.zeros_like(disp_smooth)
    d_disp[1:] = disp_smooth[1:] - disp_smooth[:-1]

    ac_short = _cosine_dissim_lag(X, 3, quiet_norm_X)
    ac_med   = _cosine_dissim_lag(X, 10, quiet_norm_X)
    ac_long  = _cosine_dissim_lag(X, 50, quiet_norm_X)

    post_vec = np.median(X[post_lo:post_hi, :], axis=0)
    post_norm2 = float(np.sum(post_vec * post_vec))
    proj_net = np.clip((X @ post_vec) / max(post_norm2, 0.05), -2.5, 3.5).astype(np.float32)
    if post_norm2 > 1e-4:
        u_post = post_vec / np.sqrt(post_norm2)
        ortho_mat = X - np.outer(X @ u_post, u_post)
    else:
        ortho_mat = X
    ortho_energy = np.sqrt(np.mean(ortho_mat ** 2, axis=1) + 1e-10).astype(np.float32)

    abs_X = np.abs(X)
    q25_disp, q50_disp, q75_disp, q90_disp = np.percentile(abs_X, [25, 50, 75, 90], axis=1).astype(np.float32)
    q90_vel_ssfr = _log_ssfr_adaptive(np.percentile(np.abs(d1_snr), 90, axis=1).astype(np.float32))

    quiet_vel_sc = np.median(np.abs(d1_snr[q_lo:q_hi, :]), axis=0, keepdims=True) * 1.4826
    vel_thresh = np.maximum(quiet_vel_sc * 3.0, float(np.median(quiet_vel_sc)) * 1.5 + 1e-4)
    active_frac = uniform_filter1d(np.mean((np.abs(d1_snr) > vel_thresh).astype(np.float32), axis=1), size=9, mode="nearest")

    vel_roll = uniform_filter1d(vel_raw, size=25, mode="nearest")
    vel_ratio = vel_roll / max(float(np.percentile(vel_roll, 98)), 1e-5)

    ch_A = np.stack([
        vel_ssfr, acc_ssfr, disp_ssfr, _safe_z1d(d_disp),
        ac_short, ac_med, ac_long,
        proj_net, ortho_energy,
        q25_disp, q50_disp, q75_disp, q90_disp,
        q90_vel_ssfr, (active_frac * 2.0 - 1.0), np.clip(vel_ratio, 0.0, 2.0) - 0.5,
    ], axis=0).astype(np.float32)

    # ---- NHÓM B (16 kênh): 4 dải tần Adaptive-SSFR + Q90 + Tỷ số + 4 kênh Local Sliding SVD ----
    b1_s = filtfilt(B_B1, A_B1, X_snr, axis=0).astype(np.float32)
    b2_s = filtfilt(B_B2, A_B2, X_snr, axis=0).astype(np.float32)
    b3_s = filtfilt(B_B3, A_B3, X_snr, axis=0).astype(np.float32)
    b4_s = (X_snr - b1_s - b2_s - b3_s).astype(np.float32)

    e1 = uniform_filter1d(np.sqrt(np.mean(b1_s ** 2, axis=1) + 1e-10), size=11, mode="nearest")
    e2 = uniform_filter1d(np.sqrt(np.mean(b2_s ** 2, axis=1) + 1e-10), size=15, mode="nearest")
    e3 = uniform_filter1d(np.sqrt(np.mean(b3_s ** 2, axis=1) + 1e-10), size=21, mode="nearest")
    e4 = uniform_filter1d(np.sqrt(np.mean(b4_s ** 2, axis=1) + 1e-10), size=25, mode="nearest")

    e1_ssfr, e2_ssfr, e3_ssfr, e4_ssfr = _log_ssfr_adaptive(e1), _log_ssfr_adaptive(e2), _log_ssfr_adaptive(e3), _log_ssfr_adaptive(e4)
    q90_b1 = _log_ssfr_adaptive(uniform_filter1d(np.percentile(np.abs(b1_s), 90, axis=1).astype(np.float32), size=11, mode="nearest"))
    q90_b2 = _log_ssfr_adaptive(uniform_filter1d(np.percentile(np.abs(b2_s), 90, axis=1).astype(np.float32), size=15, mode="nearest"))

    e_sum = e1 + e2 + e3 + e4 + 1e-6
    r1, r2, r3, r4 = e1 / e_sum, e2 / e_sum, e3 / e_sum, e4 / e_sum
    dyn_vs_stat  = np.log((e1 + e2 + 1e-5) / (e3 + e4 + 1e-5))
    hard_vs_soft = np.log((e1 + 1e-5) / (e2 + 1e-5))

    svd_s1, svd_s2, svd_s3, svd_ent = _sliding_svd_batched(X, win=50, stride=15)

    ch_B = np.stack([
        e1_ssfr, e2_ssfr, e3_ssfr, e4_ssfr,
        q90_b1, q90_b2,
        r1, r2, r3, r4,
        dyn_vs_stat, hard_vs_soft,
        svd_s1, svd_s2, svd_s3, svd_ent,
    ], axis=0).astype(np.float32)

    # ---- NHÓM C (24 kênh): CARM/FallDeFi PCA-STFT (Adaptive p15 Floor) + PBC + Entropy + Flux + PC1..4 ----
    pcs, top_eigs, all_eigs = _fast_pca_top_k(X, k=4)
    pc_weights = top_eigs / max(float(np.sum(top_eigs)), 1e-8)

    spec_accum = None
    f_bins, t_bins = None, None
    for k in range(4):
        f_bins, t_bins, Zxx = stft(pcs[:, k], fs=FS, nperseg=64, noverlap=56, window="hann", boundary="zeros")
        pwr = (np.abs(Zxx) ** 2).astype(np.float32)
        spec_accum = (pc_weights[k] * pwr) if spec_accum is None else (spec_accum + pc_weights[k] * pwr)

    spec_14 = spec_accum[:14, :]
    spec_floor = np.maximum(
        np.percentile(spec_14, 15, axis=1, keepdims=True),
        0.005 * np.percentile(spec_14, 95, axis=1, keepdims=True),
    ) + 1e-7
    spec_ssfr_raw = np.log1p(spec_14 / spec_floor)

    pbc_raw = np.sum(spec_14[2:13, :], axis=0)
    pbc_floor = max(float(np.percentile(pbc_raw, 15)), 0.005 * float(np.percentile(pbc_raw, 95))) + 1e-7
    pbc_ssfr_raw = np.log1p(pbc_raw / pbc_floor)

    freqs_ac = f_bins[1:14, None].astype(np.float32)
    spec_ac = spec_14[1:14, :]
    spec_ac_sum = np.sum(spec_ac, axis=0) + 1e-8
    centroid_raw = np.sum(freqs_ac * spec_ac, axis=0) / spec_ac_sum / 10.0

    p_dist = spec_ac / spec_ac_sum[None, :]
    spec_ent_raw = -np.sum(p_dist * np.log(p_dist + 1e-8), axis=0) / np.log(13.0)

    spec_flux_raw = np.zeros(spec_ac.shape[1], dtype=np.float32)
    spec_flux_raw[1:] = np.sum(np.maximum(spec_ssfr_raw[1:, 1:] - spec_ssfr_raw[1:, :-1], 0.0), axis=0)

    t_target = np.linspace(t_bins[0], t_bins[-1], TARGET_TIMESTEPS)
    spec_interp = np.empty((14, TARGET_TIMESTEPS), dtype=np.float32)
    for fi in range(14):
        spec_interp[fi] = np.interp(t_target, t_bins, spec_ssfr_raw[fi])

    pbc_interp  = np.interp(t_target, t_bins, pbc_ssfr_raw).astype(np.float32)
    cent_interp = np.interp(t_target, t_bins, centroid_raw).astype(np.float32)
    ent_interp  = np.interp(t_target, t_bins, spec_ent_raw).astype(np.float32)
    flux_interp = np.interp(t_target, t_bins, spec_flux_raw).astype(np.float32)

    pc_extra = []
    for k in range(2):
        s = pcs[:, k]
        delta = float(np.mean(s[post_lo:post_hi]) - np.mean(s[pre_lo:pre_hi]))
        sgn = 1.0 if delta >= 0.0 else -1.0
        pc_extra.append(_safe_z1d(sgn * s))
    for k in range(4):
        pc_extra.append(uniform_filter1d(np.abs(pcs[:, k]), size=15, mode="nearest").astype(np.float32))
    ch_PC = np.stack(pc_extra, axis=0).astype(np.float32)

    ch_C = np.concatenate([
        spec_interp,
        pbc_interp[None, :], cent_interp[None, :], ent_interp[None, :], flux_interp[None, :],
        ch_PC,
    ], axis=0).astype(np.float32)

    seq_56 = np.concatenate([ch_A, ch_B, ch_C], axis=0).astype(np.float32)

    # Tâm sự kiện chuẩn (phục vụ Event-Aligned Mixup)
    event_center = int(50 + np.argmax(vel_roll[50 : TARGET_TIMESTEPS - 50]))

    # ---- BỘ 32 ĐẶC TRƯNG VẬT LÝ TOÀN CỤC (Nhánh 2) ----
    vel_peak = float(np.max(vel_raw[30:-30]))
    vel_rms  = max(float(np.sqrt(np.mean(vel_raw[30:-30] ** 2))), 1e-6)
    vel_crest = vel_peak / vel_rms
    vel_kurt  = float(np.mean(((vel_raw - np.mean(vel_raw)) / max(float(np.std(vel_raw)), 1e-6)) ** 4))

    act_dur_frac   = float(np.mean(vel_roll > 0.30 * max(float(np.max(vel_roll)), 1e-6)))
    tail_vel_ratio = float(np.mean(vel_raw[-175:])) / max(vel_peak, 1e-6)
    pre_vel_ratio  = float(np.mean(vel_raw[:120])) / max(vel_peak, 1e-6)
    tail_disp_ssfr = float(np.log1p(np.median(disp_raw[post_lo:post_hi]) / _adaptive_quiet_floor(disp_raw)))

    pre_win  = vel_raw[max(0, event_center - 75) : max(1, event_center)]
    post_win = vel_raw[min(TARGET_TIMESTEPS - 1, event_center + 1) : min(TARGET_TIMESTEPS, event_center + 76)]
    asym_ratio = float(np.log((np.mean(pre_win) + 1e-5) / (np.mean(post_win) + 1e-5)))

    proj_overshoot   = float(np.max(proj_net) - 1.0)
    proj_peak_speed  = float(np.max(np.abs(np.diff(uniform_filter1d(proj_net, size=9, mode="nearest")))))
    ortho_peak       = float(np.max(ortho_energy))
    ortho_mean_ratio = float(np.mean(ortho_energy) / max(np.sqrt(post_norm2 / 47.0), 0.1))

    svd_s1_peak    = float(np.max(svd_s1))
    svd_s2_peak    = float(np.max(svd_s2))
    svd_ratio_peak = float(svd_s2[event_center] / max(svd_s1[event_center], 1e-5))
    svd_ent_mean   = float(np.mean(svd_ent))

    e1_t, e2_t, e3_t, e4_t = float(np.mean(e1)), float(np.mean(e2)), float(np.mean(e3)), float(np.mean(e4))
    et = e1_t + e2_t + e3_t + e4_t + 1e-6
    eig_sum = max(float(np.sum(all_eigs)), 1e-8)

    glob_32 = np.array([
        float(np.max(vel_ssfr[30:-30])),
        float(np.percentile(vel_ssfr[30:-30], 95)),
        float(np.max(acc_ssfr[30:-30])),
        float(np.max(disp_ssfr[30:-30])),
        tail_disp_ssfr,
        vel_crest,
        np.log1p(max(vel_kurt, 0.0)),
        act_dur_frac,
        tail_vel_ratio,
        pre_vel_ratio,
        asym_ratio,
        proj_overshoot,
        proj_peak_speed,
        ortho_peak,
        np.log1p(max(ortho_mean_ratio, 0.0)),
        svd_s1_peak,
        svd_s2_peak,
        svd_ratio_peak,
        svd_ent_mean,
        float(np.max(e1_ssfr[30:-30])),
        float(np.max(e2_ssfr[30:-30])),
        float(np.max(e3_ssfr[30:-30])),
        e1_t / et, e2_t / et, e3_t / et, e4_t / et,
        float(np.max(pbc_interp[30:-30])),
        float(np.max(flux_interp[30:-30])),
        float(np.mean(cent_interp)),
        float(np.mean(ent_interp)),
        float(np.max(ac_short[30:-30])),
        float(all_eigs[0] / eig_sum),
    ], dtype=np.float32)

    return seq_56, glob_32, event_center


