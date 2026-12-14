FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    CASEBOOK_BIND_HOST=0.0.0.0 \
    CASEBOOK_LEAN=/opt/lean/bin/lean \
    CASEBOOK_LEAN_CACHE=/opt/casebook-lean-cache \
    HOME=/data \
    PATH="/opt/lean/bin:${PATH}"

RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl zstd tar gcc libc6-dev \
    && rm -rf /var/lib/apt/lists/*

# Install pinned Lean 4.36.0 toolchain (matches proofs/lean-toolchain)
RUN mkdir -p /opt/lean \
    && curl -fsSL https://github.com/leanprover/lean4/releases/download/v4.36.0/lean-4.36.0-linux.tar.zst \
      | tar --zstd -xf - --strip-components=1 -C /opt/lean \
    && /opt/lean/bin/lean --version

WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY proofs /app/proofs
COPY scripts /app/scripts

# Pre-compile the native Lean 4 verifier binary into /opt/casebook-lean-cache so live proofs run in milliseconds
RUN mkdir -p /opt/casebook-lean-cache /data/.casebook \
    && python -c "import sys; sys.path.insert(0, 'scripts'); from verification import check_claims; r = check_claims([{'kind': 'sum', 'terms': [2, 3], 'value': 5}]); assert r[0]['status'] == 'verified', r; print('Lean 4 pre-compiled:', r[0])"

COPY model /app/model
COPY web /app/web

EXPOSE 8787

CMD ["python", "scripts/serve.py"]
