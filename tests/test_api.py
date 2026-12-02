from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from src.main import app
from src.schemas import (
    DisputeResolution,
    DisputeResponseWithTrace,
    ToolTrace,
)


client = TestClient(app)


def test_resolve_dispute_endpoint_success() -> None:
    mock_resolution = DisputeResolution(
        decision="REFUND",
        refund_amount=56.0,
        voucher_amount=0.0,
        customer_response="Seu reembolso foi processado com sucesso devido ao atraso comprovado.",
        internal_reasoning="Atraso superior a 60 minutos confirmado pela telemetria do entregador.",
        confidence_score=0.98,
    )

    mock_agent_output = DisputeResponseWithTrace(
        resolution=mock_resolution,
        steps_taken=3,
        tools_called=["get_order_details", "search_policy"],
        traces=[
            ToolTrace(
                step=1,
                tool_name="get_order_details",
                arguments={"order_id": "ORD-98765"},
                output='{"order_id": "ORD-98765", "calculated_delay_minutes": 70}',
                latency_ms=1.2,
            )
        ],
    )

    payload = {
        "order_id": "ORD-98765",
        "customer_id": "CUST-1234",
        "dispute_text": "O entregador demorou mais de 70 minutos e a comida chegou totalmente fria.",
    }

    with patch(
        "src.main.run_dispute_agent", new_callable=AsyncMock
    ) as mock_agent:
        mock_agent.return_value = mock_agent_output
        response = client.post("/v1/disputes/resolve", json=payload)

    assert response.status_code == 200
    body = response.json()
    assert body["resolution"]["decision"] == "REFUND"
    assert body["resolution"]["confidence_score"] == 0.98
    assert body["steps_taken"] == 3
    assert body["tools_called"] == ["get_order_details", "search_policy"]
    mock_agent.assert_awaited_once()
