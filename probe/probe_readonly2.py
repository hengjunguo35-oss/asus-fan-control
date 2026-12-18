import ctypes, struct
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
DSTS=0x53545344
print('== Fan curve reads using 8-byte args (endpoint, mode) ==')
for name,ep in [('CPU',0x00110024),('GPU',0x00110025),('MID',0x00110032)]:
    for m in (0,1,2):
        ok,out,ret,err=call(DSTS,struct.pack('<II',ep,m),64)
        print(name,'arg2=',m,'ok=',ok,'ret=',ret,'err=',err,'out=',out[:20].hex(),'bytes=',list(out[:16]))
print('== extra DSTS reads ==')
for name,ep in [('PerfMode',0x00120075),('VivoMode',0x00110019),('StatusMode',0x00090031),('PowerSaving',0x00090032),('CPUFanFloor',0x00110026),('GPUFanFloor',0x00110027),('MidFanFloor',0x00110033),('CPUFan',0x00110013),('GPUFan',0x00110014),('DevsCPUFan',0x00110022),('DevsGPUFan',0x00110023),('Hyst',0x00110034),('CPUTemp',0x00120094),('GPUTemp',0x00120097)]:
    ok,out,ret,err=call(DSTS,struct.pack('<II',ep,0),16)
    print(f'{name:12s} ep=0x{ep:08X} ok={ok} ret={ret} err={err} raw={out[:4].hex()} u32=0x{struct.unpack("<I",out[:4])[0]:08X} minus=0x{struct.unpack("<I",out[:4])[0]:X}')
print('== Check DSTS 8 args? (unsupported shape) ==')
ok,out,ret,err=call(DSTS,struct.pack('<II',0x00110024,0),16)
print('CPU curve:',ok,ret,err,out.hex())
k.CloseHandle(h)
