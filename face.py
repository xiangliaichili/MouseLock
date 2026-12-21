"""人脸录入与识别（OpenCV LBPH）。

设计取舍：
- 使用 Haar 检测 + LBPH 识别，完全离线，不需要下载模型；
- OpenCV 的 FileStorage 在中文路径下会打不开文件，因此模型和
  级联文件会先经过一个纯 ASCII 的缓存目录中转；
- 人脸只用于“本机便利解锁”，不做活体检测，不能当作安全边界。
"""

from __future__ import annotations

import ctypes
import hashlib
import os
import shutil
import tempfile
import time
import uuid
from pathlib import Path
from typing import Callable

CASCADE_FILE = "haarcascade_frontalface_default.xml"
MODEL_FILE = "face_model.yml"
FACE_SIZE = 200

_CASCADE_FILE_CACHE: Path | None = None


class FaceError(RuntimeError):
    pass


def dependencies_available() -> tuple[bool, str]:
    """检查 OpenCV / numpy / LBPH 是否可用。"""
    try:
        import cv2  # noqa: F401
        import numpy  # noqa: F401
    except Exception:
        return False, "未安装 OpenCV，请先运行 setup.bat"
    if not hasattr(cv2, "face"):
        return False, "当前 OpenCV 不含人脸模块，请安装 opencv-contrib-python"
    cascade = Path(cv2.data.haarcascades) / CASCADE_FILE
    if not cascade.exists():
        return False, "OpenCV 安装不完整，缺少人脸检测模型"
    try:
        _ascii_cache_dir()
    except FaceError as exc:
        return False, str(exc).replace("\n", " ")
    return True, ""


def _is_ascii(path: Path) -> bool:
    return str(path).isascii()


def _short_path(path: Path) -> Path | None:
    """把含中文的路径转换为 Windows 8.3 短路径（若该卷启用）。"""
    try:
        buffer = ctypes.create_unicode_buffer(1024)
        length = ctypes.windll.kernel32.GetShortPathNameW(
            str(path), buffer, len(buffer)
        )
        if 0 < length < len(buffer):
            return Path(buffer.value)
    except Exception:
        pass
    return None


def _ascii_variant(path: Path) -> Path | None:
    """返回 path 的纯 ASCII 写法（必要时借助父目录的 8.3 短路径）。"""
    if _is_ascii(path):
        return path
    try:
        existing = path
        trailing: list[str] = []
        while not existing.exists() and existing != existing.parent:
            trailing.append(existing.name)
            existing = existing.parent
        short = _short_path(existing)
        if short:
            for name in reversed(trailing):
                short = short / name
            if _is_ascii(short):
                return short
    except Exception:
        pass
    return None


def _ascii_cache_dir() -> Path:
    """找一个路径全为 ASCII 且可写的缓存目录。"""
    candidates: list[Path] = []
    override = os.environ.get("MOUSELOCK_ASCII_CACHE")
    if override:
        candidates.append(Path(override))
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        candidates.append(Path(local_app_data) / "MouseLock" / "cache")
    candidates.append(Path(tempfile.gettempdir()) / "MouseLock" / "cache")
    program_data = os.environ.get("PROGRAMDATA")
    if program_data:
        candidates.append(Path(program_data) / "MouseLock" / "cache")
    public = os.environ.get("PUBLIC")
    if public:
        candidates.append(Path(public) / "MouseLock" / "cache")

    for raw in candidates:
        candidate = _ascii_variant(raw)
        if candidate is None:
            continue
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            probe = candidate / f".probe_{uuid.uuid4().hex}"
            probe.write_bytes(b"ok")
            probe.unlink()
            return candidate
        except Exception:
            continue
    raise FaceError(
        "找不到可写入的纯英文缓存目录，无法加载人脸模型。\n"
        "可将程序移动到纯英文路径，或设置环境变量 MOUSELOCK_ASCII_CACHE。"
    )


