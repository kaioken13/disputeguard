import asyncio
import json
import re
import time
from typing import Any

from litellm import acompletion

from src.config import settings
from src.schemas import (
    AgentState,
    CustomerDisputeInput,
    DisputeResolution,
    DisputeResponseWithTrace,
    ToolTrace,
)
from src.tools import TOOL_REGISTRY, TOOL_SCHEMAS


SYSTEM_PROMPT = """You are DisputeGuard, an autonomous AI dispute resolution agent.

WORKFLOW MANDATE:
1. Before deciding, ALWAYS call `get_order_details` using the provided `order_id` to verify delivery status, delay minutes, items, total amount, and the customer's dispute rate.
2. Call `search_policy` to verify the exact platform rule for the reported issue.
3. Only after receiving the tool outputs, respond ONLY with a valid JSON object matching this exact schema (no markdown, no extra text):

{
  "decision": "REFUND" | "VOUCHER" | "REQUEST_INFO" | "ESCALATE",
  "refund_amount": 0.0,
  "voucher_amount": 0.0,
  "customer_response": "Empathetic, direct, and professional response in Portuguese",
  "internal_reasoning": "Technical justification citing order metrics, delay, dispute rate, and policy",
  "confidence_score": 0.95
}

Decision Rules:
- ESCALATE: Missing entire order without proof, high customer dispute rate (>0.30), suspected fraud, GPS/delivery mismatch, tampered packaging/wrong dish, or repeat aggressive complaints requiring human audit.
- REFUND: Severe delay (>45m) or order cancelled by restaurant. Set refund_amount to total_amount.
- VOUCHER: Single missing secondary item (e.g., drink) or minor sauce spill. Set voucher_amount to the affected item's price (or 10.0).
- REQUEST_INFO: Negligible delay (<5m within tolerance) or vague complaint lacking details on a delivered order.
"""


def _extract_json(raw_content: str) -> str:
    cleaned = raw_content.strip()
    # Remove blocos <think> caso o modelo raciocine antes do JSON
    cleaned = re.sub(r"<think>.*?</think>", "", cleaned, flags=re.DOTALL).strip()
    json_match = re.search(r"\{.*\}", cleaned, re.DOTALL)
    return json_match.group(0) if json_match else cleaned


async def run_dispute_agent(
    input_data: CustomerDisputeInput,
    model: str | None = None,
    max_steps: int = 5,
) -> DisputeResponseWithTrace:
    target_model = model or settings.LLM_MODEL

    state = AgentState(
        dispute_input=input_data,
        max_steps=max_steps,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    f"Order ID: {input_data.order_id}\n"
                    f"Customer ID: {input_data.customer_id}\n"
                    f"Dispute: {input_data.dispute_text}\n\n"
                    "Investigate the order and applicable policy using your tools, then output the final JSON resolution."
                ),
            },
        ],
    )

    while state.step_count < state.max_steps:
        state.step_count += 1

        response = await acompletion(
            model=target_model,
            api_key=settings.GROQ_API_KEY or None,
            messages=state.messages,
            tools=TOOL_SCHEMAS,
            tool_choice="auto",
            temperature=0.0,
        )

        assistant_msg = response.choices[0].message
        tool_calls = getattr(assistant_msg, "tool_calls", None)

        # Caso 1: O modelo decidiu chamar ferramentas -> executa e continua o loop
        if tool_calls:
            state.messages.append(assistant_msg.model_dump(exclude_none=True))

            for tc in tool_calls:
                fn_name: str = tc.function.name
                raw_args: str = tc.function.arguments or "{}"
                t0 = time.perf_counter()

                try:
                    parsed_args: dict[str, Any] = json.loads(raw_args)
                    tool_fn = TOOL_REGISTRY.get(fn_name)
                    if tool_fn is None:
                        tool_output = json.dumps(
                            {"error": f"Ferramenta '{fn_name}' não registrada."}
                        )
                    else:
                        tool_output = tool_fn(**parsed_args)
                except Exception as exc:
                    parsed_args = {"raw": raw_args}
                    tool_output = json.dumps(
                        {"error": f"Falha ao executar {fn_name}: {exc}"}
                    )

                latency_ms = (time.perf_counter() - t0) * 1000
                state.tool_traces.append(
                    ToolTrace(
                        step=state.step_count,
                        tool_name=fn_name,
                        arguments=parsed_args,
                        output=tool_output,
                        latency_ms=round(latency_ms, 2),
                    )
                )

                state.messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "name": fn_name,
                        "content": tool_output,
                    }
                )
            continue

        # Caso 2: Sem tool_calls -> resposta final estruturada
        raw_content = assistant_msg.content or ""
        json_payload = _extract_json(raw_content)
        resolution = DisputeResolution.model_validate_json(json_payload)

        return DisputeResponseWithTrace(
            resolution=resolution,
            steps_taken=state.step_count,
            tools_called=[t.tool_name for t in state.tool_traces],
            traces=state.tool_traces,
        )

    raise RuntimeError(
        f"Agente excedeu o limite máximo de {state.max_steps} passos sem concluir."
    )


def resolve_dispute(input_data: CustomerDisputeInput) -> DisputeResolution:
    """Wrapper síncrono de compatibilidade retornando apenas o veredito final."""
    result = asyncio.run(run_dispute_agent(input_data))
    return result.resolution
