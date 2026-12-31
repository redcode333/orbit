"""The demo page is served as it was made, may reach nothing, and loosens no other page."""

from pathlib import Path

from orbit.api import create_app
from orbit.config import Limits
from orbit.site import DEMO, SiteOptions, add_site

from .scripted import make_engine, one_round, spec
from .server import serving
from .test_site import KEY, asks_once, person


async def test_the_demo_has_its_own_headers_and_nothing_else_does(tmp_path: Path) -> None:
    engine = make_engine(tmp_path / "o.db", one_round(spec("a")), scout=asks_once)  # pyright: ignore[reportArgumentType]
    app = create_app(engine, KEY)
    add_site(app, engine, KEY, Limits(), options=SiteOptions(visitors=True))
    async with serving(app) as url, person(url) as visitor:
        demo = await visitor.get("/demo")
        front = await visitor.get("/")
        panel = await visitor.get("/panel")
    await engine.close()
    assert demo.status_code == 200 and demo.content == DEMO.read_bytes()
    policy = demo.headers["content-security-policy"]
    assert "default-src 'none'" in policy and "script-src 'sha256-" in policy
    assert "unsafe-inline'; font-src data:" in policy and "connect-src" not in policy
    assert "script-src" not in front.headers["content-security-policy"]
    assert 'href="/demo">Try the demo PC' in front.text
    # Only the front page may show the film, and it asks nothing of YouTube until it is pressed.
    assert (
        "frame-src 'self' https://www.youtube-nocookie.com"
        in (front.headers["content-security-policy"])
    )
    assert "youtube" not in panel.headers["content-security-policy"]
    assert "youtube-nocookie" not in front.text and '<iframe src="https' not in front.text
