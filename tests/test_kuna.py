"""Tests against a fake Kuna server."""
from aiohttp import web
from aiohttp.test_utils import TestServer
import aiohttp
import pytest

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.kuna_light import api
from custom_components.kuna_light.const import DOMAIN

SERIAL = "ABC123"


class FakeKuna:
    def __init__(self):
        self.bulb = False
        self.tokens = {"tok1"}
        self.next_token = 1
        self.logins = 0
        self.get_fail = None  # None, 429, or 500
        self.gets = 0
        self.app = web.Application()
        self.app.router.add_post("/account/auth/", self.auth)
        self.app.router.add_get("/cameras/{s}/", self.get)
        self.app.router.add_patch("/cameras/{s}/", self.patch)

    def ok(self, req):
        return req.headers.get("Authorization", "")[6:] in self.tokens

    async def auth(self, req):
        body = await req.json()
        if body != {"email": "me@x.com", "password": "pw"}:
            return web.json_response({"detail": "bad"}, status=400)
        self.logins += 1
        tok = f"tok{self.next_token}"
        self.tokens.add(tok)
        return web.json_response({"token": tok})

    def cam(self):
        return {"serial_number": SERIAL, "name": "Front Porch", "bulb_on": self.bulb}

    async def get(self, req):
        assert req.query.get("live") == "1"
        self.gets += 1
        if self.get_fail == 429:
            return web.json_response({}, status=429, headers={"Retry-After": "1200"})
        if self.get_fail:
            return web.json_response({}, status=self.get_fail)
        if not self.ok(req):
            return web.json_response({}, status=401)
        if req.match_info["s"] != SERIAL:
            return web.json_response({}, status=404)
        return web.json_response(self.cam())

    async def patch(self, req):
        if not self.ok(req):
            return web.json_response({}, status=401)
        self.bulb = (await req.json())["bulb_on"]
        return web.json_response(self.cam())


@pytest.fixture
async def fake(monkeypatch):
    f = FakeKuna()
    server = TestServer(f.app)
    await server.start_server()
    base = str(server.make_url("")).rstrip("/")
    monkeypatch.setattr(api, "API_BASE", base)
    orig = api.KunaClient.__init__
    def init(self, session, email, password, base_url=None):
        orig(self, session, email, password, base)
    monkeypatch.setattr(api.KunaClient, "__init__", init)
    yield f
    await server.close()


async def test_client_relogin_on_401(fake):
    async with aiohttp.ClientSession() as s:
        c = api.KunaClient(s, "me@x.com", "pw")
        cam = await c.async_get_camera(SERIAL.lower())
        assert cam["bulb_on"] is False
        assert fake.logins == 1
        fake.tokens.clear()  # expire every token
        fake.next_token = 2
        cam = await c.async_set_bulb(SERIAL, True)
        assert cam["bulb_on"] is True and fake.logins == 2


async def test_bad_login(fake):
    async with aiohttp.ClientSession() as s:
        with pytest.raises(api.KunaAuthError):
            await api.KunaClient(s, "me@x.com", "nope").async_login()


async def test_flow_and_light(hass: HomeAssistant, fake):
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert r["type"] is FlowResultType.FORM

    r2 = await hass.config_entries.flow.async_configure(
        r["flow_id"], {"email": "me@x.com", "password": "bad", "serial": SERIAL})
    assert r2["errors"] == {"base": "invalid_auth"}

    r3 = await hass.config_entries.flow.async_configure(
        r["flow_id"], {"email": "me@x.com", "password": "pw", "serial": "nope"})
    assert r3["errors"] == {"base": "cannot_connect"}

    r4 = await hass.config_entries.flow.async_configure(
        r["flow_id"], {"email": "me@x.com", "password": "pw", "serial": " abc123 "})
    assert r4["type"] is FlowResultType.CREATE_ENTRY
    assert r4["title"] == "Front Porch"
    await hass.async_block_till_done()

    st = hass.states.get("light.front_porch")
    assert st is not None and st.state == "off"

    await hass.services.async_call("light", "turn_on", {"entity_id": "light.front_porch"}, blocking=True)
    assert fake.bulb is True
    assert hass.states.get("light.front_porch").state == "on"

    await hass.services.async_call("light", "turn_off", {"entity_id": "light.front_porch"}, blocking=True)
    assert fake.bulb is False and hass.states.get("light.front_porch").state == "off"

    # change made outside HA (e.g. Kuna schedule) shows up on refresh
    fake.bulb = True
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("light.front_porch").state == "on"

    # duplicate entry aborts
    r5 = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    r6 = await hass.config_entries.flow.async_configure(
        r5["flow_id"], {"email": "me@x.com", "password": "pw", "serial": SERIAL})
    assert r6["type"] is FlowResultType.ABORT

    assert await hass.config_entries.async_unload(entry.entry_id)


async def _setup(hass, fake):
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    await hass.config_entries.flow.async_configure(
        r["flow_id"], {"email": "me@x.com", "password": "pw", "serial": SERIAL})
    await hass.async_block_till_done()
    return hass.config_entries.async_entries(DOMAIN)[0]


async def test_backoff_cap_and_recovery(hass: HomeAssistant, fake):
    from datetime import timedelta
    entry = await _setup(hass, fake)
    coord = entry.runtime_data
    assert coord.update_interval == timedelta(minutes=15)

    fake.get_fail = 500
    await coord.async_refresh()
    assert coord.update_interval == timedelta(minutes=30)
    await coord.async_refresh()
    assert coord.update_interval == timedelta(minutes=60)
    await coord.async_refresh()
    assert coord.update_interval == timedelta(minutes=60)  # capped

    # still controllable while polls fail
    st = hass.states.get("light.front_porch")
    assert st.state != "unavailable"
    assert st.attributes.get("assumed_state") is True
    await hass.services.async_call("light", "turn_on", {"entity_id": "light.front_porch"}, blocking=True)
    assert fake.bulb is True
    assert hass.states.get("light.front_porch").state == "on"

    fake.get_fail = None
    await coord.async_refresh()
    assert coord.update_interval == timedelta(minutes=15)  # recovered
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_retry_after_honored_but_capped(hass: HomeAssistant, fake):
    from datetime import timedelta
    entry = await _setup(hass, fake)
    coord = entry.runtime_data
    fake.get_fail = 429  # Retry-After: 1200 s = 20 min, less than doubling
    await coord.async_refresh()
    assert coord.update_interval == timedelta(minutes=30)
    # a huge Retry-After still can't exceed the cap
    coord.update_interval = timedelta(minutes=15)
    coord._back_off(retry_after=99999)
    assert coord.update_interval == timedelta(minutes=60)
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_options_poll_rate(hass: HomeAssistant, fake):
    from datetime import timedelta
    entry = await _setup(hass, fake)
    r = await hass.config_entries.options.async_init(entry.entry_id)
    assert r["type"] is FlowResultType.FORM
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"poll_minutes": 30})
    assert r["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.runtime_data.update_interval == timedelta(minutes=30)
    assert await hass.config_entries.async_unload(entry.entry_id)
