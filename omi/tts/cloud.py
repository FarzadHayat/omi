"""Cloud text-to-speech providers streaming raw 24 kHz PCM.

Supported providers:
  - openai:     OpenAI gpt-4o-mini-tts / tts-1 (OPENAI_API_KEY)
  - elevenlabs: ElevenLabs eleven_flash_v2_5 (ELEVENLABS_API_KEY or ElevenLabs CLI)

Both yield 16-bit signed little-endian mono PCM converted to float32 as audio arrives.
"""

from __future__ import annotations

import io
import json
import os
import selectors
import subprocess
from collections.abc import Iterator
from contextlib import closing
from http.client import parse_headers
from time import monotonic

import httpx
import numpy as np

from omi.config import TtsConfig
from omi.elevenlabs import cli_path

PCM_RATE = 24000
CHUNK_BYTES = 4800  # 100 ms of 24 kHz 16-bit mono PCM
TIMEOUT_S = 30.0
MAX_CLI_HEADER_BYTES = 64 * 1024
OPENAI_VOICES = ("coral", "alloy", "ash", "ballad", "echo", "fable", "nova", "onyx", "sage", "shimmer", "verse")


def _require_key(env_name: str, provider: str) -> str:
    key = os.environ.get(env_name, "").strip()
    if not key:
        raise RuntimeError(f"{provider} TTS requires the {env_name} environment variable")
    return key


def _pcm16_chunks(byte_stream: Iterator[bytes]) -> Iterator[np.ndarray]:
    """Convert arbitrary HTTP byte chunks into aligned float32 mono numpy chunks."""
    carry = b""
    for raw in byte_stream:
        if not raw:
            continue
        data = carry + raw
        even = len(data) - (len(data) % 2)
        if even:
            samples = np.frombuffer(data[:even], dtype="<i2").astype(np.float32) / 32768.0
            yield samples
        carry = data[even:]


def _elevenlabs_cli_pcm(response: Iterator[bytes]) -> Iterator[bytes]:
    """Check the CLI's HTTP response before sending any of its body to playback."""
    header = bytearray()
    for chunk in response:
        header.extend(chunk)
        end = header.find(b"\r\n\r\n")
        if len(header) > MAX_CLI_HEADER_BYTES and (end < 0 or end > MAX_CLI_HEADER_BYTES):
            break
        if end < 0:
            continue
        status_line, _, fields = header[:end].partition(b"\r\n")
        status = status_line.split()
        if len(status) < 2 or not status[0].startswith(b"HTTP/") or status[1] != b"200":
            break
        if parse_headers(io.BytesIO(fields)).get_content_type() != "audio/pcm":
            break
        yield bytes(header[end + 4:])
        yield from response
        return
    raise RuntimeError("ElevenLabs CLI did not return PCM audio. Check the voice and CLI sign-in.")


class OpenAITTS:
    sample_rate = PCM_RATE

    def __init__(self, cfg: TtsConfig, client: httpx.Client | None = None) -> None:
        self._api_key = _require_key(cfg.openai_api_key_env, "OpenAI")
        self.url = f"{cfg.openai_base_url.rstrip('/')}/audio/speech"
        self.model = cfg.openai_model
        self.voice = cfg.openai_voice
        self.speed = float(cfg.speed)
        self._client = client or httpx.Client(timeout=TIMEOUT_S)

    def set_voice(self, voice: str) -> None:
        self.voice = voice

    def set_speed(self, speed: float) -> None:
        self.speed = max(0.25, min(float(speed), 4.0))

    def synth(self, text: str) -> Iterator[np.ndarray]:
        if not text.strip():
            return
        body = {
            "model": self.model,
            "voice": self.voice,
            "input": text,
            "response_format": "pcm",
            "speed": max(0.25, min(self.speed, 4.0)),
        }
        with self._client.stream(
            "POST",
            self.url,
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
            },
            json=body,
        ) as resp:
            if resp.status_code >= 400:
                detail = resp.read().decode(errors="replace").strip()[:200]
                raise RuntimeError(f"OpenAI TTS failed ({resp.status_code}): {detail}")
            yield from _pcm16_chunks(resp.iter_bytes(CHUNK_BYTES))


class ElevenLabsTTS:
    sample_rate = PCM_RATE

    def __init__(self, cfg: TtsConfig, client: httpx.Client | None = None) -> None:
        self._api_key = os.environ.get(cfg.elevenlabs_api_key_env, "").strip()
        self._cli = None if self._api_key else cli_path()
        if not self._api_key and self._cli is None:
            raise RuntimeError(f"ElevenLabs TTS needs {cfg.elevenlabs_api_key_env} or a signed-in ElevenLabs CLI")
        self.model = cfg.elevenlabs_model
        self.voice_id = cfg.elevenlabs_voice_id
        self.speed = float(cfg.speed)
        self._client = (client or httpx.Client(timeout=TIMEOUT_S, trust_env=False)) if self._api_key else None

    def set_voice(self, voice_id: str) -> None:
        self.voice_id = voice_id

    def set_speed(self, speed: float) -> None:
        self.speed = max(0.7, min(float(speed), 1.2))

    def synth(self, text: str) -> Iterator[np.ndarray]:
        if not text.strip():
            return
        body = {
            "text": text,
            "model_id": self.model,
            "voice_settings": {
                "stability": 0.5,
                "similarity_boost": 0.75,
                "speed": max(0.7, min(self.speed, 1.2)),
            },
        }
        if self._cli is not None:
            with closing(self._cli_response(body)) as response:
                yield from _pcm16_chunks(_elevenlabs_cli_pcm(response))
            return
        assert self._client is not None
        url = f"https://api.elevenlabs.io/v1/text-to-speech/{self.voice_id}/stream"
        with self._client.stream(
            "POST",
            url,
            params={"output_format": "pcm_24000"},
            headers={
                "xi-api-key": self._api_key,
                "Content-Type": "application/json",
            },
            json=body,
        ) as resp:
            if resp.status_code >= 400:
                detail = resp.read().decode(errors="replace").strip()[:200]
                raise RuntimeError(f"ElevenLabs TTS failed ({resp.status_code}): {detail}")
            yield from _pcm16_chunks(resp.iter_bytes(CHUNK_BYTES))

    def _cli_response(self, body: dict) -> Iterator[bytes]:
        assert self._cli is not None
        cmd = [self._cli, "text-to-speech", "stream", "--voice-id", self.voice_id,
               "--output-format", "pcm_24000", "--output", "-", "--format", "http",
               "--json", "-", "--no-retry"]
        deadline = monotonic() + TIMEOUT_S
        with subprocess.Popen(cmd, cwd="/", stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL) as proc, selectors.DefaultSelector() as ready:
            assert proc.stdin is not None and proc.stdout is not None
            try:
                proc.stdin.write(json.dumps(body, ensure_ascii=False).encode())
                proc.stdin.close()
                ready.register(proc.stdout, selectors.EVENT_READ)
                while True:
                    if not ready.select(max(0.0, deadline - monotonic())):
                        raise RuntimeError("ElevenLabs speech generation timed out")
                    chunk = os.read(proc.stdout.fileno(), CHUNK_BYTES)
                    if not chunk:
                        break
                    yield chunk
                if proc.wait(timeout=max(0.0, deadline - monotonic())) != 0:
                    raise RuntimeError("ElevenLabs could not generate speech. Check the voice and CLI sign-in.")
            finally:
                if proc.poll() is None:
                    proc.kill()
