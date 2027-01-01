"""Offline, opt-in native Markdown card checks (#487), not visual approval.

Run `python -m pytest tests/frontend/markdown_card.py --no-cov` explicitly.
Use the repository test environment plus home-assistant-frontend 20260128.6,
Playwright 1.65.3 and Chromium on PATH (or Playwright's Chromium). No HA
server, user profile or external resources required. The panel loader is
private to this frontend version; check it again when updating the wheel.

Checks include unusual names against the published YAML.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from shutil import which

import hass_frontend
from homeassistant.core import HomeAssistant
from homeassistant.helpers.template import Template
from playwright.async_api import Locator, Route, async_playwright

from tests.test_issue292_card_wording import _cards, _incident, _load, _scene


@asynccontextmanager
async def native_markdown() -> AsyncIterator[Callable[[str, str], Awaitable[Locator]]]:
    """Load Lovelace from local assets and supply Core's result at the transport boundary."""
    bundles = hass_frontend.where() / "frontend_latest"
    origin = "https://fixture.invalid/"
    assets = {origin + "frontend_latest/" + p.name: p for p in bundles.glob("*.js")}
    assets.update(
        {
            origin + p.relative_to(bundles.parent).as_posix(): p
            for p in (bundles.parent / "static").rglob("*.json")
            if p.name.startswith(("en-", "en.", "add-all-tz"))
        }
    )
    errors: list[str] = []

    async def handle(route: Route) -> None:
        url = route.request.url
        if url == origin:
            await route.fulfill(content_type="text/html", body="<!doctype html><body></body>")
        elif url in assets:
            await route.fulfill(
                path=assets[url],
                content_type="text/javascript" if url.endswith(".js") else "application/json",
            )
        else:
            errors.append(url)
            await route.abort()

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            executable_path=which("chromium"),
            args=["--host-resolver-rules=MAP * ~NOTFOUND", "--disable-background-networking"],
        )
        page = await browser.new_page(service_workers="block", locale="en")
        page.set_default_timeout(10000)
        page.on("pageerror", lambda e: errors.append(str(e)))
        await page.context.route("**/*", handle)
        await page.context.route_web_socket("**/*", lambda ws: ws.close())
        await page.goto(origin)
        (app,) = bundles.glob("app.*.js")
        await page.add_script_tag(type="module", url=origin + "frontend_latest/" + app.name)
        await page.evaluate("""async () => {
            const panel = document.createElement('partial-panel-resolver');
            await (panel._getRoutes || panel.getRoutes).call(panel,{lovelace:{component_name:'lovelace',url_path:'lovelace'}}).routes.lovelace.load();
            window.helpers = await window.loadCardHelpers();
        }""")

        async def render(template: str, result: str) -> Locator:
            await page.evaluate(
                """async ([template, result]) => {
                const card = window.helpers.createCardElement({type:'markdown',content:template});
                await customElements.whenDefined('hui-markdown-card');
                window.subscribed = false;
                card.hass = {user:{name:'Synthetic'},themes:{themes:{},default_theme:'default'},connection:{
                   async subscribeMessage(callback,msg) {
                      if(msg.type !== 'render_template' || msg.template !== template) throw Error('unexpected subscription');
                      window.subscribed = true;
                      callback({result});
                      return () => {};
                   }
                }};
                document.body.replaceChildren(card);
            }""",
                [template, result],
            )
            card = page.locator("hui-markdown-card ha-markdown-element")
            await card.wait_for()
            assert await page.evaluate("window.subscribed")

            assert not errors
            return card

        try:
            yield render
        finally:
            await browser.close()
        assert not errors


ADVERSARIAL = (
    "Synthetic **West** | [link](https://test.invalid)",
    "Synthetic **X** | [link](https://test.invalid)\r\n\n# _A_ {{ 1 }} <b>B</b> &amp; 🐾",
    r"\\|`_` [x] &copy; <https://test.invalid>",
    "   ",
    "Café 😁 https://test.invalid",
    "Synthetic alpha@example.invalid",
    "Synthetic https://test.invalid/asset?a=b&c=d www.test.invalid",
    "Synthetic" + "Ridgeline0123456789" * 8 + "END",
)


async def test_native_markdown(hass: HomeAssistant) -> None:
    """Require a literal heading and native safety detail lists."""
    names = ("Synthetic West", None, *ADVERSARIAL)
    template = _cards()["Active Bushfires"]
    failures = []
    async with native_markdown() as render:
        for headline in names:
            incident = _incident("test", False, "Advice", 5.0)
            incident["headline"] = headline
            covering = {**_incident("inside", True), "headline": headline}
            _load(hass, _scene(covering=[covering], nearby=[incident]))
            result = Template(template, hass).async_render(parse_result=False, strict=True)
            card = await render(template, result)
            expected = " ".join((headline or "").split()) or "Unnamed incident"
            details = await card.locator("h3 + ul > li").all_inner_texts()
            tree = await card.aria_snapshot()
            if (
                details
                != [
                    "Level: Emergency Warning",
                    "Distance: Inside this incident's area",
                    "Level: Advice",
                    "Distance: 5.0 km S",
                ]
                or await card.locator("h3 *, table, img, iframe").count()
                or await card.locator("h3").all_inner_texts() != [expected, expected]
                or await card.get_by_role("heading", level=3, name=expected, exact=True).count()
                != 2
                or await card.locator("a").evaluate_all("as => as.map(a => a.getAttribute('href'))")
                != ["https://www.abc.net.au/emergency"]
            ):
                failures.append((headline, details, tree))
    assert not failures, "\n".join(
        f"{name!r} -> {details!r}\n{tree}" for name, details, tree in failures
    )
