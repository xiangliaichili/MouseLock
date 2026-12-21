"""Windows 全局低级键鼠钩子。

鼠标钩子只负责在锁定时吞掉鼠标事件；键盘钩子用于：
- 识别解锁组合键；
- 录制组合键；
- 锁定时屏蔽 Win / Alt+Tab / Alt+F4 等切换快捷键。

钩子回调运行在独立的钩子线程，不能直接操作 Tk 控件，
所有事件通过 queue.Queue 交给主线程处理。
"""

from __future__ import annotations

import ctypes
import queue
import threading
from ctypes import wintypes

from hotkey import Hotkey, combo_from_vk, current_modifiers, is_modifier_vk

WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14
HC_ACTION = 0
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_QUIT = 0x0012
LLKHF_INJECTED = 0x10

VK_ESCAPE = 0x1B
VK_TAB = 0x09
VK_F4 = 0x73
VK_SPACE = 0x20
VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_APPS = 0x5D

LRESULT = ctypes.c_ssize_t
WPARAM = ctypes.c_size_t
LPARAM = ctypes.c_ssize_t

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, WPARAM, LPARAM)


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_void_p),
    ]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", wintypes.POINT),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_void_p),
    ]


_user32.SetWindowsHookExW.argtypes = [
    ctypes.c_int,
    HOOKPROC,
    wintypes.HINSTANCE,
    wintypes.DWORD,
]
_user32.SetWindowsHookExW.restype = ctypes.c_void_p
_user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
_user32.UnhookWindowsHookEx.restype = wintypes.BOOL
_user32.CallNextHookEx.argtypes = [
    ctypes.c_void_p,
    ctypes.c_int,
    WPARAM,
    LPARAM,
]
_user32.CallNextHookEx.restype = LRESULT
_user32.GetMessageW.argtypes = [
    ctypes.POINTER(wintypes.MSG),
    wintypes.HWND,
    wintypes.UINT,
    wintypes.UINT,
]
_user32.GetMessageW.restype = wintypes.BOOL
_user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
_user32.TranslateMessage.restype = wintypes.BOOL
_user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
_user32.DispatchMessageW.restype = LRESULT
_user32.PeekMessageW.argtypes = [
    ctypes.POINTER(wintypes.MSG),
    wintypes.HWND,
    wintypes.UINT,
    wintypes.UINT,
    wintypes.UINT,
]
_user32.PeekMessageW.restype = wintypes.BOOL
_user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, WPARAM, LPARAM]
_user32.PostThreadMessageW.restype = wintypes.BOOL
_kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
_kernel32.GetModuleHandleW.restype = wintypes.HINSTANCE
_kernel32.GetCurrentThreadId.restype = wintypes.DWORD


class HookError(RuntimeError):
    pass


