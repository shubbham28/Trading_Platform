"""Engine authentication.

The gap this closes: for six phases, anything that could open a socket to the
engine could call `POST /approvals/{id}/approve` and send a live order to a real
venue. The Node BFF exists to hold auth and held none, and the engine's port is
published.

These tests remove the shared secret that `conftest` attaches to every other
TestClient, so they prove the middleware refuses rather than assume it.
"""
import pytest

pytest.importorskip('fastapi', reason='fastapi not installed')

from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402
from app.auth import HEADER  # noqa: E402
from db.session import create_all, get_engine, reset_engine  # noqa: E402
from tests.conftest import TEST_ENGINE_SECRET  # noqa: E402

GUARDED = '/strategy/list'  # no database, no credentials: isolates the guard


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setenv('DATABASE_URL', f'sqlite+pysqlite:///{tmp_path}/auth.db')
    reset_engine()
    create_all(get_engine())
    yield
    reset_engine()


def unauthenticated() -> TestClient:
    """A client with the suite's default secret stripped off."""
    client = TestClient(main.app)
    client.headers.pop(HEADER, None)
    return client


def test_a_guarded_route_refuses_a_request_with_no_credentials(db):
    with unauthenticated() as client:
        response = client.get(GUARDED)
    assert response.status_code == 401
    assert 'credentials' in response.json()['detail'].lower()


def test_a_guarded_route_refuses_the_wrong_secret(db):
    with TestClient(main.app, headers={HEADER: 'not-the-secret'}) as client:
        response = client.get(GUARDED)
    assert response.status_code == 401


def test_a_prefix_of_the_real_secret_is_still_refused(db):
    """A length-or-prefix comparison would let this through."""
    with TestClient(main.app, headers={HEADER: TEST_ENGINE_SECRET[:-1]}) as client:
        assert client.get(GUARDED).status_code == 401


def test_the_right_secret_passes_through(db):
    with TestClient(main.app, headers={HEADER: TEST_ENGINE_SECRET}) as client:
        assert client.get(GUARDED).status_code == 200


def test_an_unset_secret_refuses_everything_rather_than_waving_it_through(
    db, monkeypatch
):
    """The failure mode that matters.

    'Auth is off because nobody configured it' is how this gap survived six
    phases. Unset must fail closed, and 503 rather than 401 because the fault is
    the server's, not the caller's.
    """
    monkeypatch.delenv('ENGINE_SHARED_SECRET', raising=False)
    with TestClient(main.app, headers={HEADER: 'anything'}) as client:
        response = client.get(GUARDED)
    assert response.status_code == 503
    assert 'ENGINE_SHARED_SECRET' in response.json()['detail']


def test_approvals_is_guarded(db):
    """The route whose exposure is the actual danger."""
    with unauthenticated() as client:
        assert client.post('/approvals/1/approve', json={}).status_code == 401


def test_health_answers_without_credentials(db):
    """A monitor that needs credentials to say 'I am down' is not a monitor."""
    with unauthenticated() as client:
        response = client.get('/health')
    assert response.status_code == 200
    assert response.json()['auth']['shared_secret_configured'] is True


def test_health_reports_a_missing_secret_rather_than_hiding_it(db, monkeypatch):
    monkeypatch.delenv('ENGINE_SHARED_SECRET', raising=False)
    with unauthenticated() as client:
        body = client.get('/health').json()
    assert body['auth']['shared_secret_configured'] is False
    assert body['status'] == 'degraded'
    assert 'ENGINE_SHARED_SECRET' in body['auth']['error']


def test_health_never_echoes_the_secret(db):
    with unauthenticated() as client:
        raw = client.get('/health').text
    assert TEST_ENGINE_SECRET not in raw


def test_cors_is_not_open_to_every_origin():
    """`allow_origins=['*']` with credentials is rejected by browsers anyway,
    and it is the same trust boundary as the secret."""
    from fastapi.middleware.cors import CORSMiddleware

    cors = [m for m in main.app.user_middleware if m.cls is CORSMiddleware]
    assert cors, 'CORS middleware is not installed'
    origins = cors[0].kwargs['allow_origins']
    assert '*' not in origins, origins
