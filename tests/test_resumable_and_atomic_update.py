"""Tests for resumable HTTP Range downloads, ETA/speed formatting, and crash-safe atomic plugin swaps."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "py_modules"))

from deckyrgb.updater.plugin_updater import PluginUpdater
from deckyrgb.updater.resumable_downloader import (
    DownloadProgress,
    ResumableDownloader,
    format_eta,
    format_speed,
)


def _create_plugin_zip(zip_path: Path, version: str, main_py_content: str = "class Plugin:\n    pass\n") -> None:
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("DeckyRGB/plugin.json", json.dumps({"name": "DeckyRGB", "author": "Cyangata"}))
        zf.writestr("DeckyRGB/package.json", json.dumps({"name": "deckyrgb", "version": version}))
        zf.writestr("DeckyRGB/main.py", main_py_content)
        zf.writestr("DeckyRGB/dist/index.js", "export default function() {};")


class TestResumableAndAtomicUpdate(unittest.IsolatedAsyncioTestCase):
    def test_speed_and_eta_formatting(self) -> None:
        self.assertEqual(format_speed(512_000), "500 KB/s")
        self.assertEqual(format_speed(2_621_440), "2.5 MB/s")
        self.assertEqual(format_eta(10_000_000, 1_000_000), "~10s")
        self.assertEqual(format_eta(135_000_000, 1_000_000), "~2m 15s")
        self.assertEqual(format_eta(3_660_000_000, 1_000_000), "~1h 01m")
        self.assertEqual(format_eta(1000, 0), "")

    async def test_resumable_download_recovers_from_mid_transfer_cut_preserving_partial(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            scripts_dir = tmp_path / "scripts"
            scripts_dir.mkdir()

            payload = b"\x7fELF" + (b"A" * 8192) + (b"B" * 8192)
            expected_sha = hashlib.sha256(payload).hexdigest()

            # Mock fetch_verify.sh: Attempt 1 writes first half to .part and exits 18 (network drop).
            # Attempt 2 verifies --resume and preserved .part, writes second half, and succeeds!
            mock_script = scripts_dir / "fetch_verify.sh"
            mock_script.write_text(
                "#!/usr/bin/env bash\n"
                "set -euo pipefail\n"
                "DEST=\"$2\"\n"
                "RESUME=\"${6:-}\"\n"
                "PART=\"${DEST}.part\"\n"
                "if [[ ! -s \"$PART\" ]]; then\n"
                "  python3 -c 'import sys; open(sys.argv[1], \"wb\").write(b\"\\x7fELF\" + b\"A\"*8192)' \"$PART\"\n"
                "  echo 'ERROR: Download interrupted (curl 18)' >&2\n"
                "  exit 18\n"
                "fi\n"
                "[[ \"$RESUME\" == \"--resume\" ]] || { echo 'MISSING RESUME FLAG' >&2; exit 99; }\n"
                "python3 -c 'import sys; open(sys.argv[1], \"ab\").write(b\"B\"*8192)' \"$PART\"\n"
                "mv -f \"$PART\" \"$DEST\"\n"
                "SHA=$(sha256sum \"$DEST\" | awk '{print $1}')\n"
                "printf 'OK:%s\\n' \"$SHA\"\n",
                encoding="utf-8",
            )
            mock_script.chmod(0o755)

            dl = ResumableDownloader(logging.getLogger("test"), scripts_dir)
            events: list[DownloadProgress] = []

            async def _capture(p: DownloadProgress) -> None:
                events.append(p)

            dest = tmp_path / "OpenRGB.AppImage"
            with (
                patch.object(dl, "probe_remote", return_value=(len(payload), True)),
                patch("deckyrgb.updater.resumable_downloader.asyncio.sleep", return_value=None),
            ):
                ok, sha = await dl.download(
                    url="https://codeberg.org/OpenRGB/OpenRGB/releases/download/release_1.1/test.AppImage",
                    dest=dest,
                    expected_sha256=expected_sha,
                    magic_type="elf",
                    on_progress=_capture,
                )

            self.assertTrue(ok, f"Expected resumable download to succeed, got: {sha}")
            self.assertEqual(sha, expected_sha)
            self.assertEqual(dest.read_bytes(), payload)
            self.assertTrue(any(e.stage == "retrying" for e in events))
            self.assertTrue(any(e.resumed for e in events))

    def test_atomic_plugin_update_success_and_rejects_corrupt_archive_without_touching_live(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plugin_dir = root / "plugins" / "DeckyRGB"
            plugin_dir.mkdir(parents=True)
            (plugin_dir / "plugin.json").write_text('{"name":"DeckyRGB"}', encoding="utf-8")
            (plugin_dir / "package.json").write_text('{"name":"deckyrgb","version":"1.1.0"}', encoding="utf-8")
            (plugin_dir / "main.py").write_text("class Plugin:\n    v = 1\n", encoding="utf-8")
            (plugin_dir / "dist").mkdir()
            (plugin_dir / "dist" / "index.js").write_text("old", encoding="utf-8")

            updater = PluginUpdater(
                logger=logging.getLogger("test"),
                plugin_dir=plugin_dir,
                scripts_dir=root / "scripts",
                runtime_dir=root / "runtime",
            )

            # 1. Corrupt archive (broken main.py syntax) MUST be rejected with live v1.1.0 100% untouched
            bad_zip = root / "bad.zip"
            _create_plugin_zip(bad_zip, "1.1.1", main_py_content="def broken(:\n")
            ok_bad, err_bad = updater.atomic_install_from_zip(bad_zip)
            self.assertFalse(ok_bad)
            self.assertIn("Syntax error", err_bad)
            self.assertEqual(json.loads((plugin_dir / "package.json").read_text())["version"], "1.1.0")

            # 2. Valid archive atomically swaps v1.1.0 -> v1.1.1 with zero leftover staging/backup dirs
            good_zip = root / "good.zip"
            _create_plugin_zip(good_zip, "1.1.1")
            ok_good, _ = updater.atomic_install_from_zip(good_zip)
            self.assertTrue(ok_good)
            self.assertEqual(json.loads((plugin_dir / "package.json").read_text())["version"], "1.1.1")
            siblings = [p.name for p in (root / "plugins").iterdir()]
            self.assertEqual(siblings, ["DeckyRGB"])

    def test_atomic_swap_rolls_back_on_rename_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plugin_dir = root / "plugins" / "DeckyRGB"
            plugin_dir.mkdir(parents=True)
            (plugin_dir / "plugin.json").write_text('{"name":"DeckyRGB"}', encoding="utf-8")
            (plugin_dir / "package.json").write_text('{"name":"deckyrgb","version":"1.1.0"}', encoding="utf-8")
            (plugin_dir / "main.py").write_text("class Plugin:\n    pass\n", encoding="utf-8")
            (plugin_dir / "dist").mkdir()
            (plugin_dir / "dist" / "index.js").write_text("original", encoding="utf-8")

            updater = PluginUpdater(
                logger=logging.getLogger("test"),
                plugin_dir=plugin_dir,
                scripts_dir=root / "scripts",
                runtime_dir=root / "runtime",
            )
            good_zip = root / "good.zip"
            _create_plugin_zip(good_zip, "1.1.1")

            real_rename = os.rename
            calls = 0

            def _failing_second_rename(src: object, dst: object) -> None:
                nonlocal calls
                calls += 1
                if calls == 2:
                    raise OSError("Simulated power/IO fault during swap")
                real_rename(src, dst)  # type: ignore[arg-type]

            with patch("deckyrgb.updater.plugin_updater.os.rename", side_effect=_failing_second_rename):
                ok, err = updater.atomic_install_from_zip(good_zip)

            self.assertFalse(ok)
            self.assertIn("rolled back", err.lower())
            # Original v1.1.0 installation is 100% restored!
            self.assertEqual((plugin_dir / "dist" / "index.js").read_text(), "original")
            self.assertEqual(json.loads((plugin_dir / "package.json").read_text())["version"], "1.1.0")


if __name__ == "__main__":
    unittest.main()
