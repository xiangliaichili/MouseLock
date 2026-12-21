"""Windows 平台相关的小工具。"""

from __future__ import annotations

import ctypes

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

ERROR_ALREADY_EXISTS = 183


def enable_dpi_awareness() -> None:
    """让 Tk 使用真实像素坐标，避免高 DPI 下遮罩只盖住一部分屏幕。"""
    try:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
        _user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return
    except Exception:
        pass
    try:
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        _user32.SetProcessDPIAware()
    except Exception:
        pass


def set_app_user_model_id() -> None:
    try:
        ctypes.WinDLL("shell32").SetCurrentProcessExplicitAppUserModelID(
            "MouseLock.FocusTool"
        )
    except Exception:
        pass


def primary_screen_size() -> tuple[int, int]:
    return (
        int(_user32.GetSystemMetrics(0)),
        int(_user32.GetSystemMetrics(1)),
    )


def move_cursor_to_center() -> None:
    width, height = primary_screen_size()
    try:
        _user32.SetCursorPos(width // 2, height // 2)
    except Exception:
        pass


class SingleInstance:
    """命名互斥量，防止同时运行多个实例导致钩子叠加。"""

    def __init__(self, name: str = "Local\\MouseLock.FocusTool.SingleInstance"):
        self._handle = _kernel32.CreateMutexW(None, False, name)
        self.already_running = ctypes.get_last_error() == ERROR_ALREADY_EXISTS

    def close(self) -> None:
        if self._handle:
            _kernel32.CloseHandle(self._handle)
            self._handle = None
