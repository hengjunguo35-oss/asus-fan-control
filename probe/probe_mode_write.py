import ctypes, struct, time, json
from ctypes import wintypes
k=ctypes.WinDLL('kernel32', use_last_error=True)
k.CreateFileW.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,wintypes.LPVOID,wintypes.DWORD,wintypes.DWORD,wintypes.HANDLE]; k.CreateFileW.restype=wintypes.HANDLE
k.DeviceIoControl.argtypes=[wintypes.HANDLE,wintypes.DWORD,wintypes.LPVOID,wintypes.DWORD,wintypes.LPVOID,wintypes.DWORD,ctypes.POINTER(wintypes.DWORD),wintypes.LPVOID]; k.DeviceIoControl.restype=wintypes.BOOL
h=k.CreateFileW(r'\\.\ATKACPI',0xC0000000,3,None,3,0x80,None)
assert h not in (None,0,ctypes.c_void_p(-1).value), ctypes.get_last_error()
def call(method,args,out_size=64):
    buf=struct.pack('<II',method,len(args))+args
    out=ctypes.create_string_buffer(out_size); ret=wintypes.DWORD(0)
    ok=k.DeviceIoControl(h,0x0022240C,buf,len(buf),out,out_size,ctypes.byref(ret),None)
    return ok,out.raw,ret.value,ctypes.get_last_error()
DSTS=0x53545344; DEVS=0x53564544; MODE=0x00120075
def get(ep):
    ok,out,ret,err=call(DSTS,struct.pack('<II',ep,0),16)
    v=struct.unpack('<I',out[:4])[0] if ok else None
    return ok, v
def setmode(v):
    return call(DEVS,struct.pack('<II',MODE,v),16)
orig=get(MODE)[1]
print('ORIGINAL MODE raw:', orig, f'0x{orig:08X}')
try:
    for m in (0, 3):
        ok,out,ret,err=setmode(m)
        code=struct.unpack('<I',out[:4])[0] if ok else None
        ok2,mode=get(MODE)
        print(f'write mode {m}: ok={ok} ret={ret} err={err} devs_ret=0x{code if code is not None else 0:08X} -> readmode ok={ok2} value={mode} raw=0x{(mode or 0):08X}')
        time.sleep(0.5)
finally:
    ok,out,ret,err=setmode(orig)
    code=struct.unpack('<I',out[:4])[0] if ok else None
    ok2,mode=get(MODE)
    print(f'RESTORE mode {orig}: ok={ok} ret={ret} err={err} devs_ret=0x{code if code is not None else 0:08X} -> readmode={mode} raw=0x{(mode or 0):08X}')
    print('fan readings:', 'cpu', get(0x00110013), 'gpu', get(0x00110014), 'temp', get(0x00120094))
k.CloseHandle(h)
