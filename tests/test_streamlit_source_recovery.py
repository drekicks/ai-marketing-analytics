"""Exercise data-load failures, retries and campaign selection through the Streamlit entry point."""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from app.utils import data_loader

APP = Path(__file__).resolve().parents[1] / "streamlit_app.py"


@pytest.fixture
def sources(monkeypatch):
    failures = {"fail": False}
    events = []
    original_load = data_loader.get_campaign_data
    original_refresh = data_loader.clear_campaign_data_cache

    def load():
        events.append("load")
        if failures["fail"]:
            raise ValueError("Injected source outage.")
        return original_load()

    def refresh():
        events.append("refresh")
        original_refresh()

    monkeypatch.setattr(data_loader, "get_campaign_data", load)
    monkeypatch.setattr(data_loader, "clear_campaign_data_cache", refresh)
    return failures, events


def test_load_failure_shows_recovery_controls_and_retry_works(sources):
    failures, events = sources
    failures["fail"] = True
    app = AppTest.from_file(str(APP)).run()

    assert not app.exception
    assert len(app.error) == 1
    assert "campaign data couldn't load" in app.error[0].value
    assert app.sidebar.button(key="refresh_data").label == "Refresh data"
    assert not app.chat_input

    failures["fail"] = False
    app.sidebar.button(key="refresh_data").click().run()
    assert not app.exception and not app.error
    assert app.chat_input
    assert app.sidebar.selectbox(key="campaign_selector").value
    assert events == ["load", "refresh", "load"]


def test_refresh_keeps_the_selected_campaign(sources):
    _, events = sources
    app = AppTest.from_file(str(APP)).run()
    app.sidebar.selectbox(key="campaign_selector").select_index(1).run()
    selected = app.sidebar.selectbox(key="campaign_selector").value
    assert app.session_state.analytics_session.active_campaign_id == selected

    app.sidebar.button(key="refresh_data").click().run()
    assert not app.exception and not app.error
    assert app.sidebar.selectbox(key="campaign_selector").value == selected
    assert events == ["load", "load", "refresh", "load"]
