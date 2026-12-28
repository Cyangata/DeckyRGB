"""End-to-end tests for LocalSend Protocol v2.2 Export/Import mode isolation & validation."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "py_modules"))

from deckyrgb.storage.atomic_store import AtomicConfigStore, default_settings
from deckyrgb.updater.localsend_service import (
    LocalSendTransferService,
    build_export_bytes,
    validate_deckyrgb_config_payload,
)


async def _http_req(port: int, method: str, path: str, body: bytes = b"") -> tuple[int, bytes]:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    try:
        req = (
            f"{method} {path} HTTP/1.1\r\n"
            f"Host: 127.0.0.1:{port}\r\n"
            f"Content-Length: {len(body)}\r\n"
            f"Connection: close\r\n\r\n"
        ).encode("ascii") + body
        writer.write(req)
        await writer.drain()
        raw = await reader.read()
        head, _, resp_body = raw.partition(b"\r\n\r\n")
        status_line = head.split(b"\r\n", 1)[0].decode("ascii", errors="ignore")
        code = int(status_line.split()[1])
        return (code, resp_body)
    finally:
        writer.close()
        await writer.wait_closed()


class TestLocalSendTransfer(unittest.TestCase):
    def test_export_blocks_uploads_and_serves_valid_config_as_deckyrgb(self) -> None:
        async def _run() -> None:
            svc = LocalSendTransferService(logger=logging.getLogger("test-ls"))
            try:
                settings = default_settings()
                settings["download_effect"]["color_hex"] = "FF0000"
                st = await svc.start_export(settings, "1.2.1")
                self.assertEqual(st["alias"], "DeckyRGB")
                self.assertEqual(st["mode"], "export")
                port = st["port"]

                # 1. Info announces DeckyRGB with download=True
                code, info_raw = await _http_req(port, "GET", "/api/localsend/v2/info")
                self.assertEqual(code, 200)
                info = json.loads(info_raw.decode("utf-8"))
                self.assertEqual(info["alias"], "DeckyRGB")
                self.assertTrue(info["download"])

                # 2. Export mode MUST reject any incoming upload attempt with 403
                code_up, _ = await _http_req(port, "POST", "/api/localsend/v2/prepare-upload", b"{}")
                self.assertEqual(code_up, 403)

                # 3. Prepare-download + download returns valid DeckyRGB config JSON
                code_pd, pd_raw = await _http_req(port, "POST", "/api/localsend/v2/prepare-download")
                self.assertEqual(code_pd, 200)
                pd = json.loads(pd_raw.decode("utf-8"))
                sid = pd["sessionId"]
                fid = next(iter(pd["files"].keys()))

                code_dl, dl_raw = await _http_req(
                    port, "GET", f"/api/localsend/v2/download?sessionId={sid}&fileId={fid}"
                )
                self.assertEqual(code_dl, 200)
                ok, parsed, err = validate_deckyrgb_config_payload(dl_raw)
                self.assertTrue(ok, err)
                assert parsed is not None
                self.assertEqual(parsed["download_effect"]["color_hex"], "FF0000")
            finally:
                await svc.stop()

        asyncio.run(_run())

    def test_import_validates_rejects_bad_json_and_stages_ready_to_apply(self) -> None:
        async def _run() -> None:
            svc = LocalSendTransferService(logger=logging.getLogger("test-ls"))
            try:
                st = await svc.start_import()
                self.assertEqual(st["mode"], "import")
                port = st["port"]

                # Download endpoint MUST be blocked in import mode (403)
                code_dl, _ = await _http_req(port, "POST", "/api/localsend/v2/prepare-download")
                self.assertEqual(code_dl, 403)

                # 1. Reject random non-DeckyRGB JSON file with 422
                bad_bytes = b'{"hello": "world"}'
                prep_bad = json.dumps(
                    {
                        "info": {"alias": "Phone"},
                        "files": {
                            "f1": {
                                "id": "f1",
                                "fileName": "random.json",
                                "size": len(bad_bytes),
                                "fileType": "application/json",
                            }
                        },
                    }
                ).encode("utf-8")
                c1, r1 = await _http_req(port, "POST", "/api/localsend/v2/prepare-upload", prep_bad)
                self.assertEqual(c1, 200)
                j1 = json.loads(r1.decode("utf-8"))
                c2, _ = await _http_req(
                    port,
                    "POST",
                    f"/api/localsend/v2/upload?sessionId={j1['sessionId']}&fileId=f1&token={j1['files']['f1']}",
                    bad_bytes,
                )
                self.assertEqual(c2, 422)
                self.assertFalse(svc.get_state()["has_staged_import"])

                # 2. Accept genuine DeckyRGB export file -> transitions to ready_to_apply
                good_settings = default_settings()
                good_settings["download_effect"]["color_hex"] = "00FF00"
                good_bytes = build_export_bytes(good_settings, "1.2.1")
                sha = hashlib.sha256(good_bytes).hexdigest()
                prep_good = json.dumps(
                    {
                        "info": {"alias": "Phone"},
                        "files": {
                            "f2": {
                                "id": "f2",
                                "fileName": "DeckyRGB-config.json",
                                "size": len(good_bytes),
                                "fileType": "application/json",
                                "sha256": sha,
                            }
                        },
                    }
                ).encode("utf-8")
                c3, r3 = await _http_req(port, "POST", "/api/localsend/v2/prepare-upload", prep_good)
                self.assertEqual(c3, 200)
                j3 = json.loads(r3.decode("utf-8"))
                c4, _ = await _http_req(
                    port,
                    "POST",
                    f"/api/localsend/v2/upload?sessionId={j3['sessionId']}&fileId=f2&token={j3['files']['f2']}",
                    good_bytes,
                )
                self.assertEqual(c4, 200)
                self.assertEqual(svc.get_state()["status"], "ready_to_apply")
                self.assertTrue(svc.get_state()["has_staged_import"])

                # 3. Apply staged config atomically to AtomicConfigStore
                with tempfile.TemporaryDirectory() as td:
                    store = AtomicConfigStore(Path(td))
                    staged = svc.consume_staged_import()
                    assert staged is not None
                    store.replace_all_settings(staged)
                    self.assertEqual(store.data["download_effect"]["color_hex"], "00FF00")
            finally:
                await svc.stop()

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
