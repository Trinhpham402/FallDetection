"""Fix only singleton axes in Kiên v13 train statistics for CSI_AI_Starter.

Usage: .\\.venv\\Scripts\\python.exe .\\fix_stats_shape.py
"""
from pathlib import Path
from datetime import datetime
import shutil
import sys
import numpy as np

ROOT = Path(__file__).resolve().parent
STATS = ROOT / "models" / "train_stats_v13.npz"
PREPROCESS = ROOT / "preprocess_v13.py"
MARKER = "    # Keep train statistics; remove singleton axes only (no recomputation).\n"


def main():
    if not STATS.is_file() or not PREPROCESS.is_file():
        sys.exit("ERROR: Expected models/train_stats_v13.npz and preprocess_v13.py next to this script.")
    with np.load(STATS, allow_pickle=False) as data:
        required = ("train_means_3", "train_stds_3")
        if not all(k in data for k in required):
            sys.exit("ERROR: NPZ missing train_means_3/train_stds_3; no files changed.")
        means = data["train_means_3"]
        stds = data["train_stds_3"]
    print("Original means shape:", means.shape)
    print("Original stds shape: ", stds.shape)
    if np.squeeze(means).shape != (3, 47) or np.squeeze(stds).shape != (3, 47):
        sys.exit("ERROR: Removing singleton axes will NOT yield (3,47). No files changed. Share shapes with ChatGPT.")
    if not np.isfinite(means).all() or not np.isfinite(stds).all() or (stds <= 0).any():
        sys.exit("ERROR: Invalid train statistics; no files changed.")
    source = PREPROCESS.read_text(encoding="utf-8")
    if MARKER in source:
        print("Already patched. No action needed.")
        return
    line = "def make_input(amp,ts,means,stds):\n"
    if source.count(line) != 1:
        sys.exit("ERROR: Expected function signature not found exactly once; no files changed.")
    new_code = (
        line + MARKER + "    means = np.squeeze(np.asarray(means, dtype=np.float32))\n"
        + "    stds = np.squeeze(np.asarray(stds, dtype=np.float32))\n"
    )
    backup = PREPROCESS.with_name("preprocess_v13.py.backup_" + datetime.now().strftime("%Y%m%d_%H%M%S"))
    shutil.copy2(PREPROCESS, backup)
    PREPROCESS.write_text(source.replace(line, new_code, 1), encoding="utf-8")
    print("SUCCESS: Patched", PREPROCESS.name)
    print("Backup:", backup.name)
    print("Normalized shapes:", np.squeeze(means).shape, np.squeeze(stds).shape)
    print("Values unchanged; checkpoint and NPZ were NOT edited.")


if __name__ == "__main__":
    main()
