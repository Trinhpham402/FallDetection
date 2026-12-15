"""Extracted from Kiên v13 notebook; no training or dataset loading."""
import numpy as np
from scipy.signal import butter, filtfilt, savgol_filter
from scipy.ndimage import median_filter

NULL_PILOT_INDICES = {0, 1, 2, 3, 4, 5, 11, 25, 31, 32, 33, 39, 53, 60, 61, 62, 63}
SUBCARRIERS_47_CLEAN = sorted(list(set(range(64)) - NULL_PILOT_INDICES))
TARGET_TIMESTEPS = 850  # 850 bước thời gian = 17 giây tại fs = 50 Hz

nyq = 0.5 * 50.0
B_LOW6, A_LOW6 = butter(3, 6.0 / nyq, btype="low", analog=False)
B_IMF1, A_IMF1 = butter(3, [3.0 / nyq, 8.0 / nyq], btype="band", analog=False)
B_IMF2, A_IMF2 = butter(3, [1.2 / nyq, 3.0 / nyq], btype="band", analog=False)
B_IMF3, A_IMF3 = butter(3, [0.2 / nyq, 1.2 / nyq], btype="band", analog=False)

def xu_ly_nhieu_chuan_bai_bao_47x850(amp_raw_64, ts_raw, target_len=850):
    amp_47 = amp_raw_64[:, SUBCARRIERS_47_CLEAN].copy()

    # Nội suy tuyến tính theo cột Timestamp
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

    # Bộ lọc Hampel khử gai nhiễu đột biến
    med = median_filter(amp_850, size=(7, 1), mode="nearest")
    diff = np.abs(amp_850 - med)
    mad = median_filter(diff, size=(7, 1), mode="nearest")
    amp_hampel = np.where(diff > 3.0 * 1.4826 * (mad + 1e-6), med, amp_850)

    # Làm mượt Savitzky-Golay + Butterworth Low-Pass 6.0 Hz
    amp_sg = savgol_filter(amp_hampel, window_length=11, polyorder=3, axis=0)
    amp_clean = filtfilt(B_LOW6, A_LOW6, amp_sg, axis=0).astype(np.float32)

    # Khử mức nền tĩnh và chuẩn hóa Z-Score nội mẫu
    med_col = np.median(amp_clean[:180, :], axis=0, keepdims=True)
    amp_centered = amp_clean - med_col
    std_sample = float(np.std(amp_centered))
    amp_norm = amp_centered / max(std_sample, 1e-4)
    return amp_norm.astype(np.float32)

def phan_ra_imf_3_dai_tan(amp_norm_850x47):
    imf1 = filtfilt(B_IMF1, A_IMF1, amp_norm_850x47, axis=0).astype(np.float32)
    imf2 = filtfilt(B_IMF2, A_IMF2, amp_norm_850x47, axis=0).astype(np.float32)
    imf3 = (amp_norm_850x47 - imf1 - imf2).astype(np.float32)
    return np.stack([imf1.T, imf2.T, imf3.T], axis=0)


def make_input(amp,ts,means,stds):
    # Keep train statistics; remove singleton axes only (no recomputation).
    means = np.squeeze(np.asarray(means, dtype=np.float32))
    stds = np.squeeze(np.asarray(stds, dtype=np.float32))
    if means.shape != (3,47) or stds.shape != (3,47):
        raise ValueError('Expected mean/std shape (3,47)')
    if not np.isfinite(means).all() or not np.isfinite(stds).all() or (stds <= 0).any():
        raise ValueError('Invalid train statistics')
    bands = phan_ra_imf_3_dai_tan(xu_ly_nhieu_chuan_bai_bao_47x850(amp,ts))
    bands = (bands - means[:,:,None]) / stds[:,:,None]
    a,b,c=bands
    x=np.concatenate([a+b+c,a+b,c],axis=0).astype(np.float32)
    if x.shape != (141,850) or not np.isfinite(x).all():
        raise ValueError('Invalid model input')
    return x
