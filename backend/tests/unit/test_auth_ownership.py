"""Firebase token verification, per-user session ownership and the one-time
legacy-session claim."""

import time
from datetime import datetime, timedelta, timezone

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from app.auth.firebase import AuthUser, InvalidToken, current_user, verify_id_token
from app.contracts import EvidenceChunk, ResearchRequest
from app.core.config import settings
from app.main import app
from app.persistence.models import ResearchSession
from app.persistence.repository import InMemorySessionRepository
from app.persistence.runtime import set_repository
from app.retrieval.chroma import InMemoryEvidenceIndex
from app.services.branch_expansion import ensure_session_indexed
from app.services.legacy_claim import claim_legacy_sessions, eligible

PROJECT = "arbor-test"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OWNER = AuthUser("owner-uid", "me@gmail.com", True, "google.com")
STRANGER = AuthUser("stranger-uid", "other@gmail.com", True, "google.com")
CUTOFF = datetime(2026, 12, 4, 12, tzinfo=timezone.utc)


def _token(**overrides):
    now = int(time.time())
    claims = {
        "aud": PROJECT,
        "iss": f"https://securetoken.google.com/{PROJECT}",
        "sub": "uid-123",
        "iat": now,
        "exp": now + 600,
        "auth_time": now,
        "email": "me@gmail.com",
        "email_verified": True,
        "firebase": {"sign_in_provider": "google.com"},
        **overrides,
    }
    return jwt.encode(claims, KEY, algorithm="RS256")


def _session(session_id, owner=None, created=None, evidence=()):
    created = created or datetime(2026, 12, 2, tzinfo=timezone.utc)
    return ResearchSession(
        session_id=session_id,
        owner_uid=owner,
        request=ResearchRequest(topic=f"topic {session_id}"),
        status="completed",
        created_at=created,
        updated_at=created,
        evidence=list(evidence),
    )


def _client():
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    )


def _as(user):
    app.dependency_overrides[current_user] = lambda: user


@pytest.fixture
def legacy_config(monkeypatch):
    monkeypatch.setattr(settings, "legacy_owner_email", "Me@Gmail.com")
    monkeypatch.setattr(settings, "legacy_claim_before", CUTOFF)


# --------------------------------------------------------- token verification


def test_valid_token_yields_uid_email_and_provider():
    user = verify_id_token(_token(), PROJECT, key=KEY.public_key())
    assert user == AuthUser("uid-123", "me@gmail.com", True, "google.com")


@pytest.mark.parametrize(
    "overrides",
    [
        {"exp": int(time.time()) - 3600},
        {"aud": "another-project"},
        {"iss": "https://securetoken.google.com/another-project"},
        {"sub": ""},
        {"auth_time": int(time.time()) + 3600},
    ],
)
def test_invalid_claims_are_rejected(overrides):
    with pytest.raises(InvalidToken):
        verify_id_token(_token(**overrides), PROJECT, key=KEY.public_key())


def test_token_signed_by_another_key_is_rejected():
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with pytest.raises(InvalidToken):
        verify_id_token(_token(), PROJECT, key=other.public_key())


@pytest.mark.real_auth
@pytest.mark.asyncio
async def test_research_endpoints_require_a_bearer_token(monkeypatch):
    monkeypatch.setattr(settings, "firebase_project_id", PROJECT)
    set_repository(InMemorySessionRepository())
    async with _client() as client:
        for method, path in [
            ("GET", "/api/research"),
            ("GET", "/api/research/x"),
            ("DELETE", "/api/research/x"),
            ("POST", "/api/research/stream"),
        ]:
            response = await client.request(method, path)
            assert response.status_code == 401, path
        bad = await client.get(
            "/api/research", headers={"Authorization": "Bearer not-a-jwt"}
        )
        assert bad.status_code == 401
        assert (await client.get("/health")).status_code == 200


