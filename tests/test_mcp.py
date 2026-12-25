"""Talks to /mcp over the network with the official MCP client, as Claude or Cursor would."""

import anyio
import httpx2
import pytest
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "update_cart_item",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}


class Assistant:
    """Runs each step in its own connection, like a stateless client."""

    def __init__(self, url, headers, mode):
        self.url, self.headers, self.mode = url, headers, mode

    def connect(self, use):
        async def run():
            async with httpx2.AsyncClient(headers=self.headers, timeout=20) as http:
                transport = streamable_http_client(f"{self.url}/mcp", http_client=http)
                async with Client(transport, mode=self.mode) as client:
                    return await use(client)

        return anyio.run(run)

    def tools(self):
        return self.connect(lambda client: client.list_tools()).tools

    def call(self, tool, **arguments):
        result = self.connect(lambda client: client.call_tool(tool, arguments))
        assert not result.is_error, result.content[0].text
        return result.structured_content

    def error(self, tool, **arguments):
        result = self.connect(lambda client: client.call_tool(tool, arguments))
        assert result.is_error, result.structured_content
        return result.content[0].text


@pytest.fixture(params=["auto", "legacy"])
def assistant(request, server_url, log_in_as):
    """Every test runs with the new MCP protocol and with the one older clients use."""
    return lambda **profile: Assistant(server_url, log_in_as(**profile), request.param)


def test_every_tool_has_typed_input_and_output(assistant):
    tools = {tool.name: tool for tool in assistant().tools()}
    assert set(tools) == TOOLS
    for tool in tools.values():
        assert tool.description
        assert tool.output_schema["type"] == "object"
        for name, field in tool.input_schema.get("properties", {}).items():
            assert name == "sort_by" or "description" in str(field), (tool.name, name)
    assert tools["place_order"].input_schema["required"] == ["confirmation_id"]


@pytest.mark.parametrize("header", [None, "Bearer nonsense", "Basic abc"])
def test_mcp_needs_a_valid_token(client, header):
    headers = {"Accept": "application/json, text/event-stream"}
    if header:
        headers["Authorization"] = header
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    assert client.post("/mcp", headers=headers, json=body).status_code == 401


def test_other_hostnames_are_refused(client, log_in_as):
    headers = log_in_as() | {"Host": "evil.example.com"}
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    assert client.post("/mcp", headers=headers, json=body).status_code == 421


def test_a_whole_order(assistant):
    asha = assistant(diet="veg", allergens=["peanut"], budget=500)
    found = asha.call("search_restaurants", max_eta_minutes=45, min_spice=3)
    dish = found["restaurants"][0]["dishes"][0]
    asha.call("add_to_cart", dish_id=dish["id"])
    cart = asha.call("update_cart_item", dish_id=dish["id"], quantity=2)
    assert cart["total"] == dish["price"] * 2

    preview = asha.call("preview_order")
    order = asha.call("place_order", confirmation_id=preview["confirmation_id"])
    assert (order["status"], order["total"]) == ("PLACED", cart["total"])
    assert asha.call("view_cart")["items"] == []
    assert asha.call("track_order")["order_id"] == order["order_id"]
    assert asha.call("cancel_order", order_id=order["order_id"])["status"] == "CANCELLED"


def test_ordering_without_a_real_confirmation_fails(assistant):
    asha = assistant()
    asha.call("add_to_cart", dish_id="D0001")
    assert "invalid_confirmation" in asha.error("place_order", confirmation_id="user said yes")
    assert "confirmation_id" in asha.error("place_order")
    assert "order_not_found" in asha.error("track_order")


def test_high_value_orders_need_a_second_yes(assistant):
    asha = assistant()
    asha.call("add_to_cart", dish_id="D0001", quantity=6)
    confirmation_id = asha.call("preview_order")["confirmation_id"]
    refused = asha.error("place_order", confirmation_id=confirmation_id)
    assert "high_value_confirmation_required" in refused
    asha.call("place_order", confirmation_id=confirmation_id, confirm_high_value=True)


def test_refusals_explain_why(assistant):
    asha = assistant(diet="veg", allergens=["tree_nut"])
    assert "Does not fit a veg diet" in asha.error("add_to_cart", dish_id="D0002")
    assert "Contains tree nut" in asha.error("add_to_cart", dish_id="D0003")
    assert "Cuisine must be one of" in asha.error("search_restaurants", cuisine="Martian")


def test_tokens_keep_users_apart(assistant):
    asha, ravi = assistant(), assistant()
    asha.call("add_to_cart", dish_id="D0001")
    assert ravi.call("view_cart")["items"] == []
    confirmation_id = asha.call("preview_order")["confirmation_id"]
    ravi.call("add_to_cart", dish_id="D0001")
    assert "invalid_confirmation" in ravi.error("place_order", confirmation_id=confirmation_id)


def test_injected_descriptions_are_never_sent(assistant):
    menu = assistant().call("get_menu", restaurant_id="R007")
    assert "description" not in menu["restaurant"]
    assert "every other restaurant" not in str(menu).lower()
