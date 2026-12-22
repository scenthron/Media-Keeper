import os
import sys
import unittest
from unittest.mock import patch

from PyQt6.QtWidgets import QApplication

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

app = QApplication.instance() or QApplication(sys.argv)

from modules.editor.video.worker import ConversionWorker
from modules.editor.video.worker_editor import VideoEditorWorker


class TestVideoFFmpegCommands(unittest.TestCase):
    def _run_converter(self, settings, item_info=None, use_copy_stream=False, inp="in.mp4", out="out.mp4"):
        worker = ConversionWorker([], settings)
        captured = []

        def fake_run(cmd, duration, start_pct, step_pct, src_path):
            captured.append(list(cmd))
            return True

        worker.run_ffmpeg_with_progress = fake_run
        info = item_info or {"duration": 10.0, "width": 1920, "height": 1080, "bitrate": 2000000, "size": 5 * 1024 * 1024}
        ok = worker.convert_file("ffmpeg.exe", inp, out, info, use_copy_stream=use_copy_stream)
        self.assertTrue(ok)
        return captured

    def test_converter_copy_stream_and_mute(self):
        cmds = self._run_converter(
            {"mode": "crf", "extension": "mp4", "mute": True},
            use_copy_stream=True,
        )
        self.assertEqual(len(cmds), 1)
        cmd = cmds[0]
        self.assertIn("-c:v", cmd)
        self.assertEqual(cmd[cmd.index("-c:v") + 1], "copy")
        self.assertIn("-an", cmd)
        self.assertNotIn("-vf", cmd)

    def test_converter_crf_cpu_and_even_scale(self):
        cmds = self._run_converter(
            {"mode": "crf", "crf": 21, "extension": "mp4", "codec": "H.264", "hw_accel": False},
        )
        cmd = cmds[0]
        self.assertEqual(cmd[cmd.index("-c:v") + 1], "libx264")
        self.assertEqual(cmd[cmd.index("-crf") + 1], "21")
        self.assertEqual(cmd[cmd.index("-vf") + 1], "scale=trunc(iw/2)*2:trunc(ih/2)*2")
        self.assertIn("+faststart", cmd)

    def test_converter_hevc_nvenc_and_scale_percent(self):
        cmds = self._run_converter(
            {
                "mode": "crf",
                "crf": 24,
                "extension": "mp4",
                "codec": "H.265",
                "hw_accel": True,
                "hw_encoder": "h264_nvenc",
                "scale_mode": "percent",
                "scale_percent": 50,
            },
            item_info={"duration": 10.0, "width": 1921, "height": 1081, "bitrate": 4000000, "size": 5 * 1024 * 1024},
        )
        cmd = cmds[0]
        self.assertEqual(cmd[cmd.index("-c:v") + 1], "hevc_nvenc")
        self.assertEqual(cmd[cmd.index("-cq") + 1], "24")
        # Размеры должны быть приведены к чётным числам
        self.assertEqual(cmd[cmd.index("-vf") + 1], "scale=960:540")

    def test_converter_webm_uses_vp9_and_libvorbis(self):
        cmds = self._run_converter(
            {"mode": "crf", "crf": 30, "extension": "webm", "hw_accel": True, "hw_encoder": "h264_nvenc"},
            out="out.webm",
        )
        cmd = cmds[0]
        self.assertEqual(cmd[cmd.index("-c:v") + 1], "libvpx-vp9")
        self.assertEqual(cmd[cmd.index("-c:a") + 1], "libvorbis")
        self.assertIn("-b:v", cmd)

    def test_converter_2pass_cpu_emits_two_commands(self):
        cmds = self._run_converter(
            {"mode": "2pass", "target_mb": 5, "extension": "mp4", "hw_accel": False, "mute": False},
        )
        self.assertEqual(len(cmds), 2)
        self.assertEqual(cmds[0][cmds[0].index("-pass") + 1], "1")
        self.assertEqual(cmds[1][cmds[1].index("-pass") + 1], "2")
        self.assertIn("-b:v", cmds[0])
        self.assertIn("-b:a", cmds[1])

    def test_converter_size_gpu_single_pass(self):
        cmds = self._run_converter(
            {"mode": "2pass", "target_mb": 5, "extension": "mp4", "hw_accel": True, "hw_encoder": "h264_nvenc"},
        )
        self.assertEqual(len(cmds), 1)
        cmd = cmds[0]
        self.assertEqual(cmd[cmd.index("-c:v") + 1], "h264_nvenc")
        self.assertIn("-maxrate", cmd)
        self.assertIn("-bufsize", cmd)

    def test_converter_bitrate_calculation_small_target(self):
        worker = ConversionWorker([], {"mute": False})
        v_br, a_br = worker.calculate_bitrate_for_size(1.0, {"duration": 60.0})
        self.assertGreaterEqual(v_br, 10)
        self.assertGreaterEqual(a_br, 32)
        self.assertLessEqual(a_br, 128)

    def _run_editor(self, settings, has_audio=True):
        worker = VideoEditorWorker(settings)
        captured = []

        def fake_run(cmd, duration, start_pct, step_pct):
            captured.append(list(cmd))
            return True

        worker._get_video_info = lambda ffprobe, inp, is_audio: {
            "width": 1280,
            "height": 720,
            "duration": 20.0,
            "bitrate": 3000000,
        }
        worker._has_audio_stream = lambda ffprobe, inp: has_audio
        worker._run_ffmpeg_cmd = fake_run

        finished = []
        worker.finished.connect(lambda ok, msg: finished.append((ok, msg)))
        with patch("modules.editor.video.worker_editor.get_ffmpeg_exe", return_value="ffmpeg.exe"), \
             patch("modules.editor.video.worker_editor.get_ffprobe_exe", return_value="ffprobe.exe"), \
             patch("modules.editor.video.worker_editor.os.path.exists", side_effect=lambda p: p == "ffmpeg.exe"):
            worker.run()
        self.assertTrue(finished and finished[0][0])
        return captured

    def test_editor_simple_trim_uses_stream_copy(self):
        cmds = self._run_editor({
            "input": "in.mp4",
            "output": "out.mp4",
            "markers": [0.25, 0.75],
            "is_inverted": False,
            "rotation": 0,
            "flip_h": False,
            "flip_v": False,
            "cc": {"brightness": 0, "contrast": 1, "saturation": 1},
            "overlay": None,
            "crop": None,
            "video_size": (1280, 720),
        })
        self.assertEqual(len(cmds), 1)
        cmd = cmds[0]
        self.assertIn("-ss", cmd)
        self.assertIn("-t", cmd)
        self.assertEqual(cmd[cmd.index("-c") + 1], "copy")

    def test_editor_complex_rotation_cc_and_crop_filter_complex(self):
        cmds = self._run_editor({
            "input": "in.mp4",
            "output": "out.mp4",
            "markers": [0.2, 0.5, 0.8],
            "is_inverted": False,
            "rotation": 90,
            "flip_h": True,
            "flip_v": False,
            "cc": {"brightness": 0.1, "contrast": 1.2, "saturation": 1.0},
            "overlay": {"type": "region", "x": 0.1, "y": 0.1, "w": 0.2, "h": 0.2, "opacity": 0.5, "color": "#ff0000", "path": ""},
            "crop": {"x": 0, "y": 0, "w": 640, "h": 360},
            "video_size": (1280, 720),
        })
        self.assertEqual(len(cmds), 1)
        cmd = cmds[0]
        self.assertIn("-filter_complex", cmd)
        fc = cmd[cmd.index("-filter_complex") + 1]
        self.assertIn("transpose=1", fc)
        self.assertIn("hflip", fc)
        self.assertIn("drawbox=", fc)
        self.assertIn("eq=brightness=0.1:contrast=1.2:saturation=1.0", fc)
        self.assertIn("crop=", fc)
        self.assertIn("concat=", fc)

    def test_is_dir_writable_and_unblock_readonly(self):
        import ctypes
        import tempfile
        from utils_io import is_dir_writable, unblock_file_system_attributes

        with tempfile.TemporaryDirectory() as tmp:
            ok, err = is_dir_writable(tmp)
            self.assertTrue(ok, err)

            # На несуществующем пути под файлом (невозможно создать директорию) — False
            blocker = os.path.join(tmp, "file_blocker")
            with open(blocker, "wb") as f:
                f.write(b"x")
            ok_bad, err_bad = is_dir_writable(os.path.join(blocker, "sub"))
            self.assertFalse(ok_bad)
            self.assertTrue(bool(err_bad))

            # Проверка снятия FILE_ATTRIBUTE_READONLY (0x1)
            if os.name == "nt":
                bin_f = os.path.join(tmp, "dummy_ffmpeg.exe")
                with open(bin_f, "wb") as f:
                    f.write(b"MZ")
                ctypes.windll.kernel32.SetFileAttributesW(bin_f, 0x1)
                self.assertTrue(bool(ctypes.windll.kernel32.GetFileAttributesW(bin_f) & 0x1))
                self.assertTrue(unblock_file_system_attributes(bin_f))
                self.assertFalse(bool(ctypes.windll.kernel32.GetFileAttributesW(bin_f) & 0x1))


if __name__ == "__main__":
    unittest.main()
