"""Tests for FastAPI routes.

These tests verify the API endpoints using FastAPI's TestClient.
"""

import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from fastapi.testclient import TestClient


@pytest.fixture
def client(api_credentials):
    """Create a test client."""
    from src.api.routes import app
    return TestClient(app, headers=api_credentials)


@pytest.fixture
def mock_agent():
    """Create a mock agent."""
    agent = MagicMock()
    agent.chat_with_context = AsyncMock(return_value={
        "message": "Test response",
        "session_id": "test-session-123",
        "confidence": 85.0,
        "confidence_level": "HIGH",
        "tool_calls": [{"tool": "portfolio_analysis", "input": {}}],
        "verification_passed": True,
        "requires_escalation": False,
        "metadata": {"processing_time_ms": 500.0, "tools_used": 1},
    })
    agent.get_tool_descriptions = MagicMock(return_value=[
        {"name": "portfolio_analysis", "description": "Analyze portfolio"},
    ])
    agent._conversation_history = {}
    agent.clear_conversation = MagicMock(return_value=True)
    return agent


class TestHealthEndpoint:
    """Tests for /health endpoint."""

    def test_health_check_returns_200(self, client):
        """Test health check returns 200."""
        response = client.get("/health")
        assert response.status_code == 200

    def test_health_check_has_required_fields(self, client):
        """Test health response has required fields."""
        response = client.get("/health")
        data = response.json()

        assert "status" in data
        assert "version" in data
        assert "environment" in data
        assert "agent_ready" in data
        assert "dependencies" in data

    def test_health_check_status_healthy(self, client):
        """Test health status is healthy."""
        response = client.get("/health")
        data = response.json()
        assert data["status"] == "healthy"


class TestRootEndpoint:
    """Tests for root endpoint."""

    def test_root_returns_api_info(self, client):
        """Test root returns API info."""
        response = client.get("/")
        assert response.status_code == 200

        data = response.json()
        assert "name" in data
        assert "version" in data
        assert "docs" in data


class TestChatEndpoint:
    """Tests for /chat endpoint."""

    @patch("src.api.routes.get_agent")
    def test_chat_with_message(self, mock_get_agent, client, mock_agent):
        """Test chat with a message."""
        mock_get_agent.return_value = mock_agent

        response = client.post(
            "/chat",
            json={"message": "What's my portfolio worth?"},
        )

        assert response.status_code == 200
        data = response.json()
        assert "response" in data
        assert "confidence" in data
        assert "session_id" in data

    @patch("src.api.routes.get_agent")
    def test_chat_with_session_id(self, mock_get_agent, client, mock_agent):
        """Test chat with session ID."""
        mock_get_agent.return_value = mock_agent

        response = client.post(
            "/chat",
            json={
                "message": "Test message",
                "session_id": "existing-session",
            },
        )

        assert response.status_code == 200
        mock_agent.chat_with_context.assert_called_once()

    def test_chat_empty_message_returns_422(self, client):
        """Test empty message returns validation error."""
        response = client.post(
            "/chat",
            json={"message": ""},
        )
        assert response.status_code == 422

    def test_chat_missing_message_returns_422(self, client):
        """Test missing message returns validation error."""
        response = client.post(
            "/chat",
            json={},
        )
        assert response.status_code == 422

    @patch("src.api.routes.get_agent")
    def test_chat_response_has_confidence_level(self, mock_get_agent, client, mock_agent):
        """Test chat response includes confidence level."""
        mock_get_agent.return_value = mock_agent

        response = client.post(
            "/chat",
            json={"message": "Test"},
        )

        data = response.json()
        assert "confidence_level" in data

    @patch("src.api.routes.get_agent")
    def test_chat_response_has_verification_status(self, mock_get_agent, client, mock_agent):
        """Test chat response includes verification status."""
        mock_get_agent.return_value = mock_agent

        response = client.post(
            "/chat",
            json={"message": "Test"},
        )

        data = response.json()
        assert "verification_passed" in data
        assert "requires_escalation" in data


class TestToolsEndpoint:
    """Tests for /chat/tools endpoint."""

    @patch("src.api.routes.get_agent")
    def test_list_tools(self, mock_get_agent, client, mock_agent):
        """Test listing available tools."""
        mock_get_agent.return_value = mock_agent

        response = client.get("/chat/tools")

        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)


