from __future__ import annotations

import shutil
import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402

from face import FaceError, _load_recognizer, _save_recognizer  # noqa: E402


class FaceModelTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_face_tmp"
        self.tmp.mkdir(exist_ok=True)
        self.model = self.tmp / "face_model.yml"

    def tearDown(self):
        self.model.unlink(missing_ok=True)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_save_load_via_ascii_cache(self):
        # 中文路径下的 data 目录：保存/读取必须经过 ASCII 中转。
        rng = np.random.default_rng(7)
        samples = [
            cv2.equalizeHist(rng.integers(0, 256, (200, 200), dtype=np.uint8))
            for _ in range(8)
        ]
        recognizer = cv2.face.LBPHFaceRecognizer_create(1, 8, 8, 8)
        recognizer.train(samples, np.zeros(len(samples), dtype=np.int32))
        try:
            _save_recognizer(recognizer, self.model)
        except FaceError as exc:
            self.skipTest(f"当前环境没有可写的 ASCII 缓存目录：{exc}")
        self.assertTrue(self.model.exists())
        loaded = _load_recognizer(self.model)
        label, confidence = loaded.predict(samples[0])
        self.assertEqual(int(label), 0)
        self.assertGreaterEqual(float(confidence), 0.0)


if __name__ == "__main__":
    unittest.main()
