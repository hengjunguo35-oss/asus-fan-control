import sys, time, json, urllib.request, threading
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from asusfan import AtkAcpi
from asusfan.nvidia import NvmlReader
a = AtkAcpi(); n = NvmlReader()
res = {}
def ask():
    body = json.dumps({"model": "qwen3.5:4b", "prompt": "请写一篇不少于2000字的科普长文，详细讲解海洋、大气环流、季风、热岛效应与城市通风走廊之间的关系，要求结构完整、例子丰富。", "stream": False, "options": {"num_predict": 900}}).encode('utf-8')
    req = urllib.request.Request('http://127.0.0.1:11434/api/generate', data=body, headers={'Content-Type': 'application/json'})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=240) as r:
            data = json.loads(r.read().decode('utf-8'))
        res.update(ok=True, eval_count=data.get('eval_count'), eval_duration=data.get('eval_duration'), wall=time.time()-t0)
    except Exception as e:
        res.update(ok=False, error=repr(e), wall=time.time()-t0)
th = threading.Thread(target=ask, daemon=True); th.start()
start = time.time(); max_gpu = 0; max_fan = 0
for i in range(70):
    cf = (a.read_fan_units('cpu') or 0) * 100; gf = (a.read_fan_units('gpu') or 0) * 100; ct = a.read_cpu_temp(); gt = n.temperature() or 0
    max_gpu = max(max_gpu, gt); max_fan = max(max_fan, gf)
    print(f'+{time.time()-start:4.1f}s cpuFan={cf} gpuFan={gf} cpuT={ct} gpuT={gt} genDone={not th.is_alive()}', flush=True)
    if not th.is_alive() and i > 10 and time.time() - start > 20:
        break
    if gt >= 80:
        print('ABORT: GPU temp >= 80 while fan still off? fan=', gf, flush=True)
        break
    time.sleep(1)
th.join(timeout=5)
print('generation:', {k:(round(v,2) if isinstance(v,float) else v) for k,v in res.items()}, 'max_gpu', max_gpu, 'max_gpuFan', max_fan)
for i in range(15):
    print(f'post+{i}s cpuFan={(a.read_fan_units("cpu") or 0)*100} gpuFan={(a.read_fan_units("gpu") or 0)*100} cpuT={a.read_cpu_temp()} gpuT={n.temperature()}', flush=True)
    time.sleep(1)
a.close(); n.close()