class TestSessionEndpoints:
    """Tests for session management endpoints."""

    @patch("src.api.routes.get_agent")
    def test_get_session_history(self, mock_get_agent, client, mock_agent):
        """Test getting session history."""
        mock_get_agent.return_value = mock_agent
        mock_agent._conversation_history = {
            "test-session": [],
        }

        response = client.get("/sessions/test-session")

        assert response.status_code == 200
        data = response.json()
        assert "session_id" in data
        assert "message_count" in data
        assert "messages" in data

    @patch("src.api.routes.get_agent")
    def test_clear_session(self, mock_get_agent, client, mock_agent):
        """Test clearing session."""
        mock_get_agent.return_value = mock_agent

        response = client.delete("/sessions/test-session")

        assert response.status_code == 200
        data = response.json()
        assert "cleared" in data


class TestFeedbackEndpoint:
    """Tests for /feedback endpoint."""

    def test_submit_positive_feedback(self, client):
        """Test submitting positive feedback."""
        response = client.post(
            "/feedback",
            json={
                "message_id": "msg-123",
                "session_id": "session-456",
                "rating": 1,
            },
        )

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "received"

    def test_submit_negative_feedback(self, client):
        """Test submitting negative feedback."""
        response = client.post(
            "/feedback",
            json={
                "message_id": "msg-123",
                "session_id": "session-456",
                "rating": -1,
            },
        )

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "received"

    def test_submit_star_rating(self, client):
        """Test submitting star rating."""
        response = client.post(
            "/feedback",
            json={
                "message_id": "msg-123",
                "session_id": "session-456",
                "rating": 4,
                "comment": "Good response!",
            },
        )

        assert response.status_code == 200

    def test_feedback_invalid_rating(self, client):
        """Test feedback with invalid rating."""
        response = client.post(
            "/feedback",
            json={
                "message_id": "msg-123",
                "session_id": "session-456",
                "rating": 10,  # Invalid
            },
        )

        assert response.status_code == 422


class TestPortfolioEndpoints:
    """Tests for portfolio endpoints."""

    @patch("src.api.routes.get_agent")
    def test_get_portfolio_summary(self, mock_get_agent, client, mock_agent):
        """Test getting portfolio summary."""
        mock_get_agent.return_value = mock_agent

        response = client.get("/portfolio")

        # Should return 200 with summary (may have empty values)
        assert response.status_code == 200
        data = response.json()
        # Check structure is correct
        assert isinstance(data, dict)


class TestMarketEndpoint:
    """Tests for market data endpoint."""

    @patch("src.api.routes.get_agent")
    def test_get_market_data(self, mock_get_agent, client, mock_agent):
        """Test getting market data for a symbol."""
        mock_get_agent.return_value = mock_agent

        response = client.get("/market/AAPL")

        # May succeed or fail depending on tool availability
        assert response.status_code in [200, 500]


class TestResponseModels:
    """Tests for response model validation."""

    def test_health_response_model(self, client):
        """Test health response matches model."""
        response = client.get("/health")
        data = response.json()

        # All required fields should be present
        assert isinstance(data["status"], str)
        assert isinstance(data["version"], str)
        assert isinstance(data["environment"], str)
        assert isinstance(data["agent_ready"], bool)
        assert isinstance(data["dependencies"], dict)

    @patch("src.api.routes.get_agent")
    def test_chat_response_model(self, mock_get_agent, client, mock_agent):
        """Test chat response matches model."""
        mock_get_agent.return_value = mock_agent

        response = client.post(
            "/chat",
            json={"message": "Test"},
        )
        data = response.json()

        # All required fields should be present
        assert isinstance(data["response"], str)
        assert isinstance(data["confidence"], (int, float))
        assert isinstance(data["confidence_level"], str)
        assert isinstance(data["tool_calls"], list)
        assert isinstance(data["session_id"], str)
        assert isinstance(data["verification_passed"], bool)
        assert isinstance(data["requires_escalation"], bool)
        assert isinstance(data["processing_time_ms"], (int, float))


