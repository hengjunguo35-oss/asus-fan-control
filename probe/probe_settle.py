import ctypes, struct, time
from ctypes import wintypes
k=ctypes.WinDLL('kernel32', use_last_error=True)
k.CreateFileW.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,wintypes.LPVOID,wintypes.DWORD,wintypes.DWORD,wintypes.HANDLE]; k.CreateFileW.restype=wintypes.HANDLE
k.DeviceIoControl.argtypes=[wintypes.HANDLE,wintypes.DWORD,wintypes.LPVOID,wintypes.DWORD,wintypes.LPVOID,wintypes.DWORD,ctypes.POINTER(wintypes.DWORD),wintypes.LPVOID]; k.DeviceIoControl.restype=wintypes.BOOL
h=k.CreateFileW(r'\\.\ATKACPI',0xC0000000,3,None,3,0x80,None); assert h not in (None,0,ctypes.c_void_p(-1).value)
def call(method,args,out_size=64):
    buf=struct.pack('<II',method,len(args))+args; out=ctypes.create_string_buffer(out_size); ret=wintypes.DWORD(0)
    ok=k.DeviceIoControl(h,0x0022240C,buf,len(buf),out,out_size,ctypes.byref(ret),None)
    return ok,out.raw,ret.value,ctypes.get_last_error()
def get(ep,arg2=0):
    ok,out,ret,err=call(0x53545344,struct.pack('<II',ep,arg2)); return (struct.unpack('<I',out[:4])[0]-0x10000) if ok else None
for i in range(36):
    cpu=get(0x00110013); gpu=get(0x00110014); t=get(0x00120094); gt=get(0x00120097)
    if i%2==0: print(f'+{i+1:2d}s cpu={cpu}x100 gpu={gpu}x100 cpuT={t}C gpuT={gt}C')
    time.sleep(1)
k.CloseHandle(h)
