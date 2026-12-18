import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from asusfan import AtkAcpi
from asusfan.nvidia import NvmlReader
a = AtkAcpi(); n = NvmlReader()
for i in range(30):
    t = time.strftime('%H:%M:%S')
    print(f'{t} cpu={a.read_fan_units("cpu")}x100 gpu={a.read_fan_units("gpu")}x100 gpu_raw=0x{(a.device_get_raw(0x00110014) or 0):X} cpuT={a.read_cpu_temp()} gpuT(nvml)={n.temperature()}', flush=True)
    time.sleep(2)
a.close(); n.close()
