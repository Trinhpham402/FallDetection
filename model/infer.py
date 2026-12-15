"""Run v13 on one RX from a real capture. Do not use fabricated weights."""
import argparse,hashlib,json,os,uuid
from datetime import datetime,timezone
from pathlib import Path
from check_csv import read_csv,report

def sha256(path):
    with open(path,'rb') as f:
        h=hashlib.sha256()
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
        return h.hexdigest()

def predict(path,node,weights,stats,models=None):
    import numpy as np
    import torch
    from model_v13 import load_ensemble,tinh_xac_suat_nga
    from preprocess_v13 import make_input
    groups=read_csv(path)
    if node not in groups:raise ValueError(f'RX{node} missing from CSV')
    rows=groups[node]; quality=report(rows)
    if len(rows)<10 or quality['non_increasing_timestamps'] or len(quality['macs'])!=1:
        raise ValueError(f'Cannot process data: {quality}')
    # Provisional engineering gate, not a validated medical/model threshold.
    if not (15<=quality['span_s']<=18 and 45<=quality['estimated_hz']<=55):
        raise ValueError(f'Capture outside provisional 17s/50Hz gate: {quality}. Confirm capture settings with Trinh/Kien; no automatic resampling workaround.')
    with np.load(stats,allow_pickle=False) as z:
        means=z['train_means_3'].astype(np.float32); stds=z['train_stds_3'].astype(np.float32)
        threshold=float(z['threshold']); expected=str(z['checkpoint_sha256'].item())
    if sha256(weights)!=expected:raise ValueError('Stats/checkpoint SHA256 mismatch')
    if not 0<=threshold<=1:raise ValueError('Invalid threshold')
    ts=np.array([r[0] for r in rows],dtype=np.float64)
    iq=np.array([r[3] for r in rows],dtype=np.float32)
    amp=np.sqrt(iq[:,0::2]**2+iq[:,1::2]**2)
    x=make_input(amp,ts,means,stds)
    models=models or load_ensemble(weights)
    with torch.inference_mode():
        scores=[float(tinh_xac_suat_nga(*m(torch.from_numpy(x[None]))).item()) for m in models]
    score=sum(scores)/len(scores)
    if not np.isfinite(score):raise ValueError('Invalid model score')
    pred=int(score>=threshold)
    return {'prediction':pred,'label':'fall' if pred else 'normal','timestamp':datetime.now(timezone.utc).isoformat(),'source':'replay','device_id':'ROOM-01','node_id':node,'event_id':str(uuid.uuid4()),'fall_probability':score,'threshold':threshold,'capture_file':Path(path).name,'quality':quality}

def publish(result,path):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_name(path.name+'.tmp')
    temp.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8');os.replace(temp,path)

def main():
    p=argparse.ArgumentParser();p.add_argument('csv');p.add_argument('--node',type=int,choices=[1,2],required=True);p.add_argument('--weights',default='models/My_CNN_BiLSTM_Optimal_Weights.pth');p.add_argument('--stats',default='models/train_stats_v13.npz');p.add_argument('--out',default='state/latest.json');a=p.parse_args()
    result=predict(a.csv,a.node,a.weights,a.stats);publish(result,a.out);print(json.dumps(result,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
