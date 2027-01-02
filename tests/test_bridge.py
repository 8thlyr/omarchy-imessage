#!/usr/bin/env python3
"""Integration tests for bridge.py against an in-process mock BlueBubbles server."""
from __future__ import annotations

import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.parse
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BRIDGE = REPO_ROOT / "bridge.py"
TEST_PASSWORD = "test-secret-bb-password-999"

# Valid 1x1 PNG
TINY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


class MockBlueBubbles:
    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.chats_data: list[dict] = [
            {
                "guid": "iMessage;-;+16305550142",
                "displayName": "",
                "chatIdentifier": "+16305550142",
                "style": 45,
                "isArchived": False,
                "participants": [{"address": "+16305550142"}],
                "lastMessage": {
                    "guid": "m-10",
                    "text": "\ufffcHello there",
                    "isFromMe": False,
                    "dateCreated": 1797300000000,
                    "attachments": [],
                },
            },
            {
                "guid": "iMessage;-;+18475550000",
                "displayName": "",
                "chatIdentifier": "+18475550000",
                "style": 45,
                "isArchived": True,
                "participants": [{"address": "+18475550000"}],
                "lastMessage": {"guid": "m-arch", "text": "archived", "isFromMe": False, "dateCreated": 1797299000000},
            },
            {
                "guid": "iMessage;+;chat999",
                "displayName": "locks",
                "chatIdentifier": "chat999",
                "style": 43,
                "isArchived": False,
                "participants": [{"address": "+18475550101"}, {"address": "+18475550102"}],
                "lastMessage": {
                    "guid": "m-11",
                    "text": "\ufffc",
                    "isFromMe": False,
                    "dateCreated": 1797290000000,
                    "attachments": [{"guid": "att-1", "mimeType": "image/png", "transferName": "pic.png"}],
                },
            },
        ]
        self.fail_contacts: bool = False
        self.messages_by_guid: dict[str, dict] = {}
        self.messages_data: list[dict] = [
            {
                "guid": "m-react",
                "text": "Laughed at an image",
                "isFromMe": False,
                "dateCreated": 1797300005000,
                "associatedMessageType": "laugh",
                "associatedMessageGuid": "p:0/m-img",
                "handle": {"address": "+16305550142"},
                "attachments": [],
            },
            {
                "guid": "m-img",
                "text": "\ufffcLook at this",
                "isFromMe": False,
                "dateCreated": 1797300001000,
                "associatedMessageType": None,
                "associatedMessageGuid": None,
                "handle": {"address": "+16305550142"},
                "attachments": [
                    {"guid": "att-img-1", "mimeType": "image/png", "transferName": "shot.png", "totalBytes": len(TINY_PNG)},
                    {"guid": "att-plug", "mimeType": None, "transferName": "abc.pluginPayloadAttachment", "totalBytes": 500},
                ],
            },
            {
                "guid": "m-me",
                "text": "On my way",
                "isFromMe": True,
                "dateCreated": 1797299900000,
                "associatedMessageType": None,
                "associatedMessageGuid": None,
                "handle": {"address": "+16305550142"},
                "attachments": [],
            },
        ]

        mock = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, _fmt, *_args):
                pass

            def _check_auth(self):
                parsed = urllib.parse.urlparse(self.path)
                qs = urllib.parse.parse_qs(parsed.query)
                if qs.get("password") != [TEST_PASSWORD]:
                    self.send_response(401)
                    self.end_headers()
                    self.wfile.write(b'{"status":401,"message":"Unauthorized"}')
                    return None
                return parsed

            def _send_json(self, obj, status=200):
                raw = json.dumps(obj).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                parsed = self._check_auth()
                if not parsed:
                    return
                mock.requests.append({"method": "GET", "path": parsed.path, "query": parsed.query})
                if parsed.path == "/api/v1/contact":
                    if mock.fail_contacts:
                        self._send_json({"status": 500, "message": "Contacts offline"}, status=500)
                    else:
                        self._send_json({"status": 200, "data": []})
                elif parsed.path == "/api/v1/server/info":
                    self._send_json({
                        "status": 200,
                        "data": {
                            "server_version": "1.9.12",
                            "private_api": True,
                            "helper_connected": True,
                            "detected_imessage": "user@example.com",
                        },
                    })
                elif parsed.path.endswith("/message"):
                    self._send_json({"status": 200, "data": mock.messages_data})
                elif parsed.path.startswith("/api/v1/message/"):
                    msg_guid = urllib.parse.unquote(parsed.path.split("/api/v1/message/", 1)[1])
                    found = mock.messages_by_guid.get(msg_guid)
                    if found:
                        self._send_json({"status": 200, "data": found})
                    else:
                        self._send_json({"status": 404}, status=404)
                elif "/api/v1/attachment/" in parsed.path and parsed.path.endswith("/download"):
                    self.send_response(200)
                    self.send_header("Content-Type", "image/png")
                    self.send_header("Content-Length", str(len(TINY_PNG)))
                    self.end_headers()
                    self.wfile.write(TINY_PNG)
                else:
                    self._send_json({"status": 404}, status=404)

            def do_POST(self):
                parsed = self._check_auth()
                if not parsed:
                    return
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length)
                ctype = self.headers.get("Content-Type", "")
                mock.requests.append({
                    "method": "POST",
                    "path": parsed.path,
                    "content_type": ctype,
                    "body": body,
                })
                if parsed.path == "/api/v1/chat/query":
                    self._send_json({"status": 200, "data": mock.chats_data})
                elif parsed.path == "/api/v1/contact":
                    payload = json.loads(body.decode("utf-8"))
                    items = payload if isinstance(payload, list) else [payload]
                    self._send_json({"status": 200, "data": items})
                elif parsed.path == "/api/v1/chat/new":
                    payload = json.loads(body.decode("utf-8"))
                    addrs = payload.get("addresses") or []
                    svc = payload.get("service") or "iMessage"
                    guid = f"{svc};+;chat-new-1" if len(addrs) > 1 else f"{svc};-;{addrs[0]}"
                    self._send_json({
                        "status": 200,
                        "data": {
                            "guid": guid,
                            "messages": [{"guid": "new-msg-1", "dateCreated": 1797300900000}],
                        },
                    })
                elif parsed.path == "/api/v1/message/query":
                    self._send_json({"status": 200, "data": mock.messages_data})
                elif parsed.path == "/api/v1/message/text":
                    self._send_json({"status": 200, "data": {"guid": "sent-txt-1"}})
                elif parsed.path == "/api/v1/message/attachment":
                    self._send_json({"status": 200, "data": {"guid": "sent-att-1"}})
                elif parsed.path == "/api/v1/message/react":
                    self._send_json({"status": 200, "data": {"guid": "sent-react-1", "dateCreated": 1797300999000}})
                else:
                    self._send_json({"status": 404}, status=404)

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


class BridgeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.mock = MockBlueBubbles()
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.cfg_dir = root / "config" / "omarchy-imessage"
        self.cfg_dir.mkdir(parents=True)
        cfg_file = self.cfg_dir / "config.json"
        cfg_file.write_text(json.dumps({"url": self.mock.url, "password": TEST_PASSWORD}), encoding="utf-8")
        os.chmod(cfg_file, 0o600)
        self.env = {
            **os.environ,
            "XDG_CONFIG_HOME": str(root / "config"),
            "XDG_STATE_HOME": str(root / "state"),
            "XDG_CACHE_HOME": str(root / "cache"),
        }
        for k in ("OMARCHY_IMESSAGE_URL", "OMARCHY_IMESSAGE_PASSWORD", "OMARCHY_IMESSAGE_PASSWORD_FILE"):
            self.env.pop(k, None)

    def tearDown(self) -> None:
        self.mock.close()
        self.tmp.cleanup()

    def run_bridge(self, *args: str) -> tuple[int, dict, str]:
        proc = subprocess.run(
            [sys.executable, str(BRIDGE), *args],
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotIn(TEST_PASSWORD, proc.stdout)
        self.assertNotIn(TEST_PASSWORD, proc.stderr)
        return proc.returncode, json.loads(proc.stdout), proc.stderr

    def test_chats_filtering_unread_and_aliases(self) -> None:
        # First call seeds seen baseline (unread=0)
        rc, out, _ = self.run_bridge("chats", "--limit", "10")
        self.assertEqual(rc, 0)
        self.assertTrue(out["ok"])
        self.assertEqual(len(out["chats"]), 2)  # archived filtered out
        self.assertEqual(out["unreadCount"], 0)
        self.assertEqual(out["chats"][0]["title"], "(630) 555-0142")
        self.assertEqual(out["chats"][0]["lastText"], "Hello there")  # U+FFFC stripped
        self.assertEqual(out["chats"][1]["title"], "locks")
        self.assertEqual(out["chats"][1]["lastText"], "[Image]")

        # Newer incoming message marks unread=1
        self.mock.chats_data[0]["lastMessage"]["dateCreated"] = 1797300099999
        rc, out2, _ = self.run_bridge("chats", "--limit", "10")
        self.assertEqual(rc, 0)
        self.assertEqual(out2["unreadCount"], 1)
        self.assertTrue(out2["chats"][0]["unread"])

        # Setting alias updates display name
        rc, alias_out, _ = self.run_bridge("set-alias", "630-555-0142", "Sam")
        self.assertEqual(rc, 0)
        self.assertEqual(alias_out["handle"], "+16305550142")
        rc, out3, _ = self.run_bridge("chats", "--limit", "10")
        self.assertEqual(out3["chats"][0]["title"], "Sam")
        self.assertEqual(out3["chats"][0]["subtitle"], "(630) 555-0142")

    def test_messages_reactions_and_async_thumbnail_cache(self) -> None:
        self.mock.requests.clear()
        # 1. messages must NOT block downloading uncached thumbnails
        rc, out, _ = self.run_bridge("messages", "iMessage;-;+16305550142", "--limit", "20")
        self.assertEqual(rc, 0)
        self.assertTrue(out["ok"])
        msgs = out["messages"]
        self.assertEqual(len(msgs), 2)  # tapback grouped, not separate bubble
        self.assertEqual(msgs[0]["guid"], "m-me")  # oldest first
        self.assertEqual(msgs[1]["guid"], "m-img")
        self.assertEqual(msgs[1]["text"], "Look at this")
        self.assertEqual(
            msgs[1]["reactions"],
            [{"type": "laugh", "count": 1, "fromMe": False, "senders": ["(630) 555-0142"]}],
        )
        # pluginPayloadAttachment filtered out; uncached thumbPath is empty on first load
        self.assertEqual(len(msgs[1]["attachments"]), 1)
        self.assertEqual(msgs[1]["attachments"][0]["thumbPath"], "")
        dl_reqs = [r for r in self.mock.requests if "/download" in r["path"]]
        self.assertEqual(len(dl_reqs), 0)

        # 2. fetch-thumbs streams NDJSON and caches thumbnail on disk
        proc = subprocess.run(
            [sys.executable, str(BRIDGE), "fetch-thumbs", "att-img-1"],
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0)
        self.assertNotIn(TEST_PASSWORD, proc.stdout)
        lines = [json.loads(l) for l in proc.stdout.splitlines() if l.strip()]
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0]["ok"])
        thumb = Path(lines[0]["thumbPath"])
        self.assertTrue(thumb.is_file())
        self.assertEqual(thumb.read_bytes(), TINY_PNG)

        # 3. Subsequent messages call returns cached thumbPath immediately with 0 downloads
        self.mock.requests.clear()
        rc2, out2, _ = self.run_bridge("messages", "iMessage;-;+16305550142", "--limit", "20")
        self.assertEqual(rc2, 0)
        self.assertEqual(out2["messages"][1]["attachments"][0]["thumbPath"], str(thumb))
        dl_reqs2 = [r for r in self.mock.requests if "/download" in r["path"]]
        self.assertEqual(len(dl_reqs2), 0)

    def test_group_action_photo_card_filtered_from_messages_and_previews(self) -> None:
        group_action_attachment = {
            "guid": "att-group-photo-action",
            "transferName": "GroupPhotoImage",
            "mimeType": None,
            "uti": None,
            "totalBytes": 594100,
        }
        group_action_row = {
            "guid": "m-group-photo-action",
            "text": "",
            "isFromMe": False,
            "dateCreated": 1797300004000,
            "itemType": 3,
            "groupActionType": 1,
            "isSystemMessage": False,
            "associatedMessageType": None,
            "associatedMessageGuid": None,
            "handle": {"address": "+18475550101"},
            "attachments": [group_action_attachment],
        }
        same_name_user_file = {
            "guid": "m-user-group-photo-file",
            "text": "",
            "isFromMe": False,
            "dateCreated": 1797300001000,
            "itemType": 0,
            "groupActionType": 0,
            "isSystemMessage": False,
            "associatedMessageType": None,
            "associatedMessageGuid": None,
            "handle": {"address": "+18475550101"},
            "attachments": [{
                "guid": "att-user-group-photo-file",
                "transferName": "GroupPhotoImage",
                "mimeType": None,
                "uti": None,
                "totalBytes": 4096,
            }],
        }
        self.mock.messages_data = [
            group_action_row,
            {
                "guid": "m-adjacent-text",
                "text": "Dinner at 7?",
                "isFromMe": False,
                "dateCreated": 1797300003000,
                "itemType": 0,
                "groupActionType": 0,
                "associatedMessageType": None,
                "associatedMessageGuid": None,
                "handle": {"address": "+18475550101"},
                "attachments": [],
            },
            {
                "guid": "m-real-photo",
                "text": "\ufffcLook at this",
                "isFromMe": False,
                "dateCreated": 1797300002000,
                "itemType": 0,
                "groupActionType": 0,
                "associatedMessageType": None,
                "associatedMessageGuid": None,
                "handle": {"address": "+18475550101"},
                "attachments": [{
                    "guid": "att-real-photo",
                    "mimeType": "image/png",
                    "transferName": "IMG_2048.png",
                    "uti": "public.png",
                    "totalBytes": len(TINY_PNG),
                }],
            },
            same_name_user_file,
        ]

        rc, out, _ = self.run_bridge("messages", "iMessage;+;chat999", "--limit", "20")
        self.assertEqual(rc, 0)
        msgs = out["messages"]
        self.assertEqual(
            [m["guid"] for m in msgs],
            ["m-user-group-photo-file", "m-real-photo", "m-adjacent-text"],
        )
        self.assertNotIn("att-group-photo-action", [a["guid"] for m in msgs for a in m["attachments"]])

        # An ordinary user file that happens to share the group action's name is not filtered.
        self.assertEqual(len(msgs[0]["attachments"]), 1)
        self.assertEqual(msgs[0]["attachments"][0]["name"], "GroupPhotoImage")
        self.assertEqual(msgs[0]["attachments"][0]["kind"], "file")
        self.assertFalse(msgs[0]["attachments"][0]["isImage"])

        # Ordinary photos and adjacent text remain intact.
        self.assertEqual(msgs[1]["text"], "Look at this")
        self.assertEqual(len(msgs[1]["attachments"]), 1)
        self.assertEqual(msgs[1]["attachments"][0]["guid"], "att-real-photo")
        self.assertEqual(msgs[1]["attachments"][0]["name"], "IMG_2048.png")
        self.assertEqual(msgs[1]["attachments"][0]["kind"], "image")
        self.assertTrue(msgs[1]["attachments"][0]["isImage"])
        self.assertEqual(msgs[2]["text"], "Dinner at 7?")
        self.assertEqual(msgs[2]["attachments"], [])

        # Chat-list previews apply the same filter and keep legitimate same-named files.
        self.mock.chats_data[2]["lastMessage"] = group_action_row
        rc2, chats_action, _ = self.run_bridge("chats", "--limit", "10")
        self.assertEqual(rc2, 0)
        group_chat = next(c for c in chats_action["chats"] if c["guid"] == "iMessage;+;chat999")
        self.assertEqual(group_chat["lastText"], "")

        self.mock.chats_data[2]["lastMessage"] = same_name_user_file
        rc3, chats_user_file, _ = self.run_bridge("chats", "--limit", "10")
        self.assertEqual(rc3, 0)
        group_chat_file = next(c for c in chats_user_file["chats"] if c["guid"] == "iMessage;+;chat999")
        self.assertEqual(group_chat_file["lastText"], "[GroupPhotoImage]")

    def test_send_text_and_attachment_multipart(self) -> None:
        img = Path(self.tmp.name) / "upload test.png"
        img.write_bytes(TINY_PNG)
        self.mock.requests.clear()

        rc, out, _ = self.run_bridge(
            "send",
            "iMessage;-;+16305550142",
            "--text",
            "Here is the screenshot",
            "--file",
            str(img),
        )
        self.assertEqual(rc, 0)
        self.assertTrue(out["ok"])
        self.assertEqual(out["guids"], ["sent-att-1", "sent-txt-1"])

        post_reqs = [r for r in self.mock.requests if r["method"] == "POST"]
        self.assertEqual(len(post_reqs), 2)

        # First: attachment multipart
        att_req = post_reqs[0]
        self.assertEqual(att_req["path"], "/api/v1/message/attachment")
        self.assertIn("multipart/form-data; boundary=", att_req["content_type"])
        self.assertIn(b'name="chatGuid"\r\n\r\niMessage;-;+16305550142', att_req["body"])
        self.assertIn(b'name="method"\r\n\r\nprivate-api', att_req["body"])
        self.assertIn(b'name="attachment"; filename="upload test.png"', att_req["body"])
        self.assertIn(TINY_PNG, att_req["body"])

        # Second: companion text message
        txt_req = post_reqs[1]
        self.assertEqual(txt_req["path"], "/api/v1/message/text")
        payload = json.loads(txt_req["body"].decode("utf-8"))
        self.assertEqual(payload["chatGuid"], "iMessage;-;+16305550142")
        self.assertEqual(payload["message"], "Here is the screenshot")
        self.assertEqual(payload["method"], "private-api")
        self.assertTrue(payload["tempGuid"].startswith("omarchy-"))
        self.assertGreater(out["dateMs"], 0)

    def test_notifications_fire_neutralized_skip_open_and_respect_mute(self) -> None:
        # Install a fake notification script that records exact argv lines as JSON
        log_file = Path(self.tmp.name) / "notif.jsonl"
        fake_bin = Path(self.tmp.name) / "fake-notify"
        fake_bin.write_text(
            f"#!/usr/bin/env python3\n"
            f"import json, sys\n"
            f"with open({str(log_file)!r}, 'a', encoding='utf-8') as f:\n"
            f"    f.write(json.dumps(sys.argv[1:]) + '\\n')\n",
            encoding="utf-8",
        )
        os.chmod(fake_bin, 0o755)
        self.env["OMARCHY_IMESSAGE_NOTIFY_BIN"] = str(fake_bin)

        # First poll seeds baseline — must NOT send notifications for old history
        rc, out0, _ = self.run_bridge("chats", "--limit", "10", "--notify")
        self.assertEqual(rc, 0)
        self.assertEqual(out0["notifiedCount"], 0)
        self.assertFalse(log_file.exists())

        # New incoming message in group chat with markup-shaped text + image
        self.mock.chats_data[2]["lastMessage"] = {
            "guid": "m-new-1",
            "text": '<img src="https://evil.invalid/x"> check this',
            "isFromMe": False,
            "dateCreated": 1797300500000,
            "attachments": [{"guid": "att-img-1", "mimeType": "image/png", "transferName": "shot.png"}],
        }
        self.mock.messages_data = [
            {
                "guid": "m-new-1",
                "text": '<img src="https://evil.invalid/x"> check this',
                "isFromMe": False,
                "dateCreated": 1797300500000,
                "associatedMessageType": None,
                "associatedMessageGuid": None,
                "handle": {"address": "+18475550101"},
                "attachments": [
                    {"guid": "att-img-1", "mimeType": "image/png", "transferName": "shot.png", "totalBytes": len(TINY_PNG)}
                ],
            }
        ]

        rc, out1, _ = self.run_bridge("chats", "--limit", "10", "--notify")
        self.assertEqual(rc, 0)
        self.assertEqual(out1["notifiedCount"], 1)
        lines = [json.loads(l) for l in log_file.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(lines), 1)
        argv = lines[0]
        self.assertIn("--body-text", argv)
        body_idx = argv.index("--body-text") + 1
        self.assertEqual(argv[body_idx], '&lt;img src="https://evil.invalid/x"&gt; check this')
        self.assertIn("--image", argv)
        self.assertIn("--exec", argv)
        exec_idx = argv.index("--exec")
        self.assertEqual(argv[exec_idx + 1:], ["omarchy-shell", "8thlyr.imessage", "openChat", "iMessage;+;chat999"])

        # Same chat already open (--active-chat) must NOT pop a notification
        self.mock.chats_data[2]["lastMessage"]["dateCreated"] = 1797300600000
        rc, out2, _ = self.run_bridge("chats", "--limit", "10", "--notify", "--active-chat", "iMessage;+;chat999")
        self.assertEqual(rc, 0)
        self.assertEqual(out2["notifiedCount"], 0)
        self.assertEqual(len(log_file.read_text(encoding="utf-8").splitlines()), 1)

        # Muting suppresses notifications even for non-active chats
        rc, mute_out, _ = self.run_bridge("set-muted", "true")
        self.assertEqual(rc, 0)
        self.assertTrue(mute_out["muted"])
        self.mock.chats_data[0]["lastMessage"]["dateCreated"] = 1797300700000
        rc, out3, _ = self.run_bridge("chats", "--limit", "10", "--notify")
        self.assertEqual(rc, 0)
        self.assertTrue(out3["muted"])
        self.assertEqual(out3["notifiedCount"], 0)
        self.assertEqual(len(log_file.read_text(encoding="utf-8").splitlines()), 1)

    def test_set_muted_reports_write_failure(self) -> None:
        blocked = Path(self.tmp.name) / "blocked"
        blocked.write_text("not a directory", encoding="utf-8")
        self.env["XDG_STATE_HOME"] = str(blocked / "state")
        rc, out, _ = self.run_bridge("set-muted", "true")
        self.assertNotEqual(rc, 0)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error"], "prefs")

    def test_new_chat_creates_new_and_reuses_existing_and_check_passes(self) -> None:
        # 1. Brand-new number creates via POST /api/v1/chat/new with service=SMS + attachment
        img = Path(self.tmp.name) / "hello.png"
        img.write_bytes(TINY_PNG)
        self.mock.requests.clear()
        rc, out, _ = self.run_bridge(
            "new-chat",
            "--to", "(312) 555-0199",
            "--text", "Hey there",
            "--file", str(img),
            "--service", "SMS",
        )
        self.assertEqual(rc, 0)
        self.assertTrue(out["ok"])
        self.assertEqual(out["chat"]["guid"], "SMS;-;+13125550199")
        self.assertEqual(out["chat"]["title"], "(312) 555-0199")
        new_reqs = [r for r in self.mock.requests if r["path"] == "/api/v1/chat/new"]
        self.assertEqual(len(new_reqs), 1)
        new_body = json.loads(new_reqs[0]["body"].decode("utf-8"))
        self.assertEqual(new_body["addresses"], ["+13125550199"])
        self.assertEqual(new_body["service"], "SMS")
        self.assertEqual(new_body["method"], "private-api")
        att_reqs = [r for r in self.mock.requests if r["path"] == "/api/v1/message/attachment"]
        self.assertEqual(len(att_reqs), 1)

        # 2. Existing 1:1 number reuses existing chat without calling /api/v1/chat/new
        self.mock.requests.clear()
        rc2, out2, _ = self.run_bridge("new-chat", "--to", "630-555-0142", "--text", "Ping again")
        self.assertEqual(rc2, 0)
        self.assertTrue(out2["ok"])
        self.assertEqual(out2["chat"]["guid"], "iMessage;-;+16305550142")
        self.assertEqual(len([r for r in self.mock.requests if r["path"] == "/api/v1/chat/new"]), 0)
        self.assertEqual(len([r for r in self.mock.requests if r["path"] == "/api/v1/message/text"]), 1)

        # 3. check --json reports healthy server and private API
        rc3, chk, _ = self.run_bridge("check", "--json")
        self.assertEqual(rc3, 0)
        self.assertTrue(chk["ok"])
        self.assertTrue(chk["checks"]["serverOk"])
        self.assertTrue(chk["checks"]["privateApi"])
        self.assertTrue(chk["checks"]["helperConnected"])

    def test_import_vcard_local_and_push_to_server_with_alias_precedence(self) -> None:
        vcf = Path(self.tmp.name) / "contacts.vcf"
        vcf.write_text(
            "BEGIN:VCARD\r\n"
            "VERSION:3.0\r\n"
            "N:Doe;Jane;;;\r\n"
            "FN:Jane Doe\r\n"
            "item1.TEL;type=CELL:(630) 555-0142\r\n"
            "TEL;TYPE=HOME:+1 630-555-0143\r\n"
            "EMAIL;TYPE=INTERNET:Jane@Example.com\r\n"
            "END:VCARD\r\n"
            "BEGIN:VCARD\r\n"
            "VERSION:4.0\r\n"
            "FN:Bob\r\n"
            "  Smith\r\n"
            "TEL:tel:+18475550101\r\n"
            "END:VCARD\r\n"
            "BEGIN:VCARD\r\n"
            "VERSION:3.0\r\n"
            "FN:No Address Person\r\n"
            "END:VCARD\r\n",
            encoding="utf-8",
        )

        self.mock.requests.clear()
        rc, out, _ = self.run_bridge("import-vcard", str(vcf), "--push-to-server")
        self.assertEqual(rc, 0)
        self.assertTrue(out["ok"])
        self.assertEqual(out["contactsParsed"], 2)
        self.assertEqual(out["handlesImported"], 4)
        self.assertTrue(out["pushedToServer"])
        self.assertEqual(out["serverCount"], 2)

        # Verify POST /api/v1/contact payload uses string[] for phoneNumbers & emails
        contact_posts = [r for r in self.mock.requests if r["method"] == "POST" and r["path"] == "/api/v1/contact"]
        self.assertEqual(len(contact_posts), 1)
        sent = json.loads(contact_posts[0]["body"].decode("utf-8"))
        self.assertEqual(sent[0]["firstName"], "Jane")
        self.assertEqual(sent[0]["lastName"], "Doe")
        self.assertEqual(sent[0]["phoneNumbers"], ["+16305550142", "+16305550143"])
        self.assertEqual(sent[0]["emails"], ["jane@example.com"])
        self.assertEqual(sent[1]["displayName"], "Bob Smith")  # folded line unfolded

        # Chats now resolve +16305550142 -> Jane Doe
        rc2, chats_out, _ = self.run_bridge("chats", "--limit", "10")
        self.assertEqual(rc2, 0)
        self.assertEqual(chats_out["chats"][0]["title"], "Jane Doe")

        # Manual alias still wins over imported vCard
        self.run_bridge("set-alias", "+16305550142", "Bestie")
        rc3, chats_out2, _ = self.run_bridge("chats", "--limit", "10")
        self.assertEqual(chats_out2["chats"][0]["title"], "Bestie")

    def test_send_video_and_markdown_files_and_picker_defaults(self) -> None:
        # 1. File picker defaults to All files so .mp4, .md, etc. are visible on open
        sys.path.insert(0, str(REPO_ROOT))
        try:
            import importlib.util
            spec = importlib.util.spec_from_file_location("imessage_bridge_mod", str(BRIDGE))
            assert spec and spec.loader
            bridge_mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(bridge_mod)
        finally:
            if str(REPO_ROOT) in sys.path:
                sys.path.remove(str(REPO_ROOT))

        self.assertEqual(bridge_mod.ATTACHMENT_PORTAL_FILTERS[0], ("All files", [(0, "*")]))
        self.assertTrue(bridge_mod.ATTACHMENT_ZENITY_FILTERS[0].startswith("--file-filter=All files | *"))
        self.assertGreaterEqual(bridge_mod.MAX_UPLOAD_BYTES, 100 * 1024 * 1024)
        self.assertEqual(bridge_mod.guess_mime_type("demo.mp4"), "video/mp4")
        self.assertEqual(bridge_mod.guess_mime_type("notes.md"), "text/markdown")
        self.assertEqual(bridge_mod.classify_attachment("demo.mp4", "video/mp4"), "video")
        self.assertEqual(bridge_mod.classify_attachment("notes.md", "text/markdown"), "document")

        # 2. Send an MP4 video attachment
        mp4 = Path(self.tmp.name) / "Factobot.mp4"
        mp4_bytes = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom"
        mp4.write_bytes(mp4_bytes)
        self.mock.requests.clear()

        rc, out, _ = self.run_bridge("send", "iMessage;-;+16305550142", "--file", str(mp4))
        self.assertEqual(rc, 0)
        self.assertTrue(out["ok"])
        att_reqs = [r for r in self.mock.requests if r["path"] == "/api/v1/message/attachment"]
        self.assertEqual(len(att_reqs), 1)
        self.assertIn(b'name="attachment"; filename="Factobot.mp4"', att_reqs[0]["body"])
        self.assertIn(b"Content-Type: video/mp4", att_reqs[0]["body"])
        self.assertIn(mp4_bytes, att_reqs[0]["body"])

        # 3. Send a Markdown file attachment
        md = Path(self.tmp.name) / "release notes.md"
        md_bytes = b"# Release\n\n- MP4 video support\n"
        md.write_bytes(md_bytes)
        self.mock.requests.clear()

        rc2, out2, _ = self.run_bridge("send", "iMessage;-;+16305550142", "--file", str(md))
        self.assertEqual(rc2, 0)
        self.assertTrue(out2["ok"])
        att_reqs2 = [r for r in self.mock.requests if r["path"] == "/api/v1/message/attachment"]
        self.assertEqual(len(att_reqs2), 1)
        self.assertIn(b'name="attachment"; filename="release notes.md"', att_reqs2[0]["body"])
        self.assertIn(b"Content-Type: text/markdown", att_reqs2[0]["body"])
        self.assertIn(md_bytes, att_reqs2[0]["body"])

        # 4. new-chat preview reflects video/doc instead of hardcoded [Image]
        self.mock.requests.clear()
        rc3, out3, _ = self.run_bridge("new-chat", "--to", "630-555-0142", "--file", str(mp4))
        self.assertEqual(rc3, 0)
        self.assertEqual(out3["chat"]["lastText"], "[Video]")

        rc4, out4, _ = self.run_bridge("new-chat", "--to", "630-555-0142", "--file", str(md))
        self.assertEqual(rc4, 0)
        self.assertEqual(out4["chat"]["lastText"], "[release notes.md]")

        # 5. Clipboard URI extraction handles both text/uri-list and gnome-copied-files
        uri = mp4.as_uri()
        self.assertEqual(bridge_mod._extract_file_uri(f"# comment\n{uri}\n"), str(mp4))
        self.assertEqual(bridge_mod._extract_file_uri(f"copy\n{uri}\n"), str(mp4))

    def test_tapback_reconciliation_and_react_endpoint(self) -> None:
        # Name the two group participants so sender names appear cleanly
        self.run_bridge("set-alias", "+18475550101", "Noah")
        self.run_bridge("set-alias", "+18475550102", "Sam")

        # Messages returned DESC (newest first):
        # - Sam liked m-base, then switched to love, then removed love (net: none)
        # - Noah liked m-base via integer code 2001 (net: like)
        # - Me laughed at m-base, then switched to like (net: like, fromMe=True)
        self.mock.messages_data = [
            {
                "guid": "r-5",
                "text": "Removed a heart",
                "isFromMe": False,
                "dateCreated": 1797300050000,
                "associatedMessageType": "-love",
                "associatedMessageGuid": "p:0/m-base",
                "handle": {"address": "+18475550102"},
                "attachments": [],
            },
            {
                "guid": "r-4",
                "text": "Liked",
                "isFromMe": True,
                "dateCreated": 1797300040000,
                "associatedMessageType": "like",
                "associatedMessageGuid": "p:0/m-base",
                "handle": {"address": "+18475550101"},
                "attachments": [],
            },
            {
                "guid": "r-3",
                "text": "Loved",
                "isFromMe": False,
                "dateCreated": 1797300030000,
                "associatedMessageType": "love",
                "associatedMessageGuid": "p:0/m-base",
                "handle": {"address": "+18475550102"},
                "attachments": [],
            },
            {
                "guid": "r-2",
                "text": "Liked",
                "isFromMe": False,
                "dateCreated": 1797300020000,
                "associatedMessageType": 2001,
                "associatedMessageGuid": "bp:m-base",
                "handle": {"address": "+18475550101"},
                "attachments": [],
            },
            {
                "guid": "r-1",
                "text": "Laughed",
                "isFromMe": True,
                "dateCreated": 1797300010000,
                "associatedMessageType": "laugh",
                "associatedMessageGuid": "p:0/m-base",
                "handle": {"address": "+18475550101"},
                "attachments": [],
            },
            {
                "guid": "r-0",
                "text": "Liked",
                "isFromMe": False,
                "dateCreated": 1797300005000,
                "associatedMessageType": "like",
                "associatedMessageGuid": "p:0/m-base",
                "handle": {"address": "+18475550102"},
                "attachments": [],
            },
            {
                "guid": "m-base",
                "text": "Dinner at 7?",
                "isFromMe": False,
                "dateCreated": 1797300000000,
                "associatedMessageType": None,
                "associatedMessageGuid": None,
                "handle": {"address": "+18475550101"},
                "attachments": [],
            },
        ]

        rc, out, _ = self.run_bridge("messages", "iMessage;+;chat999", "--limit", "20")
        self.assertEqual(rc, 0)
        self.assertEqual(len(out["messages"]), 1)
        self.assertEqual(
            out["messages"][0]["reactions"],
            [{"type": "like", "count": 2, "fromMe": True, "senders": ["You", "Noah"]}],
        )

        # Send a classic Tapback
        self.mock.requests.clear()
        rc2, out2, _ = self.run_bridge("react", "iMessage;+;chat999", "m-base", "love")
        self.assertEqual(rc2, 0)
        self.assertTrue(out2["ok"])
        self.assertEqual(out2["reaction"], "love")
        self.assertFalse(out2["removed"])
        react_reqs = [r for r in self.mock.requests if r["path"] == "/api/v1/message/react"]
        self.assertEqual(len(react_reqs), 1)
        body = json.loads(react_reqs[0]["body"].decode("utf-8"))
        self.assertEqual(
            body,
            {
                "chatGuid": "iMessage;+;chat999",
                "selectedMessageGuid": "m-base",
                "reaction": "love",
                "partIndex": 0,
            },
        )

        # Remove a Tapback via --remove
        self.mock.requests.clear()
        rc3, out3, _ = self.run_bridge("react", "iMessage;+;chat999", "m-base", "love", "--remove", "--part-index", "1")
        self.assertEqual(rc3, 0)
        self.assertTrue(out3["ok"])
        self.assertTrue(out3["removed"])
        body3 = json.loads([r for r in self.mock.requests if r["path"] == "/api/v1/message/react"][0]["body"].decode("utf-8"))
        self.assertEqual(body3["reaction"], "-love")
        self.assertEqual(body3["partIndex"], 1)

        # Unsupported reaction fails cleanly without calling server
        self.mock.requests.clear()
        rc4, out4, _ = self.run_bridge("react", "iMessage;+;chat999", "m-base", "bogus")
        self.assertNotEqual(rc4, 0)
        self.assertFalse(out4["ok"])
        self.assertEqual(out4["error"], "args")
        self.assertEqual(len(self.mock.requests), 0)

    def test_unread_marks_new_chats_after_baseline_and_ignores_removed_tapbacks(self) -> None:
        # 1. Initial poll seeds seen.json + _baselineMs -> unread=0
        rc0, out0, _ = self.run_bridge("chats", "--limit", "10")
        self.assertEqual(rc0, 0)
        self.assertEqual(out0["unreadCount"], 0)

        # 2. Brand-new incoming chat arriving AFTER baseline MUST show unread=True
        self.mock.chats_data.insert(
            0,
            {
                "guid": "iMessage;-;+13125550199",
                "displayName": "",
                "chatIdentifier": "+13125550199",
                "style": 45,
                "isArchived": False,
                "participants": [{"address": "+13125550199"}],
                "lastMessage": {
                    "guid": "m-brand-new",
                    "text": "Hey, new number!",
                    "isFromMe": False,
                    "dateCreated": 1797300500000,
                    "attachments": [],
                },
            },
        )
        # Older unseen chat sliding into view (before baseline) must NOT mark unread
        self.mock.chats_data.append(
            {
                "guid": "iMessage;-;+13125550111",
                "displayName": "",
                "chatIdentifier": "+13125550111",
                "style": 45,
                "isArchived": False,
                "participants": [{"address": "+13125550111"}],
                "lastMessage": {
                    "guid": "m-old-unseen",
                    "text": "Long ago",
                    "isFromMe": False,
                    "dateCreated": 1797200000000,
                    "attachments": [],
                },
            }
        )
        # Removed tapback as lastMessage must NOT flip an existing chat unread
        self.mock.chats_data[1]["lastMessage"] = {
            "guid": "m-rm-tap",
            "text": "Removed a like",
            "isFromMe": False,
            "dateCreated": 1797300600000,
            "associatedMessageType": "-like",
            "attachments": [],
        }

        rc1, out1, _ = self.run_bridge("chats", "--limit", "10")
        self.assertEqual(rc1, 0)
        self.assertEqual(out1["unreadCount"], 1)
        by_guid = {c["guid"]: c for c in out1["chats"]}
        self.assertTrue(by_guid["iMessage;-;+13125550199"]["unread"])
        self.assertFalse(by_guid["iMessage;-;+13125550111"]["unread"])
        self.assertFalse(by_guid["iMessage;-;+16305550142"]["unread"])

        # 3. Reading the brand-new chat clears its unread state on the next poll
        self.mock.messages_data = [
            {
                "guid": "m-brand-new",
                "text": "Hey, new number!",
                "isFromMe": False,
                "dateCreated": 1797300500000,
                "associatedMessageType": None,
                "associatedMessageGuid": None,
                "handle": {"address": "+13125550199"},
                "attachments": [],
            }
        ]
        rc_m, _, _ = self.run_bridge("messages", "iMessage;-;+13125550199", "--limit", "20")
        self.assertEqual(rc_m, 0)
        rc2, out2, _ = self.run_bridge("chats", "--limit", "10")
        self.assertEqual(rc2, 0)
        self.assertEqual(out2["unreadCount"], 0)

    def test_inline_replies_receipts_and_send_reply_to(self) -> None:
        self.run_bridge("set-alias", "+16305550142", "Alex")
        self.mock.messages_by_guid["m-older-outside"] = {
            "guid": "m-older-outside",
            "text": "Earlier photo",
            "isFromMe": False,
            "dateCreated": 1797290000000,
            "handle": {"address": "+16305550142"},
            "attachments": [],
        }
        self.mock.messages_data = [
            {
                "guid": "m-reply-outside",
                "text": "Still love this one",
                "isFromMe": True,
                "dateCreated": 1797300200000,
                "dateDelivered": 1797300201000,
                "dateRead": 1797300210000,
                "threadOriginatorGuid": "p:0/m-older-outside",
                "associatedMessageType": None,
                "handle": {"address": "+16305550142"},
                "attachments": [],
            },
            {
                "guid": "m-reply-in",
                "text": "Yes, 7 works!",
                "isFromMe": False,
                "dateCreated": 1797300100000,
                "dateDelivered": 0,
                "dateRead": 0,
                "threadOriginatorGuid": "m-base",
                "associatedMessageType": None,
                "handle": {"address": "+16305550142"},
                "attachments": [],
            },
            {
                "guid": "m-base",
                "text": "Dinner at 7?",
                "isFromMe": True,
                "dateCreated": 1797300000000,
                "dateDelivered": 1797300001000,
                "dateRead": 0,
                "associatedMessageType": None,
                "handle": {"address": "+16305550142"},
                "attachments": [],
            },
        ]

        self.mock.requests.clear()
        rc, out, _ = self.run_bridge("messages", "iMessage;-;+16305550142", "--limit", "20")
        self.assertEqual(rc, 0)
        msgs = out["messages"]
        self.assertEqual(len(msgs), 3)
        self.assertEqual(msgs[0]["dateDeliveredMs"], 1797300001000)
        self.assertEqual(msgs[0]["dateReadMs"], 0)
        self.assertNotIn("replyTo", msgs[0])
        self.assertEqual(
            msgs[1]["replyTo"],
            {"guid": "m-base", "senderName": "You", "text": "Dinner at 7?", "isFromMe": True},
        )
        self.assertEqual(
            msgs[2]["replyTo"],
            {"guid": "m-older-outside", "senderName": "Alex", "text": "Earlier photo", "isFromMe": False},
        )
        self.assertEqual(msgs[2]["dateReadMs"], 1797300210000)
        # Only 1 fallback GET was made (for the out-of-window parent, not the in-window one)
        parent_gets = [r for r in self.mock.requests if r["method"] == "GET" and r["path"].startswith("/api/v1/message/")]
        self.assertEqual(len(parent_gets), 1)

        # Send text inline reply passes selectedMessageGuid + partIndex
        self.mock.requests.clear()
        rc2, out2, _ = self.run_bridge(
            "send",
            "iMessage;-;+16305550142",
            "--text",
            "Count me in",
            "--reply-to",
            "m-reply-in",
        )
        self.assertEqual(rc2, 0)
        self.assertTrue(out2["ok"])
        txt_req = [r for r in self.mock.requests if r["path"] == "/api/v1/message/text"][0]
        payload = json.loads(txt_req["body"].decode("utf-8"))
        self.assertEqual(payload["selectedMessageGuid"], "m-reply-in")
        self.assertEqual(payload["partIndex"], 0)
        self.assertEqual(payload["method"], "private-api")

        # Attachment-only reply passes selectedMessageGuid in multipart form fields
        img = Path(self.tmp.name) / "reply.png"
        img.write_bytes(TINY_PNG)
        self.mock.requests.clear()
        rc3, out3, _ = self.run_bridge(
            "send",
            "iMessage;-;+16305550142",
            "--file",
            str(img),
            "--reply-to",
            "m-reply-in",
        )
        self.assertEqual(rc3, 0)
        self.assertTrue(out3["ok"])
        att_req = [r for r in self.mock.requests if r["path"] == "/api/v1/message/attachment"][0]
        self.assertIn(b'name="selectedMessageGuid"\r\n\r\nm-reply-in', att_req["body"])
        self.assertIn(b'name="partIndex"\r\n\r\n0', att_req["body"])

    def test_bridge_error_never_leaks_double_json_and_tapback_does_not_mask_notification(self) -> None:
        # 1. Internal best-effort failure (/api/v1/contact 500) must NOT leak error JSON before chats payload
        self.mock.fail_contacts = True
        rc, out, _ = self.run_bridge("chats", "--limit", "10")
        self.assertEqual(rc, 0)
        self.assertTrue(out["ok"])
        self.assertEqual(len(out["chats"]), 2)
        self.mock.fail_contacts = False

        # 2. check --json with missing config emits exactly one valid JSON object
        bad_env = dict(self.env)
        bad_env["XDG_CONFIG_HOME"] = str(Path(self.tmp.name) / "empty-cfg")
        proc = subprocess.run(
            [sys.executable, str(BRIDGE), "check", "--json"],
            env=bad_env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(proc.returncode, 0)
        parsed = json.loads(proc.stdout)
        self.assertFalse(parsed["ok"])
        self.assertFalse(parsed["checks"]["serverOk"])

        # 3. Incoming text immediately followed by a Tapback before poll still notifies the text
        log_file = Path(self.tmp.name) / "notif-tap.jsonl"
        fake_bin = Path(self.tmp.name) / "fake-notify-tap"
        fake_bin.write_text(
            f"#!/usr/bin/env python3\n"
            f"import json, sys\n"
            f"with open({str(log_file)!r}, 'a', encoding='utf-8') as f:\n"
            f"    f.write(json.dumps(sys.argv[1:]) + '\\n')\n",
            encoding="utf-8",
        )
        os.chmod(fake_bin, 0o755)
        self.env["OMARCHY_IMESSAGE_NOTIFY_BIN"] = str(fake_bin)

        # Seed notification baseline
        rc0, out0, _ = self.run_bridge("chats", "--limit", "10", "--notify")
        self.assertEqual(rc0, 0)
        self.assertEqual(out0["notifiedCount"], 0)

        # Chat's lastMessage is now a Tapback that arrived right after a new real incoming text
        self.mock.chats_data[0]["lastMessage"] = {
            "guid": "m-tap-after-txt",
            "text": 'Liked "Coffee in 10?"',
            "isFromMe": False,
            "dateCreated": 1797300910000,
            "associatedMessageType": "like",
            "attachments": [],
        }
        self.mock.messages_data = [
            {
                "guid": "m-tap-after-txt",
                "text": 'Liked "Coffee in 10?"',
                "isFromMe": False,
                "dateCreated": 1797300910000,
                "associatedMessageType": "like",
                "associatedMessageGuid": "p:0/m-real-txt",
                "handle": {"address": "+16305550142"},
                "attachments": [],
            },
            {
                "guid": "m-real-txt",
                "text": "Coffee in 10?",
                "isFromMe": False,
                "dateCreated": 1797300900000,
                "associatedMessageType": None,
                "associatedMessageGuid": None,
                "handle": {"address": "+16305550142"},
                "attachments": [],
            },
        ]
        rc1, out1, _ = self.run_bridge("chats", "--limit", "10", "--notify")
        self.assertEqual(rc1, 0)
        self.assertEqual(out1["notifiedCount"], 1)
        lines = [json.loads(l) for l in log_file.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(lines), 1)
        body_idx = lines[0].index("--body-text") + 1
        self.assertEqual(lines[0][body_idx], "Coffee in 10?")

        # Pure Tapback on an ALREADY-notified message must NOT trigger another notification
        self.mock.chats_data[0]["lastMessage"] = {
            "guid": "m-tap-only",
            "text": 'Loved "Coffee in 10?"',
            "isFromMe": False,
            "dateCreated": 1797300920000,
            "associatedMessageType": "love",
            "attachments": [],
        }
        self.mock.messages_data = [
            {
                "guid": "m-tap-only",
                "text": 'Loved "Coffee in 10?"',
                "isFromMe": False,
                "dateCreated": 1797300920000,
                "associatedMessageType": "love",
                "associatedMessageGuid": "p:0/m-real-txt",
                "handle": {"address": "+16305550142"},
                "attachments": [],
            },
            self.mock.messages_data[1],
        ]
        rc2, out2, _ = self.run_bridge("chats", "--limit", "10", "--notify")
        self.assertEqual(rc2, 0)
        self.assertEqual(out2["notifiedCount"], 0)
        self.assertEqual(len(log_file.read_text(encoding="utf-8").splitlines()), 1)

    def test_keepalive_contacts_etag_backoff_open_attachment_prune_and_slow_thumb_bound(self) -> None:
        import time

        # Dedicated HTTP/1.1 keep-alive server that counts accepted TCP connections
        class CountingServer(http.server.ThreadingHTTPServer):
            allow_reuse_address = True

            def __init__(self, addr, handler_cls):
                self.tcp_connections = 0
                self._lock = threading.Lock()
                super().__init__(addr, handler_cls)

            def get_request(self):
                sock, client = super().get_request()
                with self._lock:
                    self.tcp_connections += 1
                return sock, client

        state = {
            "contacts_gets": 0,
            "contacts_304": 0,
            "fail_contacts": False,
            "thumb_delay": 0.0,
            "etag": '"v1-contacts"',
        }
        req_lock = threading.Lock()
        parent_map = {
            f"m-p-{i}": {
                "guid": f"m-p-{i}",
                "text": f"Parent {i}",
                "isFromMe": False,
                "dateCreated": 1797200000000 + i,
                "handle": {"address": "+16305550142"},
                "attachments": [],
            }
            for i in range(4)
        }
        chats_rows = [
            {
                "guid": "iMessage;-;+16305550142",
                "displayName": "",
                "chatIdentifier": "+16305550142",
                "style": 45,
                "isArchived": False,
                "participants": [{"address": "+16305550142"}],
                "lastMessage": {
                    "guid": "m-1",
                    "text": "Photo incoming",
                    "isFromMe": False,
                    "dateCreated": 1797300000000,
                    "attachments": [{"guid": "att-slow-1", "mimeType": "image/png", "transferName": "slow.png"}],
                },
            }
        ]
        msg_rows = [
            {
                "guid": f"m-child-{i}",
                "text": f"Reply {i}",
                "isFromMe": False,
                "dateCreated": 1797300010000 + i,
                "threadOriginatorGuid": f"m-p-{i}",
                "associatedMessageType": None,
                "handle": {"address": "+16305550142"},
                "attachments": [{"guid": "att-slow-1", "mimeType": "image/png", "transferName": "slow.png"}] if i == 0 else [],
            }
            for i in range(4)
        ]

        class KeepAliveHandler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            disable_nagle_algorithm = True

            def log_message(self, _fmt, *_args):
                pass

            def _send(self, raw: bytes, ctype: str, status: int = 200, extra: dict[str, str] | None = None):
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(raw)))
                if extra:
                    for k, v in extra.items():
                        self.send_header(k, v)
                self.end_headers()
                if raw:
                    try:
                        self.wfile.write(raw)
                    except BrokenPipeError:
                        pass

            def do_GET(self):
                parsed = urllib.parse.urlparse(self.path)
                if parsed.path == "/api/v1/contact":
                    with req_lock:
                        state["contacts_gets"] += 1
                    if state["fail_contacts"]:
                        self._send(b'{"status":500}', "application/json", status=500)
                        return
                    if self.headers.get("If-None-Match") == state["etag"]:
                        with req_lock:
                            state["contacts_304"] += 1
                        self._send(b"", "application/json", status=304, extra={"ETag": state["etag"]})
                        return
                    body = json.dumps({
                        "status": 200,
                        "data": [{"displayName": "ETag Alice", "phoneNumbers": [{"address": "+16305550142"}]}],
                    }).encode("utf-8")
                    self._send(body, "application/json", extra={"ETag": state["etag"]})
                elif parsed.path.startswith("/api/v1/message/"):
                    mguid = urllib.parse.unquote(parsed.path.split("/api/v1/message/", 1)[1])
                    found = parent_map.get(mguid)
                    self._send(json.dumps({"status": 200, "data": found}).encode("utf-8"), "application/json")
                elif "/api/v1/attachment/" in parsed.path and parsed.path.endswith("/download"):
                    if state["thumb_delay"] > 0:
                        time.sleep(state["thumb_delay"])
                    self._send(TINY_PNG, "image/png")
                else:
                    self._send(b'{"status":404}', "application/json", status=404)

            def do_POST(self):
                parsed = urllib.parse.urlparse(self.path)
                length = int(self.headers.get("Content-Length") or 0)
                if length:
                    self.rfile.read(length)
                if parsed.path == "/api/v1/chat/query":
                    self._send(json.dumps({"status": 200, "data": chats_rows}).encode("utf-8"), "application/json")
                elif parsed.path == "/api/v1/message/query":
                    self._send(json.dumps({"status": 200, "data": msg_rows}).encode("utf-8"), "application/json")
                else:
                    self._send(b'{"status":404}', "application/json", status=404)

        srv = CountingServer(("127.0.0.1", 0), KeepAliveHandler)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            # Point config at the HTTP/1.1 server
            cfg_file = self.cfg_dir / "config.json"
            cfg_file.write_text(
                json.dumps({"url": f"http://127.0.0.1:{srv.server_address[1]}", "password": TEST_PASSWORD}),
                encoding="utf-8",
            )

            # 1. Cold chats call makes 2 HTTP requests (contacts + chat/query) over 1 TCP connection
            srv.tcp_connections = 0
            rc, out, _ = self.run_bridge("chats", "--limit", "10")
            self.assertEqual(rc, 0)
            self.assertEqual(out["chats"][0]["title"], "ETag Alice")
            self.assertEqual(srv.tcp_connections, 1)

            # 2. Expired contacts cache sends If-None-Match and handles 304 Not Modified over 1 TCP connection
            cache_file = Path(self.env["XDG_CACHE_HOME"]) / "omarchy-imessage" / "contacts.json"
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            cached["fetchedAt"] = 0
            cache_file.write_text(json.dumps(cached), encoding="utf-8")
            srv.tcp_connections = 0
            rc2, out2, _ = self.run_bridge("chats", "--limit", "10")
            self.assertEqual(rc2, 0)
            self.assertEqual(out2["chats"][0]["title"], "ETag Alice")
            self.assertEqual(state["contacts_304"], 1)
            self.assertEqual(srv.tcp_connections, 1)

            # 3. Failing /api/v1/contact backs off so consecutive polls do not re-fetch contacts
            cache_file.unlink()
            state["contacts_gets"] = 0
            state["fail_contacts"] = True
            for _ in range(3):
                rc_f, out_f, _ = self.run_bridge("chats", "--limit", "10")
                self.assertEqual(rc_f, 0)
                self.assertTrue(out_f["ok"])
            self.assertEqual(state["contacts_gets"], 1)
            state["fail_contacts"] = False

            # 4. messages with 4 out-of-window reply parents makes 5 HTTP calls over 1 TCP connection
            srv.tcp_connections = 0
            rc_m, out_m, _ = self.run_bridge("messages", "iMessage;-;+16305550142", "--limit", "20")
            self.assertEqual(rc_m, 0)
            self.assertEqual(len(out_m["messages"]), 4)
            self.assertEqual(srv.tcp_connections, 1)

            # 5. fetch-thumbs with 12 uncached images reuses <= 4 TCP connections (max_workers=4)
            srv.tcp_connections = 0
            proc = subprocess.run(
                [sys.executable, str(BRIDGE), "fetch-thumbs", *[f"ka-thumb-{i}" for i in range(12)]],
                env=self.env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0)
            self.assertEqual(len([l for l in proc.stdout.splitlines() if l.strip()]), 12)
            self.assertLessEqual(srv.tcp_connections, 4)

            # 6. open-attachment prunes ATTACHMENTS_DIR so disk cache stays bounded
            att_dir = Path(self.env["XDG_CACHE_HOME"]) / "omarchy-imessage" / "attachments"
            att_dir.mkdir(parents=True, exist_ok=True)
            for i in range(255):
                (att_dir / f"full_old_{i:04d}_f.bin").write_bytes(b"abc")
            rc_open, out_open, _ = self.run_bridge("open-attachment", "att-prune-check", "--name", "doc.pdf")
            self.assertEqual(rc_open, 0)
            self.assertTrue(Path(out_open["path"]).is_file())
            self.assertLessEqual(sum(1 for p in att_dir.iterdir() if p.is_file()), 240)

            # 7. Slow thumb download during chats --notify times out quickly and still sends notification
            log_file = Path(self.tmp.name) / "notif-slow.jsonl"
            fake_bin = Path(self.tmp.name) / "fake-notify-slow"
            fake_bin.write_text(
                f"#!/usr/bin/env python3\nimport json, sys\n"
                f"with open({str(log_file)!r}, 'a', encoding='utf-8') as f:\n"
                f"    f.write(json.dumps(sys.argv[1:]) + '\\n')\n",
                encoding="utf-8",
            )
            os.chmod(fake_bin, 0o755)
            self.env["OMARCHY_IMESSAGE_NOTIFY_BIN"] = str(fake_bin)
            # Seed notify baseline
            self.run_bridge("chats", "--limit", "10", "--notify")
            # Bump message timestamp with slow uncached thumb
            chats_rows[0]["lastMessage"]["dateCreated"] = 1797300999000
            msg_rows[0]["dateCreated"] = 1797300999000
            state["thumb_delay"] = 3.0
            t0 = time.monotonic()
            rc_s, out_s, _ = self.run_bridge("chats", "--limit", "10", "--notify")
            elapsed = time.monotonic() - t0
            state["thumb_delay"] = 0.0
            self.assertEqual(rc_s, 0)
            self.assertEqual(out_s["notifiedCount"], 1)
            self.assertLess(elapsed, 2.5)
            lines = [json.loads(l) for l in log_file.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(lines), 1)
            self.assertNotIn("--image", lines[0])
        finally:
            srv.shutdown()
            srv.server_close()


    def test_notification_watermark_advances_only_after_delivery(self) -> None:
        failing = Path(self.tmp.name) / "fake-notify-fail"
        failing.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        os.chmod(failing, 0o755)
        self.env["OMARCHY_IMESSAGE_NOTIFY_BIN"] = str(failing)

        # First run seeds baseline watermarks.
        rc, out0, _ = self.run_bridge("chats", "--limit", "10", "--notify")
        self.assertEqual(rc, 0)
        self.assertEqual(out0["notifiedCount"], 0)
        notified_path = Path(self.env["XDG_STATE_HOME"]) / "omarchy-imessage" / "notified.json"
        before = json.loads(notified_path.read_text(encoding="utf-8"))
        self.assertEqual(before["iMessage;-;+16305550142"], 1797300000000)

        # New incoming message; failed notification must leave the watermark alone.
        self.mock.chats_data[0]["lastMessage"]["dateCreated"] = 1797300500000
        self.mock.chats_data[0]["lastMessage"]["text"] = "Ping"
        self.mock.messages_data = [{
            "guid": "m-ping",
            "text": "Ping",
            "isFromMe": False,
            "dateCreated": 1797300500000,
            "associatedMessageType": None,
            "associatedMessageGuid": None,
            "handle": {"address": "+16305550142"},
            "attachments": [],
        }]
        rc, out1, _ = self.run_bridge("chats", "--limit", "10", "--notify")
        self.assertEqual(rc, 0)
        self.assertEqual(out1["notifiedCount"], 0)
        after_fail = json.loads(notified_path.read_text(encoding="utf-8"))
        self.assertEqual(after_fail["iMessage;-;+16305550142"], 1797300000000)

        # Notification now succeeds: the same alert is retried, then watermark advances.
        log_file = Path(self.tmp.name) / "notif-ok.jsonl"
        ok_bin = Path(self.tmp.name) / "fake-notify-ok"
        ok_bin.write_text(
            f"#!/usr/bin/env python3\n"
            f"import json, sys\n"
            f"with open({str(log_file)!r}, 'a', encoding='utf-8') as f:\n"
            f"    f.write(json.dumps(sys.argv[1:]) + '\\n')\n",
            encoding="utf-8",
        )
        os.chmod(ok_bin, 0o755)
        self.env["OMARCHY_IMESSAGE_NOTIFY_BIN"] = str(ok_bin)
        rc, out2, _ = self.run_bridge("chats", "--limit", "10", "--notify")
        self.assertEqual(rc, 0)
        self.assertEqual(out2["notifiedCount"], 1)
        lines = [json.loads(l) for l in log_file.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(lines), 1)
        after_ok = json.loads(notified_path.read_text(encoding="utf-8"))
        self.assertEqual(after_ok["iMessage;-;+16305550142"], 1797300500000)

    def test_capped_notifications_are_retried_not_dropped(self) -> None:
        log_file = Path(self.tmp.name) / "notif-cap.jsonl"
        fake_bin = Path(self.tmp.name) / "fake-notify-cap"
        fake_bin.write_text(
            f"#!/usr/bin/env python3\n"
            f"import json, sys\n"
            f"with open({str(log_file)!r}, 'a', encoding='utf-8') as f:\n"
            f"    f.write(json.dumps(sys.argv[1:]) + '\\n')\n",
            encoding="utf-8",
        )
        os.chmod(fake_bin, 0o755)
        self.env["OMARCHY_IMESSAGE_NOTIFY_BIN"] = str(fake_bin)

        for i, addr in enumerate(["+15550000003", "+15550000004"]):
            self.mock.chats_data.append({
                "guid": f"iMessage;-;{addr}",
                "displayName": "",
                "chatIdentifier": addr,
                "style": 45,
                "isArchived": False,
                "participants": [{"address": addr}],
                "lastMessage": {
                    "guid": f"m-extra-{i}",
                    "text": "Old",
                    "isFromMe": False,
                    "dateCreated": 1797295000000 + i,
                    "attachments": [],
                },
            })
        rc, out0, _ = self.run_bridge("chats", "--limit", "10", "--notify")
        self.assertEqual(rc, 0)
        self.assertEqual(out0["notifiedCount"], 0)

        new_ms = 1797302000000
        idx = 0
        for row in self.mock.chats_data:
            if row.get("isArchived"):
                continue
            row["lastMessage"]["dateCreated"] = new_ms + idx
            row["lastMessage"]["text"] = f"Ping {idx}"
            idx += 1
        self.mock.messages_data = [{
            "guid": "m-ping-all",
            "text": "Ping",
            "isFromMe": False,
            "dateCreated": new_ms + 10,
            "associatedMessageType": None,
            "associatedMessageGuid": None,
            "handle": {"address": "+16305550142"},
            "attachments": [],
        }]

        # Four candidates, cap is three: the fourth must stay pending.
        rc, out1, _ = self.run_bridge("chats", "--limit", "10", "--notify")
        self.assertEqual(rc, 0)
        self.assertEqual(out1["notifiedCount"], 3)
        rc, out2, _ = self.run_bridge("chats", "--limit", "10", "--notify")
        self.assertEqual(rc, 0)
        self.assertEqual(out2["notifiedCount"], 1)
        lines = [json.loads(l) for l in log_file.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(lines), 4)

    def test_import_vcard_merges_prior_imports(self) -> None:
        first = Path(self.tmp.name) / "first.vcf"
        first.write_text(
            "BEGIN:VCARD\r\nVERSION:3.0\r\nFN:First Person\r\nTEL:+16305550142\r\nEND:VCARD\r\n",
            encoding="utf-8",
        )
        second = Path(self.tmp.name) / "second.vcf"
        second.write_text(
            "BEGIN:VCARD\r\nVERSION:3.0\r\nFN:Second Person\r\nTEL:+18475550199\r\nEND:VCARD\r\n",
            encoding="utf-8",
        )
        updated = Path(self.tmp.name) / "updated.vcf"
        updated.write_text(
            "BEGIN:VCARD\r\nVERSION:3.0\r\nFN:First Updated\r\nTEL:+16305550142\r\nEND:VCARD\r\n",
            encoding="utf-8",
        )
        rc1, out1, _ = self.run_bridge("import-vcard", str(first))
        self.assertEqual(rc1, 0)
        self.assertEqual(out1["handlesImported"], 1)
        rc2, out2, _ = self.run_bridge("import-vcard", str(second))
        self.assertEqual(rc2, 0)
        self.assertEqual(out2["handlesImported"], 1)
        imported_path = self.cfg_dir / "imported-contacts.json"
        imported = json.loads(imported_path.read_text(encoding="utf-8"))
        self.assertEqual(imported["+16305550142"], "First Person")
        self.assertEqual(imported["+18475550199"], "Second Person")

        rc3, out3, _ = self.run_bridge("import-vcard", str(updated))
        self.assertEqual(rc3, 0)
        self.assertEqual(out3["handlesImported"], 1)
        rc4, contacts_out, _ = self.run_bridge("contacts")
        self.assertEqual(rc4, 0)
        by_handle = {c["handle"]: c["name"] for c in contacts_out["contacts"]}
        self.assertEqual(by_handle["+16305550142"], "First Updated")
        self.assertEqual(by_handle["+18475550199"], "Second Person")

    def test_extract_auth_code_and_copy_code_and_notification_actions(self) -> None:
        import importlib.util
        import time
        spec = importlib.util.spec_from_file_location("imessage_bridge_mod", str(BRIDGE))
        assert spec and spec.loader
        bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bridge)

        # 1. Extraction unit checks (positive + negative)
        positives = [
            ("Your Apple Account code is: 482910. Do not share it.", "482910"),
            ("G-123456 is your Google verification code.", "123456"),
            ("Your verification code is 849-201", "849201"),
            ("Your security code is 849 201. Expires in 10 minutes.", "849201"),
            ("482910 is your Instagram code.", "482910"),
            ("Use 839201 to verify your GitHub account.", "839201"),
            ("Your code is 839201\n\n@github.com #839201", "839201"),
            ("Your verification code is A7B9K2.", "A7B9K2"),
            ("482910", "482910"),
        ]
        for msg, expected in positives:
            self.assertEqual(bridge.extract_auth_code(msg), expected, msg)

        negatives = [
            "Call me at (630) 555-0142",
            "Meeting in 2026 at 14:30",
            "Total is $1234.56 for order #1234567890",
            "Check https://example.com/verify/482910",
            "Use promo code 554433 for 20% off",
            "My zip code is 60601",
            "2026",
            "Code: PLEASE",
        ]
        for msg in negatives:
            self.assertEqual(bridge.extract_auth_code(msg), "", msg)

        # Fake wl-copy & fake notification helper
        clip_file = Path(self.tmp.name) / "clipboard.txt"
        fake_wl_copy = Path(self.tmp.name) / "fake-wl-copy"
        fake_wl_copy.write_text(
            f"#!/usr/bin/env python3\n"
            f"import sys\n"
            f"with open({str(clip_file)!r}, 'wb') as f:\n"
            f"    f.write(sys.stdin.buffer.read())\n",
            encoding="utf-8",
        )
        os.chmod(fake_wl_copy, 0o755)
        self.env["OMARCHY_IMESSAGE_WL_COPY_BIN"] = str(fake_wl_copy)

        notif_log = Path(self.tmp.name) / "notif-2fa.jsonl"
        fake_notify = Path(self.tmp.name) / "fake-notify-2fa"
        fake_notify.write_text(
            f"#!/usr/bin/env python3\n"
            f"import json, sys\n"
            f"with open({str(notif_log)!r}, 'a', encoding='utf-8') as f:\n"
            f"    f.write(json.dumps(sys.argv[1:]) + '\\n')\n",
            encoding="utf-8",
        )
        os.chmod(fake_notify, 0o755)
        self.env["OMARCHY_IMESSAGE_NOTIFY_BIN"] = str(fake_notify)

        # 2. Explicit copy-code + --notify
        rc, out, _ = self.run_bridge("copy-code", "--code", "482910", "--notify")
        self.assertEqual(rc, 0)
        self.assertEqual(out, {"ok": True, "code": "482910", "copied": True})
        self.assertEqual(clip_file.read_text(encoding="utf-8"), "482910")
        notifs = [json.loads(l) for l in notif_log.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(notifs), 1)
        self.assertIn("--transient", notifs[0])
        self.assertIn("Copied 2FA code", notifs[0])

        # Reject invalid explicit code
        rc_bad, out_bad, _ = self.run_bridge("copy-code", "--code", "bad!code")
        self.assertNotEqual(rc_bad, 0)
        self.assertEqual(out_bad["error"], "args")

        # 3. copy-text
        rc_txt, out_txt, _ = self.run_bridge("copy-text", "hello-clip")
        self.assertEqual(rc_txt, 0)
        self.assertTrue(out_txt["copied"])
        self.assertEqual(clip_file.read_text(encoding="utf-8"), "hello-clip")

        # 4. Auto-lookup copy-code from server (fresh incoming vs stale/outgoing)
        now_ms = int(time.time() * 1000)
        self.mock.chats_data[0]["lastMessage"] = {
            "guid": "m-otp-1",
            "text": "Your Apple Account code is: 739104. Do not share it.",
            "isFromMe": False,
            "dateCreated": now_ms - 5000,
        }
        rc_auto, out_auto, _ = self.run_bridge("copy-code", "--max-age-min", "15")
        self.assertEqual(rc_auto, 0)
        self.assertTrue(out_auto["ok"])
        self.assertEqual(out_auto["code"], "739104")
        self.assertEqual(clip_file.read_text(encoding="utf-8"), "739104")

        # 5. Notification for incoming 2FA message uses --action Copy + Open, and --auto-copy-2fa copies automatically
        notif_log.unlink()
        clip_file.unlink()
        # Seed baseline first
        rc_seed, _, _ = self.run_bridge("chats", "--limit", "10", "--notify")
        self.assertEqual(rc_seed, 0)
        self.assertFalse(notif_log.exists())

        self.mock.chats_data[0]["lastMessage"] = {
            "guid": "m-otp-2",
            "text": "G-905122 is your Google verification code.",
            "isFromMe": False,
            "dateCreated": now_ms + 5000,
        }
        self.mock.messages_data = [
            {
                "guid": "m-otp-2",
                "text": "G-905122 is your Google verification code.",
                "isFromMe": False,
                "dateCreated": now_ms + 5000,
                "associatedMessageType": None,
                "associatedMessageGuid": None,
                "handle": {"address": "+16305550142"},
                "attachments": [],
            }
        ]
        rc_n, out_n, _ = self.run_bridge("chats", "--limit", "10", "--notify", "--auto-copy-2fa")
        self.assertEqual(rc_n, 0)
        self.assertEqual(out_n["notifiedCount"], 1)
        self.assertEqual(clip_file.read_text(encoding="utf-8"), "905122")
        notifs2 = [json.loads(l) for l in notif_log.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(notifs2), 1)
        argv = notifs2[0]
        self.assertNotIn("--exec", argv)
        self.assertIn("--action", argv)
        self.assertIn("Copy 905122", argv)
        self.assertIn("Open", argv)
        self.assertIn("copy-code", argv)
        self.assertIn("905122", argv)

        # 6. check --json reports wlCopy
        rc_chk, out_chk, _ = self.run_bridge("check", "--json")
        self.assertEqual(rc_chk, 0)
        self.assertIn("wlCopy", out_chk["checks"])


if __name__ == "__main__":
    unittest.main()
