"""Speech to words and words to speech: Deepgram, through the connector that holds the key.

Nothing is kept. A recording goes through to Deepgram and is gone when the words come back.
"""

import httpx

LISTEN = "/v1/listen"
SPEAK = "/v1/speak"
# A minute of speech from a browser is well under this.
MOST_AUDIO = 1_500_000
MOST_SPOKEN = 500
# A warm British baritone.
VOICE = "aura-2-draco-en"


class VoiceError(Exception):
    pass


class Voice:
    def __init__(self, address: str, http: httpx.AsyncClient) -> None:
        self._address = address
        self._http = http

    async def hear(self, audio: bytes, kind: str) -> str:
        """The words in a recording. Empty if none were heard."""
        response = await self._post(
            LISTEN,
            params={"model": "nova-3", "smart_format": "true"},
            content=audio,
            headers={"Content-Type": kind},
        )
        try:
            heard = response.json()["results"]["channels"][0]["alternatives"][0]["transcript"]
        except (ValueError, KeyError, IndexError, TypeError):
            raise VoiceError("Deepgram gave no words back") from None
        return str(heard).strip()

    async def speak(self, text: str) -> bytes:
        """An MP3 of the words."""
        response = await self._post(SPEAK, params={"model": VOICE}, json={"text": text})
        return response.content

    async def _post(self, path: str, **more: object) -> httpx.Response:
        try:
            response = await self._http.post(self._address + path, timeout=60, **more)  # pyright: ignore[reportArgumentType]
        except httpx.HTTPError as error:
            raise VoiceError(f"could not reach Deepgram: {type(error).__name__}") from None
        if response.status_code != 200:
            raise VoiceError(f"Deepgram said {response.status_code}")
        return response
