"""The API can host the worker in-process. These tests drive the lifespan via
TestClient's context manager, which is what actually runs startup/shutdown."""

import pytest
from fastapi.testclient import TestClient

import presentation.app
from shared.exceptions.workflow import TemporalConnectionError


class FakeWorker:
    def __init__(self, task_queue="process_pdf_queue"):
        self.task_queue = task_queue
        self.entered = False
        self.exited = False

    async def __aenter__(self):
        self.entered = True
        return self

    async def __aexit__(self, *args):
        self.exited = True


@pytest.fixture
def worker(monkeypatch):
    """Captures the workers the lifespan builds, if it builds any at all."""
    built = []

    def creating(task_queue):
        async def fake_create():
            built.append(FakeWorker(task_queue))
            return built[-1]

        return fake_create

    monkeypatch.setattr(presentation.app, "create_process_pdf_worker", creating("process_pdf_queue"))
    monkeypatch.setattr(presentation.app, "create_legal_advice_worker", creating("legal_advice_queue"))
    return built


def test_no_worker_when_the_setting_is_off(worker, monkeypatch):
    monkeypatch.setenv("RUN_WORKER_IN_API", "false")
    monkeypatch.setattr("shared.config._settings_instance", None)

    with TestClient(presentation.app.app) as client:
        assert client.get("/health").status_code == 200

    assert worker == []


def test_both_workers_run_when_the_setting_is_on(worker, monkeypatch):
    monkeypatch.setenv("RUN_WORKER_IN_API", "true")
    monkeypatch.setattr("shared.config._settings_instance", None)

    with TestClient(presentation.app.app) as client:
        assert client.get("/health").status_code == 200
        # with the PDF worker alone, a submitted review waited for ever
        assert [one.task_queue for one in worker] == ["process_pdf_queue", "legal_advice_queue"]
        assert all(one.entered for one in worker)

    assert all(one.exited for one in worker)


def test_the_workers_are_stopped_on_shutdown(worker, monkeypatch):
    monkeypatch.setenv("RUN_WORKER_IN_API", "true")
    monkeypatch.setattr("shared.config._settings_instance", None)

    with TestClient(presentation.app.app):
        pass

    assert len(worker) == 2
    assert all(one.exited for one in worker)


def test_startup_fails_loudly_when_temporal_is_down(monkeypatch):
    """An API asked to host the worker but running without one is a trap:
    uploads would be accepted that nothing ever picks up."""
    monkeypatch.setenv("RUN_WORKER_IN_API", "true")
    monkeypatch.setattr("shared.config._settings_instance", None)

    async def explode():
        raise TemporalConnectionError("could not reach Temporal at localhost:7233")

    monkeypatch.setattr(presentation.app, "create_process_pdf_worker", explode)

    with pytest.raises(TemporalConnectionError), TestClient(presentation.app.app):
        pass


def test_the_setting_defaults_to_off(monkeypatch):
    """A fresh deployment must not silently host a worker."""
    from shared.config import Settings

    monkeypatch.delenv("RUN_WORKER_IN_API", raising=False)
    fields = Settings.model_fields

    assert fields["run_worker_in_api"].default is False


def test_the_setting_parses_truthy_strings(monkeypatch):
    import shared.config

    monkeypatch.setenv("RUN_WORKER_IN_API", "true")
    monkeypatch.setattr(shared.config, "_settings_instance", None)

    assert shared.config.get_setting().run_worker_in_api is True
