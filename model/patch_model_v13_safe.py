"""One-time, reversible patch for Kiên v13 model loader.

Run inside C:\\FlutterProjects\\CSI_AI_Starter:
    .\\.venv\\Scripts\\python.exe patch_model_v13_safe.py

Only touches model_v13.py; creates model_v13.py.before_safe_load.py.
"""
from pathlib import Path
import shutil
import sys

p = Path(__file__).resolve().parent / "model_v13.py"
backup = p.with_name("model_v13.py.before_safe_load.py")
if not p.is_file():
    sys.exit(f"KHONG TIM THAY: {p}\nHay de script nay cung thu muc voi model_v13.py")
text = p.read_text(encoding="utf-8")
old = "def load_ensemble(path):\n    ckpt=torch.load(path,map_location='cpu',weights_only=True)"
new = '''def load_ensemble(path):
    # Chi cho phep cac kieu NumPy can thiet voi checkpoint do Kien cung cap.
    # Giu weights_only=True, khong tat co che bao ve cua PyTorch.
    import numpy as np
    from numpy._core.multiarray import _reconstruct
    allowed = [
        _reconstruct, np.ndarray, np.dtype,
        np.dtypes.Float64DType, np.dtypes.Float32DType, np.dtypes.Int64DType,
    ]
    with torch.serialization.safe_globals(allowed):
        ckpt = torch.load(path, map_location='cpu', weights_only=True)'''
if new in text:
    print("Model da duoc cap nhat truoc do. Khong thay doi gi.")
    sys.exit(0)
if old not in text:
    sys.exit("DUNG LAI: model_v13.py khac ban goc; chua sua gi. Gui noi dung ham load_ensemble de kiem tra.")
if backup.exists():
    sys.exit(f"DUNG LAI: file backup da ton tai: {backup}. Chua thay doi gi.")
shutil.copy2(p, backup)
try:
    p.write_text(text.replace(old, new, 1), encoding="utf-8")
    import ast
    ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
except Exception:
    shutil.copy2(backup, p)
    raise
print("DA CAP NHAT:", p)
print("DA SAO LUU:", backup)
print("Giu weights_only=True; safe globals chi co hieu luc trong ham load_ensemble.")
