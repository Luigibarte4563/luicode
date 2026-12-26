import pytest
from fastapi.testclient import TestClient

from tests.api.support import create_test_app


@pytest.mark.tier1
def test_admin_metrics_counts_proxy_requests_and_is_loopback_only() -> None:
    with TestClient(
        create_test_app(), base_url="http://127.0.0.1", client=("127.0.0.1", 50000)
    ) as client:
        assert client.get("/").status_code == 200
        response = client.get("/admin/api/metrics")
        assert response.status_code == 200
        assert 'luicode_proxy_requests_total{path="/"}' in response.text

    with TestClient(
        create_test_app(), base_url="http://example.test", client=("192.0.2.1", 50000)
    ) as client:
        assert client.get("/admin/api/metrics").status_code == 403
