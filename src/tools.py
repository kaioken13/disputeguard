import json
from collections.abc import Callable
from typing import Any, cast

import chromadb
from chromadb.utils import embedding_functions

from src.config import settings
from src.services.order_service import load_order_details


# 1. Base de Pedidos alinhada com o Benchmark (ORD-101 a ORD-110)
MOCK_ORDERS: dict[str, dict[str, Any]] = {
    "ORD-101": {
        "order_id": "ORD-101",
        "customer_id": "CUST-001",
        "restaurant_name": "Hamburgueria Brasa Burguer",
        "items": [
            {"name": "X-Bacon Smash", "price": 38.00, "quantity": 1},
            {"name": "Batata Rústica", "price": 18.00, "quantity": 1},
        ],
        "total_amount": 56.00,
        "delivery_status": "IN_TRANSIT",
        "promised_delivery_time_min": 35,
        "actual_delivery_time_min": 125,  # Atraso de 90 min (>45 min)
        "customer_dispute_rate_last_10": 0.10,
    },
    "ORD-102": {
        "order_id": "ORD-102",
        "customer_id": "CUST-099",
        "restaurant_name": "Sushi Express",
        "items": [{"name": "Combo Salmão 20 peças", "price": 89.00, "quantity": 1}],
        "total_amount": 89.00,
        "delivery_status": "DELIVERED",
        "promised_delivery_time_min": 40,
        "actual_delivery_time_min": 38,
        "customer_dispute_rate_last_10": 0.60,  # Alta taxa de disputa + foto/peso OK -> fraude
    },
    "ORD-103": {
        "order_id": "ORD-103",
        "customer_id": "CUST-023",
        "restaurant_name": "Cantina Bella Pasta",
        "items": [{"name": "Fettuccine Alfredo", "price": 48.00, "quantity": 1}],
        "total_amount": 48.00,
        "delivery_status": "DELIVERED",
        "promised_delivery_time_min": 40,
        "actual_delivery_time_min": 43,  # Atraso de 3 min (<5 min tolerância)
        "customer_dispute_rate_last_10": 0.00,
    },
    "ORD-104": {
        "order_id": "ORD-104",
        "customer_id": "CUST-044",
        "restaurant_name": "Pizzaria Forno a Lenha",
        "items": [
            {"name": "Pizza Calabresa Grande", "price": 62.00, "quantity": 1},
            {"name": "Refrigerante 2L", "price": 12.00, "quantity": 1},
        ],
        "total_amount": 74.00,
        "delivery_status": "DELIVERED",
        "promised_delivery_time_min": 45,
        "actual_delivery_time_min": 44,
        "customer_dispute_rate_last_10": 0.10,
    },
    "ORD-105": {
        "order_id": "ORD-105",
        "customer_id": "CUST-055",
        "restaurant_name": "Outback Grill",
        "items": [{"name": "Ribs on the Barbie", "price": 94.00, "quantity": 1}],
        "total_amount": 94.00,
        "delivery_status": "CANCELLED_BY_RESTAURANT",
        "promised_delivery_time_min": 50,
        "actual_delivery_time_min": 0,
        "customer_dispute_rate_last_10": 0.00,
    },
    "ORD-106": {
        "order_id": "ORD-106",
        "customer_id": "CUST-061",
        "restaurant_name": "Burger Artesanal",
        "items": [
            {"name": "Double Cheddar", "price": 42.00, "quantity": 1},
            {"name": "Molho Especial", "price": 5.00, "quantity": 1},
        ],
        "total_amount": 47.00,
        "delivery_status": "DELIVERED",
        "promised_delivery_time_min": 30,
        "actual_delivery_time_min": 31,
        "customer_dispute_rate_last_10": 0.10,
    },
    "ORD-107": {
        "order_id": "ORD-107",
        "customer_id": "CUST-072",
        "restaurant_name": "Poke House",
        "items": [{"name": "Poke Salmão", "price": 52.00, "quantity": 1}],
        "total_amount": 52.00,
        "delivery_status": "DELIVERED_GPS_MISMATCH",
        "promised_delivery_time_min": 35,
        "actual_delivery_time_min": 36,
        "customer_dispute_rate_last_10": 0.20,
    },
    "ORD-108": {
        "order_id": "ORD-108",
        "customer_id": "CUST-088",
        "restaurant_name": "Bistrô Paulista",
        "items": [{"name": "Risoto de Cogumelos", "price": 68.00, "quantity": 1}],
        "total_amount": 68.00,
        "delivery_status": "DELIVERED_TAMPERED_SEAL",
        "promised_delivery_time_min": 40,
        "actual_delivery_time_min": 41,
        "customer_dispute_rate_last_10": 0.10,
    },
    "ORD-109": {
        "order_id": "ORD-109",
        "customer_id": "CUST-094",
        "restaurant_name": "Taco Loco",
        "items": [{"name": "Combo Burrito", "price": 45.00, "quantity": 1}],
        "total_amount": 45.00,
        "delivery_status": "DELIVERED",
        "promised_delivery_time_min": 30,
        "actual_delivery_time_min": 32,
        "customer_dispute_rate_last_10": 0.50,  # Reincidência alta
    },
    "ORD-110": {
        "order_id": "ORD-110",
        "customer_id": "CUST-030",
        "restaurant_name": "Padaria Central",
        "items": [{"name": "Combo Café da Manhã", "price": 29.00, "quantity": 1}],
        "total_amount": 29.00,
        "delivery_status": "DELIVERED",
        "promised_delivery_time_min": 25,
        "actual_delivery_time_min": 24,
        "customer_dispute_rate_last_10": 0.00,
    },
}

