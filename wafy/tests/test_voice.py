"""voice.py without the network: urlopen is replaced, so a request that should not happen fails the test."""
import email
import email.policy
import io
import json
import os
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

from wafy import voice

KEYS = ("ELEVENLABS_API_KEY", "ELEVENLABS_VOICE_ID", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID")


class Reply(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class VoiceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.audio = root / "note.opus"
        self.audio.write_bytes(b"OggS\x00fake \r\n--audio\xff\x00bytes")
        for p in (mock.patch.object(voice, "CACHE", root / "cache"),
                  mock.patch.dict(os.environ, {k: "" for k in KEYS})):
            p.start()
            self.addCleanup(p.stop)
        self.calls = []

    def net(self, reply: bytes = b"", fail: Exception | None = None):
        def urlopen(req, timeout=None):
            self.calls.append(req)
            if fail:
                raise fail
            return Reply(reply)
        p = mock.patch.object(urllib.request, "urlopen", urlopen)
        p.start()
        self.addCleanup(p.stop)

    def test_no_key_no_request(self):
        self.net(json.dumps({"text": "should not be asked"}).encode())
        self.assertIsNone(voice.transcript_for(self.audio))
        self.assertIsNone(voice.speak("Hello Jordan"))
        self.assertEqual(self.calls, [])

    def test_missing_file_is_none(self):
        self.net()
        os.environ["ELEVENLABS_API_KEY"] = "k"
        self.assertIsNone(voice.transcript_for(Path(self.tmp.name) / "nope.opus"))
        self.assertEqual(self.calls, [])

    def test_transcribes_once_then_cache(self):
        self.net(json.dumps({"text": " The three thousand is my own savings. "}).encode())
        os.environ["ELEVENLABS_API_KEY"] = "k"
        self.assertEqual(voice.transcript_for(self.audio), "The three thousand is my own savings.")
        self.assertEqual(len(self.calls), 1)
        req = self.calls[0]
        self.assertEqual(req.full_url, "https://api.elevenlabs.io/v1/speech-to-text")
        self.assertEqual(req.get_header("Xi-api-key"), "k")
        os.environ["ELEVENLABS_API_KEY"] = ""  # offline, no key: the cache still answers
        self.assertEqual(voice.transcript_for(self.audio), "The three thousand is my own savings.")
        self.assertEqual(len(self.calls), 1)
        self.assertEqual([p.suffix for p in voice.CACHE.iterdir()], [".json"])  # no temp file left

    def test_http_error_and_timeout_are_none(self):
        os.environ["ELEVENLABS_API_KEY"] = "k"
        for err in (urllib.error.HTTPError("u", 401, "Unauthorized", {}, io.BytesIO(b"")), TimeoutError("timed out")):
            self.net(fail=err)
            self.assertIsNone(voice.transcript_for(self.audio))
            self.assertIsNone(voice.speak("Hello"))
        self.assertFalse(voice.CACHE.exists())  # a failure is never cached

    def test_bad_json_is_none(self):
        os.environ["ELEVENLABS_API_KEY"] = "k"
        self.net(b"<html>502</html>")
        self.assertIsNone(voice.transcript_for(self.audio))

    def test_multipart_is_well_formed(self):
        data = self.audio.read_bytes()
        body, ctype = voice.multipart({"model_id": "scribe_v1"}, {"file": ('a "b".opus', data, "audio/ogg")})
        msg = email.message_from_bytes(b"Content-Type: " + ctype.encode() + b"\r\n\r\n" + body, policy=email.policy.HTTP)
        parts = {p.get_param("name", header="content-disposition"): p for p in msg.iter_parts()}
        self.assertEqual(set(parts), {"model_id", "file"})
        self.assertEqual(parts["model_id"].get_payload(decode=True), b"scribe_v1")
        self.assertEqual(parts["file"].get_payload(decode=True), data)  # binary survives, CRLF and all
        self.assertEqual(parts["file"].get_filename(), "a b.opus")
        self.assertEqual(parts["file"].get_content_type(), "audio/ogg")
        self.assertTrue(body.endswith(b"--" + ctype.split("boundary=")[1].encode() + b"--\r\n"))

    def test_speak_caches_by_text_and_voice(self):
        self.net(b"ID3mp3bytes")
        os.environ["ELEVENLABS_API_KEY"] = "k"
        self.assertEqual(voice.speak("Hello Jordan"), b"ID3mp3bytes")
        req = self.calls[0]
        self.assertEqual(req.full_url, f"https://api.elevenlabs.io/v1/text-to-speech/{voice.DEFAULT_VOICE}")
        self.assertEqual(json.loads(req.data), {"text": "Hello Jordan", "model_id": "eleven_multilingual_v2"})
        self.assertEqual(voice.speak("Hello Jordan"), b"ID3mp3bytes")
        self.assertEqual(len(self.calls), 1)
        os.environ["ELEVENLABS_VOICE_ID"] = "other"
        voice.speak("Hello Jordan")
        self.assertEqual(len(self.calls), 2)
        self.assertTrue(self.calls[1].full_url.endswith("/other"))

    def test_telegram_goes_only_to_our_chat(self):
        self.net(json.dumps({"ok": True}).encode())
        self.assertFalse(voice.send_audio_to_telegram(b"mp3", "hi"))  # no token, no chat: nothing sent
        self.assertEqual(self.calls, [])
        os.environ.update(TELEGRAM_BOT_TOKEN="T", TELEGRAM_CHAT_ID="42")
        self.assertTrue(voice.send_audio_to_telegram(b"mp3", "hi"))
        req = self.calls[0]
        self.assertEqual(req.full_url, "https://api.telegram.org/botT/sendAudio")
        msg = email.message_from_bytes(b"Content-Type: " + req.get_header("Content-type").encode() + b"\r\n\r\n" + req.data,
                                       policy=email.policy.HTTP)
        parts = {p.get_param("name", header="content-disposition"): p.get_payload(decode=True) for p in msg.iter_parts()}
        self.assertEqual(parts["chat_id"], b"42")
        self.assertEqual(parts["audio"], b"mp3")

    def test_voice_version_never_raises(self):
        self.net(fail=OSError("down"))
        os.environ.update(ELEVENLABS_API_KEY="k", TELEGRAM_BOT_TOKEN="T", TELEGRAM_CHAT_ID="42")
        self.assertFalse(voice.send_voice_version("Jordan Lee", "Hello"))
        with mock.patch.object(voice, "speak", side_effect=RuntimeError("boom")):
            self.assertFalse(voice.send_voice_version("Jordan Lee", "Hello"))


if __name__ == "__main__":
    unittest.main()
