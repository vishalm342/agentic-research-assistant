import pytest

from app.auth.firebase import AuthUser, current_user
from app.main import app
from app.services import legacy_claim

TEST_USER = AuthUser(
    uid="test-user",
    email="tester@example.com",
    email_verified=True,
    sign_in_provider="google.com",
)


@pytest.fixture(autouse=True)
def signed_in_user(request):
    """API tests act as TEST_USER unless marked ``real_auth``."""
    legacy_claim.reset()
    if request.node.get_closest_marker("real_auth"):
        yield None
        return
    app.dependency_overrides[current_user] = lambda: TEST_USER
    yield TEST_USER
    app.dependency_overrides.pop(current_user, None)


def pytest_configure(config):
    config.addinivalue_line("markers", "real_auth: use real token verification")
