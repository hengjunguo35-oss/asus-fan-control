import ctypes, struct
from ctypes import wintypes
k=ctypes.WinDLL('kernel32', use_last_error=True)
k.CreateFileW.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,wintypes.LPVOID,wintypes.DWORD,wintypes.DWORD,wintypes.HANDLE]; k.CreateFileW.restype=wintypes.HANDLE
k.DeviceIoControl.argtypes=[wintypes.HANDLE,wintypes.DWORD,wintypes.LPVOID,wintypes.DWORD,wintypes.LPVOID,wintypes.DWORD,ctypes.POINTER(wintypes.DWORD),wintypes.LPVOID]; k.DeviceIoControl.restype=wintypes.BOOL
h=k.CreateFileW(r'\\.\ATKACPI',0xC0000000,3,None,3,0x80,None); assert h not in (None,0,ctypes.c_void_p(-1).value)
def call(method,args,out_size=64):
    buf=struct.pack('<II',method,len(args))+args
    out=ctypes.create_string_buffer(out_size); ret=wintypes.DWORD(0)
    ok=k.DeviceIoControl(h,0x0022240C,buf,len(buf),out,out_size,ctypes.byref(ret),None)
    return ok,out.raw,ret.value,ctypes.get_last_error()
DSTS=0x53545344
for name,ep in [('CPU',0x00110024),('GPU',0x00110025)]:
    for m in (0,1,2,3,4,5):
        ok,out,ret,err=call(DSTS,struct.pack('<II',ep,m))
        print(name,'arg2',m,'ok',ok,'ret',ret,'err',err,'curve',list(out[:16]) if ok else None)
# status-mode style reads
for name,ep in [('PerfMode 0x00120075',0x00120075),('Mode 0x00110019',0x00110019),('Mode2 0x00120075?',0x00110019)]:
    ok,out,ret,err=call(DSTS,struct.pack('<II',ep,0),16)
    print(name,'ok',ok,'raw',out[:4].hex())
k.CloseHandle(h)
