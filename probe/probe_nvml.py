import ctypes
try:
    nvml = ctypes.WinDLL('nvml.dll')
    print('loaded nvml', nvml)
    print('init:', nvml.nvmlInit_v2())
    count = ctypes.c_uint(0)
    print('count rc:', nvml.nvmlDeviceGetCount_v2(ctypes.byref(count)), 'count=', count.value)
    handle = ctypes.c_void_p()
    print('handle rc:', nvml.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(handle)), hex(handle.value or 0))
    temp = ctypes.c_uint(0)
    print('temp rc:', nvml.nvmlDeviceGetTemperature(handle, 0, ctypes.byref(temp)), 'temp=', temp.value)
    name = ctypes.create_string_buffer(96)
    print('name rc:', nvml.nvmlDeviceGetName(handle, name, 96), name.value)
    nvml.nvmlShutdown()
except Exception as e:
    print('NVML ERROR:', repr(e))
