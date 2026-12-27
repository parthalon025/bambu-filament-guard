"""A window like Bambu Studio's main window, for packaged_run.py: python studio_window.py  (until it is ended)

The guard knows Bambu Studio by its window: a class that begins wxWindow, a title that ends in BambuStudio."""
import ctypes, ctypes.wintypes as wt

u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
PROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
u32.DefWindowProcW.restype, u32.DefWindowProcW.argtypes = ctypes.c_ssize_t, (wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
k32.GetModuleHandleW.restype, k32.GetModuleHandleW.argtypes = wt.HMODULE, (wt.LPCWSTR,)
u32.CreateWindowExW.restype = wt.HWND
u32.CreateWindowExW.argtypes = (wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID)

class Class(ctypes.Structure):
    _fields_ = [('style', wt.UINT), ('proc', PROC), ('a', ctypes.c_int), ('b', ctypes.c_int), ('instance', wt.HINSTANCE), ('icon', wt.HANDLE), ('cursor', wt.HANDLE),
                ('brush', wt.HANDLE), ('menu', wt.LPCWSTR), ('name', wt.LPCWSTR)]

here, proc = k32.GetModuleHandleW(None), PROC(lambda *a: u32.DefWindowProcW(*a))
if not u32.RegisterClassW(ctypes.byref(Class(proc=proc, instance=here, name='wxWindowNR'))): raise SystemExit('the window class could not be made')
if not u32.CreateWindowExW(0, 'wxWindowNR', 'Untitled - BambuStudio', 0x10CF0000, 100, 100, 900, 600, None, None, here, None): raise SystemExit('the window could not be made')
print('open', flush=True)
message = wt.MSG()
while u32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0: u32.DispatchMessageW(ctypes.byref(message))
