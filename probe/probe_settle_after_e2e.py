import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from asusfan import AtkAcpi
a = AtkAcpi()
for i in range(21):
    v = [a.read_fan_units('cpu'), a.read_fan_units('gpu'), a.read_cpu_temp()]
    print(f'+{i*2:02d}s cpu={v[0]}x100 gpu={v[1]}x100 cpuT={v[2]}C', flush=True)
    time.sleep(2)
a.close()