# 2. Vector Store ChromaDB Único e Populado
DEFAULT_POLICIES = [
    "POL-01 (Atraso Severo e Cancelamento): Atrasos superiores a 45 minutos em relação ao tempo prometido ou pedidos cancelados pelo restaurante dão direito a REFUND (reembolso total imediato do valor do pedido).",
    "POL-02 (Tolerância de Entrega): Atrasos inferiores a 5 minutos estão dentro da margem operacional aceitável e não geram reembolso nem voucher; solicitar mais detalhes ou esclarecer ao cliente via REQUEST_INFO.",
    "POL-03 (Item Secundário Faltante ou Vazamento Leve): Quando apenas um item secundário (ex: bebida, molho, acompanhamento) está ausente ou há vazamento leve sem comprometer a refeição principal, conceder VOUCHER no valor do item afetado ou R$ 10,00.",
    "POL-04 (Fraude, Reincidência e Divergência de Entrega): Alegação de falta total de itens sem evidência, taxa de disputa do cliente acima de 30% (0.30), pedido marcado como entregue sem recebimento (divergência de GPS), violação de lacre/itens trocados ou pedido de supervisor exigem ESCALATE para auditoria humana.",
    "POL-05 (Reclamação Vaga): Quando o cliente envia reclamação genérica sem especificar o defeito ou item afetado e o pedido consta como entregue no prazo, utilizar REQUEST_INFO para pedir evidências e detalhes.",
]

chroma_client = chromadb.Client()
emb_fn = embedding_functions.DefaultEmbeddingFunction()
policy_collection = chroma_client.get_or_create_collection(
    name=settings.CHROMA_COLLECTION_NAME,
    embedding_function=cast(Any, emb_fn),
)

if policy_collection.count() == 0:
    policy_collection.add(
        ids=[f"policy-{i}" for i in range(1, len(DEFAULT_POLICIES) + 1)],
        documents=DEFAULT_POLICIES,
    )


# 3. Implementação das Ferramentas
def get_order_details(order_id: str) -> str:
    """Consulta os metadados operacionais do pedido e o histórico de disputas do cliente."""
    order = MOCK_ORDERS.get(order_id) or load_order_details(order_id)
    if not order:
        return json.dumps(
            {"error": f"Pedido {order_id} não encontrado na base operacional."},
            ensure_ascii=False,
        )

    delay = max(
        0,
        order.get("actual_delivery_time_min", 0)
        - order.get("promised_delivery_time_min", 0),
    )
    enriched = {**order, "calculated_delay_minutes": delay}
    return json.dumps(enriched, ensure_ascii=False)


def search_policy(query: str, n_results: int = 2) -> str:
    """Busca as cláusulas de política de reembolso, voucher e fraude mais relevantes."""
    results = policy_collection.query(query_texts=[query], n_results=n_results)
    docs = results.get("documents")
    matched = docs[0] if docs and len(docs) > 0 and docs[0] is not None else []
    return json.dumps({"matched_policies": matched}, ensure_ascii=False)


# 4. Definições OpenAI/LiteLLM Tool Calling + Registry
TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_order_details",
            "description": (
                "Consulta dados reais do pedido (status da entrega, tempo prometido vs real, "
                "itens comprados, valor total e taxa histórica de disputas do cliente). "
                "DEVE ser chamada antes de tomar qualquer decisão."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "order_id": {
                        "type": "string",
                        "description": "Identificador do pedido (ex: ORD-101)",
                    }
                },
                "required": ["order_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_policy",
            "description": (
                "Consulta a base vetorial de políticas da plataforma para validar regras de "
                "reembolso (REFUND), voucher compensatório (VOUCHER), tolerância (REQUEST_INFO) "
                "ou escalonamento para auditoria (ESCALATE)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Descrição curta do cenário da disputa para buscar a regra aplicável",
                    }
                },
                "required": ["query"],
            },
        },
    },
]

TOOL_REGISTRY: dict[str, Callable[..., str]] = {
    "get_order_details": get_order_details,
    "search_policy": search_policy,
}
