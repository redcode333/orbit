"""Voice: the owner's only, through the connector, and nothing it hears does anything by itself."""

from pathlib import Path

import httpx

from orbit.api import create_app
from orbit.bridge.forwarder import DEEPGRAM
from orbit.config import Limits
from orbit.site import SiteOptions, add_site
from orbit.voice import MOST_AUDIO, Voice

from .scripted import make_engine, one_round, spec
from .server import serving
from .test_site import KEY, asks_once, owner, person

SOUND = {"Content-Type": "audio/webm"}


def deepgram(seen: list[httpx.Request]) -> Voice:
    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("/v1/listen"):
            said = {"results": {"channels": [{"alternatives": [{"transcript": "yes"}]}]}}
            return httpx.Response(200, json=said)
        return httpx.Response(200, content=b"mp3")

    http = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    return Voice("http://gateway/deepgram/one", http)


async def test_only_the_owner_may_speak_or_be_read_to(tmp_path: Path) -> None:
    seen: list[httpx.Request] = []
    engine = make_engine(tmp_path / "o.db", one_round(spec("a")), scout=asks_once)  # pyright: ignore[reportArgumentType]
    app = create_app(engine, KEY)
    options = SiteOptions(visitors=True)
    add_site(app, engine, KEY, Limits(), options=options, voice=deepgram(seen))
    async with serving(app) as url:
        async with person(url) as visitor:
            assert (await visitor.get("/api/me")).json()["voice"] is False
            sent = await visitor.post("/api/listen", content=b"abc", headers=SOUND)
            assert sent.status_code == 403
            assert (await visitor.post("/api/speak", json={"text": "hi"})).status_code == 403
            assert not seen
        async with owner(url) as boss:
            assert (await boss.get("/api/me")).json()["voice"] is True
            heard = await boss.post("/api/listen", content=b"abc", headers=SOUND)
            assert heard.json() == {"words": "yes"}
            # The words come back and nothing else happens: no job, nothing agreed to.
            assert not engine.jobs()
            assert seen[0].url.params["model"] == "nova-3"
            assert seen[0].url.params["smart_format"] == "true"
            assert "authorization" not in seen[0].headers
            read = await boss.post("/api/speak", json={"text": "hi"})
            assert read.content == b"mp3" and read.headers["content-type"] == "audio/mpeg"
            typed = await boss.post("/api/listen", content=b"abc")
            assert typed.status_code == 400
            long = await boss.post("/api/listen", content=b"0" * (MOST_AUDIO + 1), headers=SOUND)
            assert long.status_code == 413
    await engine.close()


def test_the_forwarder_passes_only_listen_and_speak() -> None:
    assert DEEPGRAM == (("POST", r"/v1/listen"), ("POST", r"/v1/speak"))