class InputHooks:
    def __init__(
        self,
        events: queue.Queue,
        locked: threading.Event,
        hotkey: Hotkey,
        block_switch_keys: bool = True,
    ) -> None:
        self.events = events
        self.locked = locked
        self._hotkey = hotkey
        self.block_switch_keys = block_switch_keys
        self._recording = False
        self._state_lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._thread_id: int | None = None
        self._ready = threading.Event()
        self._start_error: str | None = None
        self._mouse_hook: int | None = None
        self._keyboard_hook: int | None = None
        self._mouse_proc: HOOKPROC | None = None
        self._keyboard_proc: HOOKPROC | None = None
        self._down: set[int] = set()
        self._swallow_until_up: set[int] = set()

    # ---- 生命周期 ----
    def start(self, timeout: float = 4.0) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._ready.clear()
        self._start_error = None
        self._thread = threading.Thread(target=self._run, name="input-hooks", daemon=True)
        self._thread.start()
        if not self._ready.wait(timeout):
            raise HookError("安装键盘鼠标钩子超时")
        if self._start_error:
            raise HookError(self._start_error)

    def stop(self) -> None:
        thread = self._thread
        if not thread or not thread.is_alive():
            return
        if self._thread_id:
            _user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
        thread.join(timeout=2.0)
        if thread.is_alive():
            # 极端情况下从外部直接卸载，避免鼠标一直被锁。
            for hook in (self._mouse_hook, self._keyboard_hook):
                if hook:
                    _user32.UnhookWindowsHookEx(hook)
            self._mouse_hook = self._keyboard_hook = None
            thread.join(timeout=1.0)

    # ---- 配置 ----
    @property
    def recording(self) -> bool:
        with self._state_lock:
            return self._recording

    @recording.setter
    def recording(self, value: bool) -> None:
        with self._state_lock:
            self._recording = bool(value)

    def update_hotkey(self, hotkey: Hotkey) -> None:
        with self._state_lock:
            self._hotkey = hotkey

    # ---- 钩子线程 ----
    def _run(self) -> None:
        self._thread_id = int(_kernel32.GetCurrentThreadId())
        module = _kernel32.GetModuleHandleW(None)
        self._mouse_proc = HOOKPROC(self._mouse_proc_callback)
        self._keyboard_proc = HOOKPROC(self._keyboard_proc_callback)
        try:
            self._mouse_hook = _user32.SetWindowsHookExW(
                WH_MOUSE_LL, self._mouse_proc, module, 0
            )
            if not self._mouse_hook:
                raise HookError(
                    f"无法安装鼠标钩子（错误码 {ctypes.get_last_error()}）"
                )
            self._keyboard_hook = _user32.SetWindowsHookExW(
                WH_KEYBOARD_LL, self._keyboard_proc, module, 0
            )
            if not self._keyboard_hook:
                raise HookError(
                    f"无法安装键盘钩子（错误码 {ctypes.get_last_error()}）"
                )
        except Exception as exc:
            self._start_error = str(exc)
            self._ready.set()
            self._unhook()
            return

        msg = wintypes.MSG()
        # 先创建线程消息队列，保证 stop() 的 PostThreadMessage 不会丢失。
        _user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
        self._ready.set()
        try:
            while True:
                ret = _user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret in (0, -1):
                    break
                _user32.TranslateMessage(ctypes.byref(msg))
                _user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            self._unhook()

    def _unhook(self) -> None:
        if self._mouse_hook:
            _user32.UnhookWindowsHookEx(self._mouse_hook)
            self._mouse_hook = None
        if self._keyboard_hook:
            _user32.UnhookWindowsHookEx(self._keyboard_hook)
            self._keyboard_hook = None

    # ---- 回调 ----
    def _mouse_proc_callback(self, n_code: int, w_param: int, l_param: int) -> int:
        try:
            if n_code == HC_ACTION and self.locked.is_set():
                # 吞掉移动、点击、滚轮、双击等所有鼠标消息。
                return 1
        except Exception:
            pass
        return int(_user32.CallNextHookEx(None, n_code, w_param, l_param))

    def _keyboard_proc_callback(self, n_code: int, w_param: int, l_param: int) -> int:
        try:
            if n_code == HC_ACTION:
                data = ctypes.cast(
                    l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)
                ).contents
                vk = int(data.vkCode)
                flags = int(data.flags)
                message = int(w_param)

                if message in (WM_KEYDOWN, WM_SYSKEYDOWN):
                    if vk in self._down:
                        # 被吞掉的键（Win / Alt+Tab 等）在长按时也会重复，
                        # 必须继续吞掉，否则开始菜单仍可能弹出。
                        if vk in self._swallow_until_up:
                            return 1
                        return int(
                            _user32.CallNextHookEx(None, n_code, w_param, l_param)
                        )
                    self._down.add(vk)
                    injected = bool(flags & LLKHF_INJECTED)
                    if not injected:
                        swallowed = self._handle_key_down(vk)
                        if swallowed:
                            self._swallow_until_up.add(vk)
                            return 1
                elif message in (WM_KEYUP, WM_SYSKEYUP):
                    self._down.discard(vk)
                    if vk in self._swallow_until_up:
                        self._swallow_until_up.discard(vk)
                        return 1
        except Exception:
            pass
        return int(_user32.CallNextHookEx(None, n_code, w_param, l_param))

    def _handle_key_down(self, vk: int) -> bool:
        mods = current_modifiers()

        if self.recording and not self.locked.is_set():
            if vk == VK_ESCAPE and not mods:
                self.events.put(("record_cancel", ""))
                return False
            if is_modifier_vk(vk):
                return False
            combo = combo_from_vk(vk)
            if combo:
                self.events.put(("record", combo))
            return False

        if not self.locked.is_set():
            return False

        with self._state_lock:
            hotkey = self._hotkey
        if hotkey.matches(vk, mods):
            self.events.put(("hotkey", ""))
            return True

        if self.block_switch_keys and self._is_switch_combo(vk, mods):
            return True

        return False

    @staticmethod
    def _is_switch_combo(vk: int, mods: set[str]) -> bool:
        if vk in (VK_LWIN, VK_RWIN):
            return True
        if is_modifier_vk(vk):
            return False
        if vk == VK_APPS:
            return True
        if "win" in mods:
            # Win 键按下事件已被吞掉；继续吞掉它参与的其他按键，
            # 避免外壳仍把 Win+X 之类的组合当成系统快捷键。
            return True
        if "alt" in mods and vk in (VK_TAB, VK_ESCAPE, VK_F4, VK_SPACE):
            return True
        if "ctrl" in mods and vk == VK_ESCAPE:
            return True
        return False
