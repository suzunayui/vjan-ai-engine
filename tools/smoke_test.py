"""Synthetic inference and authenticated HTTP smoke test; contains no game logs."""
from pathlib import Path
import json
import sys
import threading
import urllib.error
import urllib.request

runtime = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(runtime))
from backend import Service, server_for
import numpy as np
service = Service('cpu')
assert service.torch.version.cuda is None
for name in ('298k', '582500'):
    engine = service.engine(name)
    obs = np.zeros((1, 1012, 34), dtype=np.float32)
    mask = np.zeros((1, 46), dtype=np.bool_)
    mask[0, :34] = True
    actions, *_ = engine.react_batch(obs, mask, None)
    assert mask[0, actions[0]]
server = server_for(service, 0)
threading.Thread(target=server.serve_forever, daemon=True).start()
try:
    url = f'http://127.0.0.1:{server.server_port}/v1/status'
    try:
        urllib.request.urlopen(url)
        raise AssertionError('unauthenticated request accepted')
    except urllib.error.HTTPError as exc:
        assert exc.code == 401
    request = urllib.request.Request(url, headers={'Authorization': 'Bearer ' + service.token})
    with urllib.request.urlopen(request) as response:
        assert set(json.load(response)['loaded_models']) == {'298k', '582500'}
finally:
    server.shutdown()
    server.server_close()
print('SMOKE_TEST_PASSED: two CPU models and authenticated HTTP')
