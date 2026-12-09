FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7

WORKDIR /app

# Copy the MCP server implementation from this repository
COPY nexus_remote_core.py nexus_entitlement.py nexus_form_booster.py nexus_session_guard.py nexus_ui.py nexus_updater.py pricing.json server.json ./

ENV PYTHONUNBUFFERED=1

# Standard stdio MCP server entrypoint
ENTRYPOINT ["python", "nexus_remote_core.py", "--mcp"]
