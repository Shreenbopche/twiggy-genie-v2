# Twiggy Genie Architecture

- **MCP Server (`/mcp`)**: Exposes 8 authenticated Streamable HTTP tools (`search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`).
- **Guardrails (`app/core/guardrails.py`)**: Enforces diet restrictions (`veg`, `jain`, `eggetarian`, `nonveg`), allergen blocking, open-restaurant validation, prompt-injection sanitization, single-use `confirmation_id`, and `> ₹2,000` high-value confirmation.
- **Order Lifecycle (`app/core/simulator.py`)**: Advances order status (`PLACED` -> `ACCEPTED` -> `PREPARING` -> `OUT_FOR_DELIVERY` -> `DELIVERED`) based on elapsed wall-clock time.
