FROM python:3.12-slim

WORKDIR /workspace

COPY governance-sdk /workspace/governance-sdk
RUN pip install --no-cache-dir /workspace/governance-sdk

COPY governance-core/requirements.txt /workspace/governance-core/requirements.txt
RUN pip install --no-cache-dir -r /workspace/governance-core/requirements.txt

COPY governance-core /workspace/governance-core

WORKDIR /workspace/governance-core

ENV PYTHONPATH=/workspace/governance-core:/workspace/governance-sdk

CMD ["sh", "-c", "python -m uvicorn src.api.main:app --host 0.0.0.0 --port ${PORT:-8080}"]
