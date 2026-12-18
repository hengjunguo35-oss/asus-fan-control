import sys, time, json, urllib.request, threading
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from asusfan import AtkAcpi
from asusfan.nvidia import NvmlReader
a = AtkAcpi(); n = NvmlReader()
res = {}
def ask():
    body = json.dumps({"model": "qwen3.5:4b", "prompt": "请用不少于600字详细说明夏天的风从海洋吹向陆地时发生了什么，并谈谈它对城市生活的影响。", "stream": False, "options": {"num_predict": 160}}).encode('utf-8')
    req = urllib.request.Request('http://127.0.0.1:11434/api/generate', data=body, headers={'Content-Type': 'application/json'})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            data = json.loads(r.read().decode('utf-8'))
        res['ok'] = True; res['eval_count'] = data.get('eval_count'); res['eval_duration'] = data.get('eval_duration'); res['wall'] = time.time() - t0
    except Exception as e:
        res['ok'] = False; res['error'] = repr(e); res['wall'] = time.time() - t0
th = threading.Thread(target=ask, daemon=True); th.start()
start = time.time()
for i in range(45):
    print(f'+{time.time()-start:4.1f}s cpuFan={(a.read_fan_units("cpu") or 0)*100} gpuFan={(a.read_fan_units("gpu") or 0)*100} cpuT={a.read_cpu_temp()} gpuT={n.temperature()} genDone={not th.is_alive()}', flush=True)
    if not th.is_alive() and i > 8 and time.time() - start > 18:
        break
    time.sleep(1)
th.join(timeout=5)
print('generation result:', {k: (round(v,2) if isinstance(v,float) else v) for k,v in res.items()})
time.sleep(1)
for i in range(12):
    print(f'post+{i}s cpuFan={(a.read_fan_units("cpu") or 0)*100} gpuFan={(a.read_fan_units("gpu") or 0)*100} cpuT={a.read_cpu_temp()} gpuT={n.temperature()}', flush=True)
    time.sleep(1)
a.close(); n.close()
