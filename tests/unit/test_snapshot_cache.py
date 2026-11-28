import json

from fastapi.testclient import TestClient

from scripts.generate_data import generate
from services.api.app import create_app
from services.evidence_worker.reconciler import reconcile
from shared.database.repository import store_event, upsert_snapshot
from shared.database.session import make_session_factory
from shared import snapshot_cache


class FakeRedis:
    def __init__(self, values=None, down=False):
        self.values = values or {}
        self.down = down
        self.calls = []

    def get(self, key):
        self.calls.append(("get", key))
        if self.down:
            raise ConnectionError("Redis unavailable")
        return self.values.get(key)

    def set(self, key, value, ex=None, nx=False):
        self.calls.append(("set", key, ex, nx))
        if self.down:
            raise ConnectionError("Redis unavailable")
        self.values[key] = value

    def delete(self, key):
        self.calls.append(("delete", key))
        if self.down:
            raise ConnectionError("Redis unavailable")
        self.values.pop(key, None)


def _snapshot():
    events, _ = generate(42, 1)
    event = events[0]
    data = {"event_count": 1, "result": reconcile(event.return_id, [event], {}).model_dump(mode="json")}
    return event, data


def _store_snapshot(session_factory, event, data):
    with session_factory() as session:
        store_event(session, event)
        upsert_snapshot(session, event.return_id, data["result"], data["event_count"])


def test_reconciliation_uses_cached_snapshot_and_live_bypasses_cache(monkeypatch):
    event, data = _snapshot()
    fake = FakeRedis({f"snapshot:{event.return_id}": json.dumps(data)})
    monkeypatch.setattr(snapshot_cache, "_redis_client", lambda: fake)
    client = TestClient(create_app(make_session_factory("sqlite://")))

    response = client.get(f"/returns/{event.return_id}/reconciliation")
    assert response.status_code == 200
    assert response.json() == {"source": "snapshot", **data}

    live = client.get(f"/returns/{event.return_id}/reconciliation?live=true")
    assert live.status_code == 404
    assert fake.calls == [("get", f"snapshot:{event.return_id}")]


def test_reconciliation_cache_miss_reads_database_and_fills_cache(monkeypatch):
    event, data = _snapshot()
    session_factory = make_session_factory("sqlite://")
    _store_snapshot(session_factory, event, data)
    fake = FakeRedis()
    monkeypatch.setattr(snapshot_cache, "_redis_client", lambda: fake)
    client = TestClient(create_app(session_factory))

    response = client.get(f"/returns/{event.return_id}/reconciliation")
    assert response.status_code == 200
    assert response.json() == {"source": "snapshot", **data}
    assert json.loads(fake.values[f"snapshot:{event.return_id}"]) == data
    assert fake.calls == [("get", f"snapshot:{event.return_id}"),
                          ("set", f"snapshot:{event.return_id}", 3600, True)]


def test_reconciliation_redis_down_falls_back_to_database(monkeypatch):
    event, data = _snapshot()
    session_factory = make_session_factory("sqlite://")
    _store_snapshot(session_factory, event, data)
    fake = FakeRedis(down=True)
    monkeypatch.setattr(snapshot_cache, "_redis_client", lambda: fake)
    client = TestClient(create_app(session_factory))

    response = client.get(f"/returns/{event.return_id}/reconciliation")
    assert response.status_code == 200
    assert response.json() == {"source": "snapshot", **data}
    assert fake.calls == [("get", f"snapshot:{event.return_id}"),
                          ("set", f"snapshot:{event.return_id}", 3600, True)]


def test_reconciliation_malformed_cache_falls_back_to_database(monkeypatch):
    event, data = _snapshot()
    session_factory = make_session_factory("sqlite://")
    _store_snapshot(session_factory, event, data)
    malformed_values = [
        {"event_count": data["event_count"]},
        {"event_count": data["event_count"], "result": {}},
    ]

    for malformed in malformed_values:
        fake = FakeRedis({f"snapshot:{event.return_id}": json.dumps(malformed)})
        monkeypatch.setattr(snapshot_cache, "_redis_client", lambda: fake)
        client = TestClient(create_app(session_factory))

        response = client.get(f"/returns/{event.return_id}/reconciliation")
        assert response.status_code == 200
        assert response.json() == {"source": "snapshot", **data}
        assert fake.calls == [("get", f"snapshot:{event.return_id}"),
                              ("set", f"snapshot:{event.return_id}", 3600, True)]


def test_api_cache_fill_uses_only_if_absent(monkeypatch):
    event, data = _snapshot()
    session_factory = make_session_factory("sqlite://")
    _store_snapshot(session_factory, event, data)
    fake = FakeRedis()
    monkeypatch.setattr(snapshot_cache, "_redis_client", lambda: fake)

    response = TestClient(create_app(session_factory)).get(
        f"/returns/{event.return_id}/reconciliation")
    assert response.status_code == 200
    assert fake.calls == [("get", f"snapshot:{event.return_id}"),
                          ("set", f"snapshot:{event.return_id}", 3600, True)]
