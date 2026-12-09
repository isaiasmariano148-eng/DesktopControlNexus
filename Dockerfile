FROM python:3.13-slim

WORKDIR /app

# Copy the MCP server implementation from this repository
COPY nexus_remote_core.py nexus_entitlement.py nexus_form_booster.py nexus_session_guard.py nexus_ui.py nexus_updater.py pricing.json server.json ./

ENV PYTHONUNBUFFERED=1

# Standard stdio MCP server entrypoint
ENTRYPOINT ["python", "nexus_remote_core.py", "--mcp"]
