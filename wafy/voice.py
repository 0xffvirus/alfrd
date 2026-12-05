"""Voice in and out, through ElevenLabs. Standard library only.

    transcript_for(path)            speech-to-text on a voice note (the .opus file itself)
    speak(text)                     text-to-speech, the approved message as an mp3
    send_audio_to_telegram(a, c)    the mp3 to the team's own Telegram chat, nowhere else

Every call is cached in out/.cache by content hash, so a rerun makes no request and
the demo works offline once cached. Every function returns None/False on any failure
and never raises: the caller falls back to text.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import urllib.request
import uuid
from pathlib import Path

CACHE = Path("out/.cache")
API = "https://api.elevenlabs.io/v1"
STT_MODEL = "scribe_v1"
TTS_MODEL = "eleven_multilingual_v2"
DEFAULT_VOICE = "21m00Tcm4TlvDq8ikWAM"  # "Rachel", an ElevenLabs premade voice; override with ELEVENLABS_VOICE_ID
MIME = {".opus": "audio/ogg", ".ogg": "audio/ogg", ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".wav": "audio/wav"}


def multipart(fields: dict[str, str], files: dict[str, tuple[str, bytes, str]]) -> tuple[bytes, str]:
    """A multipart/form-data body. files maps field name to (filename, bytes, content type). Returns (body, content-type)."""
    boundary = "wafy" + uuid.uuid4().hex
    out = []
    for name, value in fields.items():
        out.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    for name, (filename, data, ctype) in files.items():
        safe = filename.replace('"', "").replace("\r", "").replace("\n", "")
        out.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{safe}"\r\n'
                   f"Content-Type: {ctype}\r\n\r\n".encode() + data + b"\r\n")
    out.append(f"--{boundary}--\r\n".encode())
    return b"".join(out), f"multipart/form-data; boundary={boundary}"


def _write(hit: Path, data: bytes) -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    tmp = hit.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, hit)  # atomic: two runs at once cannot interleave


def spoken(text: str) -> str:
    """The transcript without sound tags such as [chuckles]: they are not the speaker's words."""
    return re.sub(r"\s*\[[^\]\n]{1,30}\]", "", text).strip()


def transcript_for(path: Path) -> str | None:
    """The words in an audio file, by ElevenLabs speech-to-text. Cached by the file's sha256. None on any failure."""
    try:
        audio = Path(path).read_bytes()
    except OSError:
        return None
    hit = CACHE / f"stt-{hashlib.sha256(audio).hexdigest()}.json"
    if hit.exists():
        try:
            return spoken(json.loads(hit.read_text())["text"])
        except (ValueError, KeyError):
            pass  # a half-written cache file: ask again and overwrite it
    api_key = os.environ.get("ELEVENLABS_API_KEY")
    if not api_key:
        return None
    name = Path(path).name
    body, ctype = multipart({"model_id": STT_MODEL},
                            {"file": (name, audio, MIME.get(Path(path).suffix.lower(), "application/octet-stream"))})
    req = urllib.request.Request(f"{API}/speech-to-text", body, {"xi-api-key": api_key, "Content-Type": ctype})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            text = json.load(r)["text"].strip()
    except Exception as err:
        print(f"voice: speech-to-text failed for {name}: {err}", file=sys.stderr)
        return None
    if not text:
        return None
    _write(hit, json.dumps({"model": STT_MODEL, "file": name, "text": text}).encode())
    return spoken(text)


def speak(text: str) -> bytes | None:
    """The text read aloud as mp3 bytes, by ElevenLabs text-to-speech. Cached by text and voice. None on any failure."""
    text = (text or "").strip()
    if not text:
        return None
    voice = os.environ.get("ELEVENLABS_VOICE_ID") or DEFAULT_VOICE
    hit = CACHE / f"tts-{hashlib.sha256(f'{TTS_MODEL}\n{voice}\n{text}'.encode()).hexdigest()}.mp3"
    if hit.exists() and hit.stat().st_size:
        return hit.read_bytes()
    api_key = os.environ.get("ELEVENLABS_API_KEY")
    if not api_key:
        return None
    req = urllib.request.Request(f"{API}/text-to-speech/{voice}", json.dumps({"text": text, "model_id": TTS_MODEL}).encode(),
                                 {"xi-api-key": api_key, "Content-Type": "application/json", "Accept": "audio/mpeg"})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            audio = r.read()
    except Exception as err:
        print(f"voice: text-to-speech failed: {err}", file=sys.stderr)
        return None
    if not audio:
        return None
    _write(hit, audio)
    return audio


def send_audio_to_telegram(audio: bytes, caption: str) -> bool:
    """Send the mp3 to the team's own chat. The recipient is TELEGRAM_CHAT_ID from the environment and nothing else:
    no caller can choose one. False on any failure."""
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not (audio and token and chat):
        return False
    body, ctype = multipart({"chat_id": chat, "caption": caption[:1000], "title": "Wafy test message"},
                            {"audio": ("wafy-message.mp3", audio, "audio/mpeg")})
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendAudio", body, {"Content-Type": ctype})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return bool(json.load(r).get("ok"))
    except Exception as err:
        print(f"voice: Telegram audio failed: {type(err).__name__}", file=sys.stderr)  # never the URL: it holds the token
        return False


def send_voice_version(client: str, message: str) -> bool:
    """The approved message as a voice message to our own Telegram. Call after the text send; never raises."""
    try:
        audio = speak(message)
        if not audio:
            print("voice: no voice version (no ELEVENLABS_API_KEY, or the call failed); text was sent", file=sys.stderr)
            return False
        return send_audio_to_telegram(audio, f"TEST · voice version · would go to {client}")
    except Exception as err:
        print(f"voice: voice version failed: {type(err).__name__}", file=sys.stderr)
        return False