def _cached_cascade_path() -> Path:
    global _CASCADE_FILE_CACHE
    if _CASCADE_FILE_CACHE and _CASCADE_FILE_CACHE.exists():
        return _CASCADE_FILE_CACHE

    import cv2

    source = Path(cv2.data.haarcascades) / CASCADE_FILE
    if not source.exists():
        raise FaceError("缺少人脸检测模型文件")
    # OpenCV 在 Windows 上用窄字符打开文件，中文路径会失败；先判断再决定。
    if _is_ascii(source):
        try:
            classifier = cv2.CascadeClassifier(str(source))
            if not classifier.empty():
                _CASCADE_FILE_CACHE = source
                return source
        except Exception:
            pass

    digest = hashlib.sha1(source.read_bytes()).hexdigest()[:12]
    target = _ascii_cache_dir() / f"cascade_{digest}.xml"
    if not target.exists():
        shutil.copyfile(source, target)
    classifier = cv2.CascadeClassifier(str(target))
    if classifier.empty():
        raise FaceError("人脸检测模型加载失败（路径编码问题）")
    _CASCADE_FILE_CACHE = target
    return target


def _new_cascade():
    import cv2

    return cv2.CascadeClassifier(str(_cached_cascade_path()))


def _load_recognizer(path: Path):
    import cv2

    recognizer = cv2.face.LBPHFaceRecognizer_create(1, 8, 8, 8)
    tmp = _ascii_cache_dir() / f"model_{uuid.uuid4().hex}.yml"
    try:
        tmp.write_bytes(path.read_bytes())
        recognizer.read(str(tmp))
    except Exception as exc:
        raise FaceError(f"人脸模型读取失败：{exc}") from exc
    finally:
        tmp.unlink(missing_ok=True)
    return recognizer


def _save_recognizer(recognizer, path: Path) -> None:
    tmp = _ascii_cache_dir() / f"model_{uuid.uuid4().hex}.yml"
    try:
        recognizer.write(str(tmp))
        path.parent.mkdir(parents=True, exist_ok=True)
        staging = path.with_name(path.name + ".tmp")
        staging.write_bytes(tmp.read_bytes())
        os.replace(staging, path)
    except Exception as exc:
        raise FaceError(f"人脸模型保存失败：{exc}") from exc
    finally:
        tmp.unlink(missing_ok=True)


def _open_camera(preferred: int = -1):
    import cv2

    indexes = [preferred] if preferred >= 0 else list(range(0, 5))
    backends = ((cv2.CAP_DSHOW, "DirectShow"), (cv2.CAP_MSMF, "Media Foundation"))
    for index in indexes:
        for backend, _name in backends:
            cap = None
            try:
                cap = cv2.VideoCapture(index, backend)
                if not cap.isOpened():
                    cap.release()
                    continue
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
                ok, frame = cap.read()
                if ok and frame is not None and frame.size:
                    return cap, index
            except Exception:
                pass
            if cap is not None:
                cap.release()
    raise FaceError("无法打开摄像头，请检查摄像头是否被其他程序占用")


def _detect(cascade, gray, min_size: int = 110):
    return cascade.detectMultiScale(
        gray,
        scaleFactor=1.15,
        minNeighbors=5,
        minSize=(min_size, min_size),
        flags=0,
    )


def _face_chip(gray, rect):
    import cv2

    x, y, w, h = [int(v) for v in rect]
    margin = int(min(w, h) * 0.10)
    x0 = max(0, x - margin)
    y0 = max(0, y - margin)
    x1 = min(gray.shape[1], x + w + margin)
    y1 = min(gray.shape[0], y + h + margin)
    chip = gray[y0:y1, x0:x1]
    if chip.size == 0:
        raise FaceError("人脸区域无效")
    chip = cv2.resize(chip, (FACE_SIZE, FACE_SIZE), interpolation=cv2.INTER_AREA)
    return cv2.equalizeHist(chip)


