FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7

WORKDIR /app

COPY desktop_control.py nexus_remote_core.py nexus_entitlement.py nexus_gui_control.py nexus_diagnostics.py nexus_form_booster.py nexus_session_guard.py nexus_device_mesh.py nexus_oauth.py nexus_ui.py nexus_updater.py nexus_store.py pricing.json server.json ./

ENV PYTHONUNBUFFERED=1
ENV NEXUS_MCP_INTROSPECTION=1

ENTRYPOINT ["python", "nexus_remote_core.py", "--mcp"]
