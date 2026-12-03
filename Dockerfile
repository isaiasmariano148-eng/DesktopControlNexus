FROM python:3.13-slim

WORKDIR /app

COPY LICENSE desktop_control.py nexus_entitlement.py nexus_remote_core.py nexus_gui_control.py nexus_updater.py nexus_diagnostics.py nexus_ui.py pricing.json ./

ENV PYTHONUNBUFFERED=1

ENTRYPOINT ["python", "desktop_control.py", "--mcp"]