class FaceService:
    def __init__(
        self,
        data_dir: Path,
        threshold: int = 62,
        hits: int = 3,
        camera_index: int = -1,
    ) -> None:
        self.data_dir = Path(data_dir)
        self.model_path = self.data_dir / MODEL_FILE
        self.threshold = int(threshold)
        self.required_hits = max(2, int(hits))
        self.camera_index = int(camera_index)
        self.resolved_camera_index = self.camera_index

    def has_model(self) -> bool:
        return self.model_path.exists() and self.model_path.stat().st_size > 0

    def delete_model(self) -> None:
        self.model_path.unlink(missing_ok=True)

    # ---- 录入 ----
    def enroll(
        self,
        report: Callable[[str, object], None],
        should_cancel: Callable[[], bool],
        target_samples: int = 36,
    ) -> int:
        import cv2
        import numpy as np

        cap = None
        samples = []
        try:
            report("status", "正在打开摄像头…")
            cap, index = _open_camera(self.camera_index)
            self.resolved_camera_index = index
            report("camera", index)
            cascade = _new_cascade()
            deadline = time.monotonic() + 45.0
            stable = 0
            while len(samples) < target_samples and time.monotonic() < deadline:
                if should_cancel():
                    raise FaceError("已取消录入")
                ok, frame = cap.read()
                if not ok or frame is None:
                    time.sleep(0.08)
                    continue
                gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                gray = cv2.equalizeHist(gray)
                faces = _detect(cascade, gray, min_size=120)
                report("frame", frame)
                if len(faces) == 0:
                    stable = 0
                    report("status", "没有检测到人脸，请正对摄像头并保证光线充足")
                elif len(faces) > 1:
                    stable = 0
                    report("status", "画面中有多张人脸，请只保留一人")
                else:
                    stable += 1
                    if stable >= 2:
                        samples.append(_face_chip(gray, faces[0]))
                        stable = 0
                        report("progress", (len(samples), target_samples))
                        report("status", "保持不动，正在采集…")
                time.sleep(0.05)

            if len(samples) < 12:
                raise FaceError("采集合成的人脸样本太少，请调整光线和位置后重试")

            report("status", "正在训练本地模型…")
            recognizer = cv2.face.LBPHFaceRecognizer_create(1, 8, 8, 8)
            labels = np.zeros(len(samples), dtype=np.int32)
            recognizer.train(samples, labels)
            _save_recognizer(recognizer, self.model_path)
            report("done", len(samples))
            return len(samples)
        finally:
            if cap is not None:
                cap.release()

    # ---- 识别 ----
    def recognize(
        self,
        stop_event,
        report: Callable[[str, object], None],
        preview: Callable[[object, object], None],
    ) -> None:
        import cv2

        if not self.has_model():
            report("error", "尚未录入人脸")
            return
        cap = None
        try:
            report("status", "正在打开摄像头…")
            cap, index = _open_camera(self.camera_index)
            self.resolved_camera_index = index
            report("camera", index)
            recognizer = _load_recognizer(self.model_path)
            cascade = _new_cascade()
            hits = 0
            frame_no = 0
            read_failures = 0
            report("status", "请正对摄像头")
            while not stop_event.is_set():
                ok, frame = cap.read()
                if not ok or frame is None:
                    read_failures += 1
                    if read_failures > 20:
                        report("error", "摄像头读取失败")
                        return
                    time.sleep(0.08)
                    continue
                read_failures = 0
                frame_no += 1
                gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                gray = cv2.equalizeHist(gray)
                faces = _detect(cascade, gray, min_size=110)
                if frame_no % 2 == 0:
                    preview(frame, faces)
                if len(faces) == 0:
                    hits = 0
                    report("status", "未检测到人脸")
                elif len(faces) > 1:
                    hits = 0
                    report("status", "检测到多张人脸，请保持画面中只有你一人")
                else:
                    try:
                        chip = _face_chip(gray, faces[0])
                        label, confidence = recognizer.predict(chip)
                    except Exception:
                        hits = 0
                        continue
                    if int(label) == 0 and float(confidence) <= self.threshold:
                        hits += 1
                        report("progress", (hits, self.required_hits))
                        if hits >= self.required_hits:
                            report("success", float(confidence))
                            return
                    else:
                        hits = 0
                        report("status", "人脸不匹配，请靠近一些或调整光线")
                time.sleep(0.05)
        except FaceError as exc:
            report("error", str(exc))
        except Exception as exc:
            report("error", f"人脸识别出错：{exc}")
        finally:
            if cap is not None:
                cap.release()
            report("stopped", None)


def preview_to_photoimage(frame, max_width: int = 360, max_height: int = 270):
    """把 BGR 帧转为 Tk 可显示的 PhotoImage；Pillow 不可用时返回 None。"""
    try:
        from PIL import Image, ImageTk
    except Exception:
        return None
    try:
        import cv2

        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        image = Image.fromarray(rgb)
        image.thumbnail((max_width, max_height), Image.Resampling.LANCZOS)
        return ImageTk.PhotoImage(image)
    except Exception:
        return None
