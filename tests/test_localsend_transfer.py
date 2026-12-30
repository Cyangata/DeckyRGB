"""Security and end-to-end tests for LocalSend Protocol v2.2 Export/Import."""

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
    def test_zero_trust_validator_blocks_injection_tampering_and_old_versions(self) -> None:
        settings = default_settings()
        valid_bytes = build_export_bytes(settings, "1.2.2")
        ok, parsed, err = validate_deckyrgb_config_payload(valid_bytes, "1.2.2")
        self.assertTrue(ok, err)
        assert parsed is not None

        # 1. Tampered settings without matching SHA-256 -> REJECTED
        tampered = json.loads(valid_bytes.decode("utf-8"))
        tampered["settings"]["blackout"] = True
        ok_t, _, _ = validate_deckyrgb_config_payload(json.dumps(tampered).encode("utf-8"), "1.2.2")
        self.assertFalse(ok_t)

        # 2. Code / extra key injection inside settings (even with recomputed SHA-256!) -> REJECTED
        injected = json.loads(valid_bytes.decode("utf-8"))
        injected["settings"]["exec_cmd"] = "rm -rf /"
        canonical = json.dumps(injected["settings"], sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
        injected["integrity_sha256"] = hashlib.sha256(canonical).hexdigest()
        ok_inj, _, _ = validate_deckyrgb_config_payload(json.dumps(injected).encode("utf-8"), "1.2.2")
        self.assertFalse(ok_inj)

        # 3. Older incompatible min_plugin_version (< 1.2.1) -> REJECTED
        old_ver = json.loads(valid_bytes.decode("utf-8"))
        old_ver["min_plugin_version"] = "1.0.0"
        ok_old, _, _ = validate_deckyrgb_config_payload(json.dumps(old_ver).encode("utf-8"), "1.2.2")
        self.assertFalse(ok_old)

        # 4. Newer min_plugin_version (> current) -> REJECTED
        future_ver = json.loads(valid_bytes.decode("utf-8"))
        future_ver["min_plugin_version"] = "9.9.9"
        ok_fut, _, _ = validate_deckyrgb_config_payload(json.dumps(future_ver).encode("utf-8"), "1.2.2")
        self.assertFalse(ok_fut)

    def test_export_blocks_uploads_caps_peers_to_3_and_hides_ips(self) -> None:
        async def _run() -> None:
            svc = LocalSendTransferService(logger=logging.getLogger("test-ls"), plugin_version="1.2.2")
            try:
                settings = default_settings()
                settings["download_effect"]["color_hex"] = "FF0000"
                st = await svc.start_export(settings, "1.2.2")
                self.assertEqual(st["mode"], "export")
                # Privacy check: NO IP, port, or MAC exposed in UI state
                self.assertNotIn("local_ip", st)
                self.assertNotIn("port", st)
                self.assertNotIn("url", st)

                # Register 5 peers -> UI state must cap to at most 3 and never include IPs
                for i in range(5):
                    svc._record_peer(
                        {"fingerprint": f"fp-{i}", "alias": f"Phone {i}", "port": 53317, "protocol": "http"},
                        f"192.168.1.{10 + i}",
                    )
                st2 = svc.get_state()
                self.assertEqual(len(st2["peers"]), 3)
                for p in st2["peers"]:
                    self.assertEqual(set(p.keys()), {"id", "alias", "device_type"})

                port = svc.bound_port
                # Upload attempt during export MUST return 403
                code_up, _ = await _http_req(port, "POST", "/api/localsend/v2/prepare-upload", b"{}")
                self.assertEqual(code_up, 403)

                # Download returns valid DeckyRGB config
                code_pd, pd_raw = await _http_req(port, "POST", "/api/localsend/v2/prepare-download")
                self.assertEqual(code_pd, 200)
                pd = json.loads(pd_raw.decode("utf-8"))
                sid = pd["sessionId"]
                fid = next(iter(pd["files"].keys()))
                code_dl, dl_raw = await _http_req(port, "GET", f"/api/localsend/v2/download?sessionId={sid}&fileId={fid}")
                self.assertEqual(code_dl, 200)
                ok, parsed, err = validate_deckyrgb_config_payload(dl_raw, "1.2.2")
                self.assertTrue(ok, err)
                assert parsed is not None
                self.assertEqual(parsed["download_effect"]["color_hex"], "FF0000")
            finally:
                await svc.stop()
                # Zero idle footprint after stop
                self.assertEqual(svc.get_state()["mode"], "idle")
                self.assertIsNone(svc._server)
                self.assertIsNone(svc._udp_transport)
                self.assertEqual(len(svc._bg_tasks), 0)

        asyncio.run(_run())

    def test_import_rejects_bad_then_recovers_recursively_for_valid_file(self) -> None:
        async def _run() -> None:
            svc = LocalSendTransferService(logger=logging.getLogger("test-ls"), plugin_version="1.2.2")
            try:
                st = await svc.start_import()
                self.assertEqual(st["mode"], "import")
                port = svc.bound_port

                # Download blocked in import mode
                code_dl, _ = await _http_req(port, "POST", "/api/localsend/v2/prepare-download")
                self.assertEqual(code_dl, 403)

                # 1. Send invalid JSON -> rejected (422), service stays listening for retry
                bad_bytes = b'{"hello": "world"}'
                prep_bad = json.dumps({
                    "info": {"alias": "Phone"},
                    "files": {"f1": {"id": "f1", "fileName": "bad.json", "size": len(bad_bytes), "fileType": "application/json"}},
                }).encode("utf-8")
                c1, r1 = await _http_req(port, "POST", "/api/localsend/v2/prepare-upload", prep_bad)
                self.assertEqual(c1, 200)
                j1 = json.loads(r1.decode("utf-8"))
                c2, _ = await _http_req(
                    port, "POST", f"/api/localsend/v2/upload?sessionId={j1['sessionId']}&fileId=f1&token={j1['files']['f1']}", bad_bytes
                )
                self.assertEqual(c2, 422)
                self.assertEqual(svc.get_state()["mode"], "import")
                self.assertFalse(svc.get_state()["has_staged_import"])

                # 2. Immediately send a valid DeckyRGB file -> succeeds & switches to ready_to_apply
                good_settings = default_settings()
                good_settings["download_effect"]["color_hex"] = "00FF00"
                good_bytes = build_export_bytes(good_settings, "1.2.2")
                sha = hashlib.sha256(good_bytes).hexdigest()
                prep_good = json.dumps({
                    "info": {"alias": "Phone"},
                    "files": {"f2": {"id": "f2", "fileName": "DeckyRGB-config.json", "size": len(good_bytes), "fileType": "application/json", "sha256": sha}},
                }).encode("utf-8")
                c3, r3 = await _http_req(port, "POST", "/api/localsend/v2/prepare-upload", prep_good)
                self.assertEqual(c3, 200)
                j3 = json.loads(r3.decode("utf-8"))
                c4, _ = await _http_req(
                    port, "POST", f"/api/localsend/v2/upload?sessionId={j3['sessionId']}&fileId=f2&token={j3['files']['f2']}", good_bytes
                )
                self.assertEqual(c4, 200)
                self.assertEqual(svc.get_state()["status"], "ready_to_apply")
                self.assertTrue(svc.get_state()["has_staged_import"])

                # 3. Apply atomically
                with tempfile.TemporaryDirectory() as td:
                    store = AtomicConfigStore(Path(td))
                    staged = svc.consume_staged_import()
                    assert staged is not None
                    store.replace_all_settings(staged)
                    self.assertEqual(store.data["download_effect"]["color_hex"], "00FF00")
            finally:
                await svc.stop()

        asyncio.run(_run())

    def test_idle_timeout_teardown_allows_immediate_restart_of_export_and_import(self) -> None:
        async def _run() -> None:
            svc = LocalSendTransferService(logger=logging.getLogger("test-ls"), plugin_version="1.2.4")
            try:
                settings = default_settings()
                st1 = await svc.start_export(settings, "1.2.4")
                self.assertEqual(st1["mode"], "export")
                # Force idle timeout expiration and invoke stop() from inside a background task
                svc._last_activity_mono = 0.0
                timeout_task = asyncio.create_task(svc.stop())
                svc._bg_tasks.append(timeout_task)
                await timeout_task
                self.assertEqual(svc.get_state()["mode"], "idle")
                self.assertIsNone(svc._server)
                self.assertIsNone(svc._udp_transport)

                # Restarting export and import immediately MUST succeed
                st2 = await svc.start_export(settings, "1.2.4")
                self.assertEqual(st2["mode"], "export")
                self.assertIsNotNone(svc._server)

                st3 = await svc.start_import()
                self.assertEqual(st3["mode"], "import")
                self.assertIsNotNone(svc._server)
            finally:
                await svc.stop()

        asyncio.run(_run())

    def test_chunked_upload_and_beta_version_pass_checksum_and_validation(self) -> None:
        async def _run() -> None:
            svc = LocalSendTransferService(logger=logging.getLogger("test-ls"), plugin_version="1.2.17-beta")
            try:
                await svc.start_import()
                port = svc._port
                good_settings = default_settings()
                good_settings["download_effect"]["color_hex"] = "59BDE9"
                good_bytes = build_export_bytes(good_settings, "1.2.17-beta")
                sha = hashlib.sha256(good_bytes).hexdigest()

                prep = json.dumps({
                    "info": {"alias": "iPhone"},
                    "files": {"f_chunk": {"id": "f_chunk", "fileName": "DeckyRGB-config.json", "size": len(good_bytes), "fileType": "application/json", "sha256": sha}},
                }).encode("utf-8")
                c1, r1 = await _http_req(port, "POST", "/api/localsend/v2/prepare-upload", prep)
                self.assertEqual(c1, 200)
                j1 = json.loads(r1.decode("utf-8"))

                # Send upload using Transfer-Encoding: chunked (as iOS/Flutter LocalSend clients do)
                mid = len(good_bytes) // 2
                p1, p2 = good_bytes[:mid], good_bytes[mid:]
                chunked_body = (
                    f"{len(p1):x}\r\n".encode("ascii") + p1 + b"\r\n"
                    + f"{len(p2):x}\r\n".encode("ascii") + p2 + b"\r\n"
                    + b"0\r\n\r\n"
                )
                reader, writer = await asyncio.open_connection("127.0.0.1", port)
                try:
                    req = (
                        f"POST /api/localsend/v2/upload?sessionId={j1['sessionId']}&fileId=f_chunk&token={j1['files']['f_chunk']} HTTP/1.1\r\n"
                        f"Host: 127.0.0.1:{port}\r\n"
                        f"Transfer-Encoding: chunked\r\n"
                        f"Connection: close\r\n\r\n"
                    ).encode("ascii") + chunked_body
                    writer.write(req)
                    await writer.drain()
                    resp = await reader.read()
                finally:
                    writer.close()
                    await writer.wait_closed()

                status_code = int(resp.split(b"\r\n", 1)[0].split()[1])
                self.assertEqual(status_code, 200)
                self.assertEqual(svc.get_state()["status"], "ready_to_apply")
                self.assertEqual(svc.get_state()["error"], "")
                self.assertTrue(svc.get_state()["has_staged_import"])
            finally:
                await svc.stop()

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
