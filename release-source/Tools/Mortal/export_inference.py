"""Drop training-only optimizer state; preserve inference tensors exactly."""
import hashlib
import json
from pathlib import Path
import torch

work=Path(__file__).resolve().parents[2]/'.validation/Mortal'
report=[]
for name in ['298k','582500']:
    source=work/f'models/mortal_{name}.pth'
    state=torch.load(source,weights_only=True,map_location='cpu')
    compact={key:state[key] for key in ['mortal','current_dqn','config','steps']}
    target=work/f'models/mortal_{name}_inference.pth'
    torch.save(compact,target)
    checked=torch.load(target,weights_only=True,map_location='cpu')
    for key in ['mortal','current_dqn']:
        assert state[key].keys()==checked[key].keys()
        assert all(torch.equal(value,checked[key][param]) for param,value in state[key].items())
    report.append({'model':name,'original_bytes':source.stat().st_size,
                   'inference_bytes':target.stat().st_size,
                   'sha256':hashlib.sha256(target.read_bytes()).hexdigest(),
                   'inference_tensors_identical':True})
(work/'results/export.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
print(json.dumps(report,indent=2))
