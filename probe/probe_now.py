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
def get(ep):
    ok,out,ret,err=call(0x53545344,struct.pack('<II',ep,0)); return (struct.unpack('<I',out[:4])[0]-0x10000) if ok else None
print('fans/temps now:', get(0x00110013), get(0x00110014), get(0x00120094), get(0x00120097), 'mode', get(0x00120075))
k.CloseHandle(h)
