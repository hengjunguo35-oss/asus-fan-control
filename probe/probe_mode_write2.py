import ctypes, struct, time
from ctypes import wintypes
k=ctypes.WinDLL('kernel32', use_last_error=True)
k.CreateFileW.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,wintypes.LPVOID,wintypes.DWORD,wintypes.DWORD,wintypes.HANDLE]; k.CreateFileW.restype=wintypes.HANDLE
k.DeviceIoControl.argtypes=[wintypes.HANDLE,wintypes.DWORD,wintypes.LPVOID,wintypes.DWORD,wintypes.LPVOID,wintypes.DWORD,ctypes.POINTER(wintypes.DWORD),wintypes.LPVOID]; k.DeviceIoControl.restype=wintypes.BOOL
h=k.CreateFileW(r'\\.\ATKACPI',0xC0000000,3,None,3,0x80,None); assert h not in (None,0,ctypes.c_void_p(-1).value)
def call(method,args,out_size=16):
    buf=struct.pack('<II',method,len(args))+args
    out=ctypes.create_string_buffer(out_size); ret=wintypes.DWORD(0)
    ok=k.DeviceIoControl(h,0x0022240C,buf,len(buf),out,out_size,ctypes.byref(ret),None)
    return ok,out.raw,ret.value,ctypes.get_last_error()
DSTS=0x53545344; DEVS=0x53564544; MODE=0x00120075
def mode():
    ok,out,ret,err=call(DSTS,struct.pack('<II',MODE,0)); return struct.unpack('<I',out[:4])[0]-0x10000 if ok else None
def setmode(v): return call(DEVS,struct.pack('<II',MODE,v))
start=mode(); print('start mode=', start)
for target in (0,1,2,4):
    ok,out,ret,err=setmode(target); code=struct.unpack('<I',out[:4])[0]
    seq=[]
    for i in range(6):
        time.sleep(0.25); seq.append(mode())
    print(f'set {target}: ok={ok} ret={ret} err={err} devs={code} poll={seq}')
    if target==4:
        # immediately restore original; after test, no curve writes were done
        pass
# restore
ok,out,ret,err=setmode(start); print('restore', start, 'ret', ret, 'devs', struct.unpack('<I',out[:4])[0], 'mode now', mode())
# read curves for active slot possibilities
for m in (0,1,2):
    ok,out,ret,err=call(DSTS,struct.pack('<II',0x00110024,m),64)
    print('CPU curve arg2',m, list(out[:16]) if ok else 'FAIL')
k.CloseHandle(h)
