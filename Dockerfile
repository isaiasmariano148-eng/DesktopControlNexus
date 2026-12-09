FROM python:3.13-slim@sha256:5872094b4579137c547272191124f2354885f40249d4644d0c5749f6626a40b2

WORKDIR /app

COPY LICENSE desktop_control.py nexus_entitlement.py nexus_remote_core.py nexus_gui_control.py nexus_updater.py nexus_diagnostics.py nexus_ui.py pricing.json ./

ENV PYTHONUNBUFFERED=1

ENTRYPOINT ["python", "desktop_control.py", "--mcp"]