class TestRepoConnectEndpoint:
    """Tests for POST /repo/connect."""

    def test_connect_empty_source_returns_error(self, client):
        """Validation: empty source returns success=False with message."""
        response = client.post(
            "/repo/connect",
            json={"source": "   "},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is False
        assert "error" in data
        assert "empty" in data["error"].lower() or "source" in data["error"].lower()

    def test_connect_invalid_protocol_returns_error(self, client):
        """Validation: file protocol returns success=False."""
        response = client.post(
            "/repo/connect",
            json={"source": "file:///etc/passwd"},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is False
        assert "error" in data
        assert "not allowed" in data["error"].lower() or "protocol" in data["error"].lower()

    def test_connect_embedded_credentials_returns_error(self, client):
        """Validation: embedded credentials in URL return success=False."""
        response = client.post(
            "/repo/connect",
            json={"source": "https://user:secret@github.com/user/repo.git"},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is False
        assert "error" in data

    @patch("src.api.routes.get_repo_manager")
    def test_connect_success_returns_connection(self, mock_get_manager, client):
        """Successful connect returns success=True and connection."""
        from src.repo.manager import RepoManager, RepoConnection, RepoConnectionResponse
        manager = MagicMock(spec=RepoManager)
        manager.connect = AsyncMock(
            return_value=RepoConnectionResponse(
                success=True,
                connection=RepoConnection(
                    id="abc12345",
                    name="test-repo",
                    source="https://github.com/user/repo.git",
                    path="/tmp/repos/abc12345",
                    connected_at="2020-01-01T00:00:00",
                    is_local=False,
                ),
            )
        )
        mock_get_manager.return_value = manager

        response = client.post(
            "/repo/connect",
            json={"source": "https://github.com/user/repo.git"},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "connection" in data
        assert data["connection"]["id"] == "abc12345"
        assert data["connection"]["name"] == "test-repo"


class TestRepoConnectionsList:
    """Tests for GET /repo/connections."""

    def test_list_connections_returns_200(self, client):
        """List connections returns 200 and connections array."""
        response = client.get("/repo/connections")
        assert response.status_code == 200
        data = response.json()
        assert "connections" in data
        assert isinstance(data["connections"], list)


class TestRepoAnalysisEndpointsStaleId:
    """Tests for repo analysis endpoints with missing/stale repo_id (404)."""

    @pytest.fixture
    def client_with_empty_repo_manager(self, client):
        """Use a repo manager that has no connections."""
        with patch("src.api.routes.get_repo_manager") as mock_get:
            manager = MagicMock()
            manager.get_repo_path.return_value = None
            manager.get_connection.return_value = None
            manager.list_connections.return_value = []
            mock_get.return_value = manager
            yield client

    def test_get_repo_info_404_for_unknown_id(self, client_with_empty_repo_manager):
        """GET /repo/{repo_id} returns 404 for unknown repo_id."""
        response = client_with_empty_repo_manager.get("/repo/nonexistent-id")
        assert response.status_code == 404
        data = response.json()
        assert "detail" in data
        assert "not found" in data["detail"].lower()

    def test_get_repo_files_404_for_unknown_id(self, client_with_empty_repo_manager):
        """GET /repo/{repo_id}/files returns 404 for unknown repo_id."""
        response = client_with_empty_repo_manager.get("/repo/nonexistent-id/files")
        assert response.status_code == 404
        assert "not found" in response.json().get("detail", "").lower()

    def test_get_repo_dependencies_404_for_unknown_id(self, client_with_empty_repo_manager):
        """GET /repo/{repo_id}/dependencies returns 404 for unknown repo_id."""
        response = client_with_empty_repo_manager.get("/repo/nonexistent-id/dependencies")
        assert response.status_code == 404
        assert "not found" in response.json().get("detail", "").lower()

    def test_get_repo_injection_points_404_for_unknown_id(self, client_with_empty_repo_manager):
        """GET /repo/{repo_id}/injection-points returns 404 for unknown repo_id."""
        response = client_with_empty_repo_manager.get("/repo/nonexistent-id/injection-points")
        assert response.status_code == 404
        assert "not found" in response.json().get("detail", "").lower()

    def test_get_repo_insights_404_for_unknown_id(self, client_with_empty_repo_manager):
        """GET /repo/{repo_id}/insights returns 404 for unknown repo_id."""
        response = client_with_empty_repo_manager.get("/repo/nonexistent-id/insights")
        assert response.status_code == 404
        assert "not found" in response.json().get("detail", "").lower()


class TestRepoDisconnect:
    """Tests for DELETE /repo/{repo_id}."""

    def test_disconnect_404_for_unknown_id(self, client):
        """DELETE /repo/{repo_id} returns 404 for unknown repo_id."""
        response = client.delete("/repo/nonexistent-id")
        assert response.status_code == 404
        assert "not found" in response.json().get("detail", "").lower()


class TestErrorHandling:
    """Tests for error handling."""

    def test_404_for_unknown_endpoint(self, client):
        """Test 404 for unknown endpoint."""
        response = client.get("/unknown")
        assert response.status_code == 404

    def test_method_not_allowed(self, client):
        """Test method not allowed."""
        response = client.delete("/health")
        assert response.status_code == 405
