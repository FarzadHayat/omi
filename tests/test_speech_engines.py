"""Unit tests for local & cloud STT/TTS engines and availability discovery."""

from __future__ import annotations

import json
import sys
import numpy as np
import httpx
import pytest

from omi.config import SttConfig, TtsConfig
from omi.stt import available_stt_engines, create as create_stt
from omi.stt.cloud import DeepgramSTT, ElevenLabsSTT, GroqSTT, OpenAISTT, pcm_to_wav_bytes
from omi.tts import available_tts_engines, create as create_tts
from omi.tts.cloud import ElevenLabsTTS, OpenAITTS


def test_pcm_to_wav_bytes_roundtrip() -> None:
    pcm = np.linspace(-0.5, 0.5, 1600, dtype=np.float32)
    wav = pcm_to_wav_bytes(pcm)
    assert wav[:4] == b"RIFF"
    assert wav[8:12] == b"WAVE"
    assert len(wav) > 3200


def test_groq_and_openai_stt_requests(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, json={"text": "Hello from cloud!"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    monkeypatch.setenv("OPENAI_API_KEY", "sk_test")

    cfg = SttConfig(hotwords=["Omi", "Omarchy"])
    pcm = np.ones(1600, dtype=np.float32) * 0.2

    g = GroqSTT(cfg, client=client)
    assert g.transcribe(pcm) == "Hello from cloud!"
    assert "api.groq.com" in str(seen[-1].url)
    assert seen[-1].headers["Authorization"] == "Bearer gsk_test"

    o = OpenAISTT(cfg, client=client)
    assert o.transcribe(pcm) == "Hello from cloud!"
    assert "api.openai.com" in str(seen[-1].url)
    assert seen[-1].headers["Authorization"] == "Bearer sk_test"


def test_deepgram_stt_keyterms(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(
            200,
            json={"results": {"channels": [{"alternatives": [{"transcript": "Deepgram Nova three."}]}]}},
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setenv("DEEPGRAM_API_KEY", "dg_test")
    dg = DeepgramSTT(SttConfig(hotwords=["Omi", "Hyprland"]), client=client)
    assert dg.transcribe(np.ones(1600, dtype=np.float32) * 0.2) == "Deepgram Nova three."
    url = str(seen[0].url)
    assert "model=nova-3" in url
    assert "keyterm=Omi" in url
    assert seen[0].headers["Authorization"] == "Token dg_test"


def test_cloud_tts_streaming_pcm(monkeypatch: pytest.MonkeyPatch) -> None:
    pcm16 = (np.linspace(-0.5, 0.5, 480, dtype=np.float32) * 32767).astype("<i2").tobytes()
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, content=pcm16)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setenv("OPENAI_API_KEY", "sk_test")
    monkeypatch.setenv("ELEVENLABS_API_KEY", "el_test")

    ot = OpenAITTS(TtsConfig(openai_voice="coral", speed=1.1), client=client)
    chunks = list(ot.synth("Hello world."))
    assert len(chunks) >= 1
    out = np.concatenate(chunks)
    assert out.dtype == np.float32
    assert len(out) == 480
    body = json.loads(seen[0].content)
    assert body["voice"] == "coral"
    assert body["response_format"] == "pcm"

    et = ElevenLabsTTS(TtsConfig(), client=client)
    chunks2 = list(et.synth("Hello eleven."))
    assert len(np.concatenate(chunks2)) == 480
    assert "output_format=pcm_24000" in str(seen[1].url)
    assert seen[1].headers["xi-api-key"] == "el_test"


def test_elevenlabs_scribe_sends_only_real_utterances(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = []

    def transcribe(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, json={"text": "  Olá, Omi.  "})

    monkeypatch.setenv("ELEVENLABS_API_KEY", "fake-key")
    cfg = SttConfig(engine="elevenlabs", language="pt")
    assert isinstance(create_stt(cfg), ElevenLabsSTT)
    assert next(row for row in available_stt_engines(cfg) if row["name"] == "elevenlabs")["installed"]
    with httpx.Client(transport=httpx.MockTransport(transcribe)) as client:
        stt = ElevenLabsSTT(cfg, client=client)
        assert stt.transcribe(np.zeros(2000, np.float32)) == ""
        assert stt.transcribe(np.ones(100, np.float32)) == ""
        assert stt.transcribe(np.full(1600, 0.2, np.float32)) == "Olá, Omi."
    request, = seen
    assert str(request.url) == "https://api.elevenlabs.io/v1/speech-to-text"
    assert request.headers["xi-api-key"] == "fake-key"
    assert b'name="model_id"\r\n\r\nscribe_v3' in request.content
    assert b'name="language_code"\r\n\r\npt' in request.content
    assert b"RIFF" in request.content
    assert b'name="keyterms"' not in request.content


def test_missing_cloud_key_errors_cleanly(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    monkeypatch.setattr("omi.tts.cloud.cli_path", lambda: None)
    with pytest.raises(RuntimeError, match="GROQ_API_KEY"):
        create_stt(SttConfig(engine="groq"))
    with pytest.raises(RuntimeError, match="ELEVENLABS_API_KEY"):
        create_tts(TtsConfig(engine="elevenlabs"))


def test_available_engines_reflect_env_and_local_files(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "gsk_123")
    monkeypatch.delenv("DEEPGRAM_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "sk_123")
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    monkeypatch.setattr("omi.elevenlabs.cli_path", lambda: None)

    stt_rows = {r["name"]: r for r in available_stt_engines(SttConfig(parakeet_dir=str(tmp_path / "none")))}
    assert stt_rows["parakeet"]["installed"] is False
    assert stt_rows["groq"]["installed"] is True
    assert stt_rows["deepgram"]["installed"] is False
    assert stt_rows["openai"]["installed"] is True

    tts_rows = {r["name"]: r for r in available_tts_engines(TtsConfig(kokoro_model=str(tmp_path / "none")))}
    assert tts_rows["kokoro"]["installed"] is False
    assert tts_rows["openai"]["installed"] is True
    assert tts_rows["elevenlabs"]["installed"] is False


@pytest.mark.parametrize(
    "header",
    [
        pytest.param(b"HTTP/1.1 200 OK\r\ncontent-type: audio/pcm\r\n\r\n", id="pcm"),
        pytest.param(b'{"chunk": "json-wrapped audio"}\n', id="json"),
        pytest.param(b"HTTP/1.1 200 OK\r\ncontent-type: audio/mpeg\r\n\r\n", id="mp3"),
        pytest.param(b"HTTP/1.1 401 Unauthorized\r\ncontent-type: application/json\r\n\r\n", id="error"),
    ],
)
def test_elevenlabs_cli_plays_only_successful_pcm_responses(tmp_path, monkeypatch, header):
    cli = tmp_path / "elevenlabs"
    cli.write_text(f"#!{sys.executable}\n"
                   "import json, struct, sys\n"
                   "assert sys.argv[1:5] == ['text-to-speech', 'stream', '--voice-id', 'fixture-voice']\n"
                   "assert sys.argv[5:13] == ['--output-format', 'pcm_24000', '--output', '-',"
                   " '--format', 'http', '--json', '-']\n"
                   "assert json.load(sys.stdin)['model_id'] == 'eleven_v4_turbo'\n"
                   f"sys.stdout.buffer.write({header!r})\n"
                   "sys.stdout.buffer.write(struct.pack('<hh', 16384, -16384))\n")
    cli.chmod(0o700)
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    monkeypatch.setattr("omi.tts.cloud.cli_path", lambda: str(cli))
    monkeypatch.setattr("omi.elevenlabs.cli_path", lambda: str(cli))
    cfg = TtsConfig(engine="elevenlabs", elevenlabs_voice_id="fixture-voice", elevenlabs_model="eleven_v4_turbo")
    assert next(row for row in available_tts_engines(cfg) if row["name"] == "elevenlabs")["installed"]
    speech = create_tts(cfg).synth("Voice test.")
    if b"audio/pcm" in header:
        assert np.concatenate(list(speech)).tolist() == [0.5, -0.5]
    else:
        with pytest.raises(RuntimeError, match="did not return PCM audio"):
            next(speech)
