"""One actual hardware capture then inference. Not a gap-free streaming monitor."""
import argparse,json,subprocess,sys,uuid
from pathlib import Path
from infer import predict,publish

def main():
    p=argparse.ArgumentParser();p.add_argument('--repo',required=True);p.add_argument('--node',type=int,choices=[1,2],required=True);p.add_argument('--weights',default='models/My_CNN_BiLSTM_Optimal_Weights.pth');p.add_argument('--stats',default='models/train_stats_v13.npz');p.add_argument('--out',default='state/latest.json');p.add_argument('--countdown',type=int,default=5);a=p.parse_args()
    # Fail early on missing model; do not capture if inputs unavailable.
    from model_v13 import load_ensemble
    from infer import sha256
    import numpy as np
    with np.load(a.stats,allow_pickle=False) as z:
        if str(z['weights_sha256'].item())!=sha256(a.weights):raise ValueError('Stats/checkpoint mismatch')
    models=load_ensemble(a.weights)
    collector=Path(a.repo).resolve()/'firmware/host/collector.py'
    capture=Path('captures')/f'trial_{uuid.uuid4().hex}.csv'
    subprocess.run([sys.executable,str(collector),'--bind','0.0.0.0','--port','5005','--out',str(capture),'--countdown',str(a.countdown)],check=True)
    result=predict(capture,a.node,a.weights,a.stats,models=models);result['source']='live';result['capture_mode']='single_17s_trial';publish(result,a.out);print(json.dumps(result,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