@pytest.mark.real_auth
@pytest.mark.asyncio
async def test_verified_token_reaches_the_endpoint(monkeypatch):
    monkeypatch.setattr(settings, "firebase_project_id", PROJECT)
    monkeypatch.setattr(
        "app.auth.firebase._signing_key", lambda token: KEY.public_key()
    )
    repository = InMemorySessionRepository()
    await repository.create(_session("mine", owner="uid-123"))
    set_repository(repository)
    async with _client() as client:
        response = await client.get(
            "/api/research", headers={"Authorization": f"Bearer {_token()}"}
        )
    assert [s["session_id"] for s in response.json()] == ["mine"]


# ------------------------------------------------------------------ ownership


@pytest.mark.asyncio
async def test_other_users_cannot_see_or_touch_a_session():
    repository = InMemorySessionRepository()
    await repository.create(_session("owned", owner=OWNER.uid))
    set_repository(repository)
    async with _client() as client:
        _as(STRANGER)
        assert (await client.get("/api/research")).json() == []
        assert (await client.get("/api/research/owned")).status_code == 404
        rename = await client.patch("/api/research/owned", json={"title": "mine now"})
        assert rename.status_code == 404
        assert (await client.post("/api/research/owned/cancel")).status_code == 404
        expand = await client.post(
            "/api/research/expand", json={"session_id": "owned", "node_id": "root"}
        )
        assert expand.status_code == 404
        assert (await client.delete("/api/research/owned")).status_code == 404

        _as(OWNER)
        assert [
            s["session_id"] for s in (await client.get("/api/research")).json()
        ] == ["owned"]
        assert (await client.get("/api/research/owned")).status_code == 200
    stored = await repository.get("owned")
    assert stored.title is None and stored.owner_uid == OWNER.uid


@pytest.mark.asyncio
async def test_unowned_sessions_are_visible_to_nobody():
    repository = InMemorySessionRepository()
    await repository.create(_session("legacy"))
    set_repository(repository)
    async with _client() as client:
        _as(OWNER)  # no legacy config: no claim
        assert (await client.get("/api/research")).json() == []
        assert (await client.get("/api/research/legacy")).status_code == 404


@pytest.mark.asyncio
async def test_update_never_changes_the_owner():
    repository = InMemorySessionRepository()
    await repository.create(_session("s", owner=OWNER.uid))
    tampered = (await repository.get("s")).model_copy(update={"owner_uid": "x"})
    await repository.update(tampered)
    assert (await repository.get("s")).owner_uid == OWNER.uid


# --------------------------------------------------------------- legacy claim


def test_only_the_configured_verified_google_account_is_eligible(legacy_config):
    assert eligible(OWNER)
    assert not eligible(STRANGER)
    assert not eligible(AuthUser("u", "me@gmail.com", True, "password"))
    assert not eligible(AuthUser("u", "me@gmail.com", False, "google.com"))


def test_nobody_is_eligible_without_configuration(monkeypatch):
    monkeypatch.setattr(settings, "legacy_owner_email", "me@gmail.com")
    monkeypatch.setattr(settings, "legacy_claim_before", None)
    assert not eligible(OWNER)


async def _legacy_repository():
    repository = InMemorySessionRepository()
    await repository.create(_session("old-1"))
    await repository.create(_session("old-2"))
    await repository.create(_session("someone-else", owner="other-uid"))
    await repository.create(
        _session("after-cutoff", created=CUTOFF + timedelta(minutes=1))
    )
    return repository


@pytest.mark.asyncio
async def test_claim_moves_only_unowned_sessions_from_before_the_cutoff():
    repository = await _legacy_repository()
    before = {sid: (await repository.get(sid)) for sid in ("old-1", "old-2")}
    result = await repository.claim_legacy(OWNER.uid, CUTOFF)
    assert result.status == "claimed"
    assert sorted(result.session_ids) == ["old-1", "old-2"]
    for sid, original in before.items():
        claimed = await repository.get(sid)
        assert claimed.owner_uid == OWNER.uid
        # Contents and timestamps are untouched; only the owner was added.
        assert claimed.model_dump(exclude={"owner_uid"}) == original.model_dump(
            exclude={"owner_uid"}
        )
    assert (await repository.get("someone-else")).owner_uid == "other-uid"
    assert (await repository.get("after-cutoff")).owner_uid is None


@pytest.mark.asyncio
async def test_claim_is_idempotent_and_never_reassigned():
    repository = await _legacy_repository()
    await repository.claim_legacy(OWNER.uid, CUTOFF)
    snapshot = {sid: await repository.get(sid) for sid in ("old-1", "old-2")}
    again = await repository.claim_legacy(OWNER.uid, CUTOFF)
    assert again.status == "already_claimed"
    other = await repository.claim_legacy(STRANGER.uid, CUTOFF)
    assert other.status == "owned_by_another_account" and other.session_ids == []
    for sid, session in snapshot.items():
        assert await repository.get(sid) == session


@pytest.mark.asyncio
async def test_claim_finishes_the_pinned_set_after_a_partial_failure():
    repository = await _legacy_repository()
    # A previous attempt pinned the set and claimed one session, then failed.
    repository._legacy_claim = {
        "uid": OWNER.uid,
        "status": "started",
        "session_ids": ["old-1", "old-2"],
    }
    repository._sessions["old-1"] = repository._sessions["old-1"].model_copy(
        update={"owner_uid": OWNER.uid}
    )
    result = await repository.claim_legacy(OWNER.uid, CUTOFF)
    assert result.status == "claimed"
    assert (await repository.get("old-2")).owner_uid == OWNER.uid
    assert (await repository.get("after-cutoff")).owner_uid is None


@pytest.mark.asyncio
async def test_sign_in_by_the_owner_claims_and_lists_legacy_sessions(legacy_config):
    repository = await _legacy_repository()
    set_repository(repository)
    async with _client() as client:
        _as(STRANGER)  # signs in first: claims nothing, sees nothing
        assert (await client.get("/api/research")).json() == []
        _as(OWNER)
        listed = (await client.get("/api/research")).json()
        assert sorted(s["session_id"] for s in listed) == ["old-1", "old-2"]
        assert (await client.get("/api/research/old-1")).status_code == 200
        _as(STRANGER)
        assert (await client.get("/api/research")).json() == []
        assert (await client.get("/api/research/old-1")).status_code == 404


@pytest.mark.asyncio
async def test_claim_service_runs_once_per_process(legacy_config):
    repository = await _legacy_repository()
    calls = []
    original = repository.claim_legacy

    async def counting(uid, before):
        calls.append(uid)
        return await original(uid, before)

    repository.claim_legacy = counting
    await claim_legacy_sessions(repository, OWNER)
    await claim_legacy_sessions(repository, OWNER)
    assert calls == [OWNER.uid]


# ------------------------------------------------------- vector rehydration


class CountingEmbeddings:
    dimensions = 2

    def __init__(self):
        self.documents = 0

    def embed_documents(self, chunks):
        self.documents += len(chunks)
        return [[1.0, 0.0] for _ in chunks]

    def embed_query(self, query):
        return [1.0, 0.0]


def _chunk(run_id, n):
    return EvidenceChunk(
        evidence_id=f"e{n}",
        source_id="s1",
        source_url="https://example.com",
        source_title="Example",
        chunk_index=n,
        run_id=run_id,
        text="Saved evidence passage long enough to be a valid chunk.",
    )


def test_missing_vectors_are_rebuilt_from_saved_evidence_once():
    embeddings = CountingEmbeddings()
    index = InMemoryEvidenceIndex(embeddings)
    session = _session(
        "s1", owner=OWNER.uid, evidence=[_chunk("s1", 0), _chunk("s1", 1)]
    )
    ensure_session_indexed(index, session)
    assert embeddings.documents == 2
    assert {c.evidence_id for c in index.query("q", "s1")} == {"e0", "e1"}
    ensure_session_indexed(index, session)  # already indexed: no re-embedding
    assert embeddings.documents == 2
    assert index.query("q", "another-run") == []


def test_sessions_without_evidence_are_left_alone():
    embeddings = CountingEmbeddings()
    ensure_session_indexed(InMemoryEvidenceIndex(embeddings), _session("empty"))
    assert embeddings.documents == 0
