FROM python:3.12-slim AS uv
ARG TARGETARCH
RUN python - <<'PY'
import hashlib, io, json, os, urllib.request, zipfile
from pathlib import Path
expected = {
    'arm64': '9331dda0dc4990512c232f86e1d3a7b83c13f459777fcc2bd46030911b40eaaa',
    'amd64': '27211df9b277f440dea438a4e525ba40250fb721ad39b8927eefc2d91f9aea15',
}[os.environ['TARGETARCH']]
with urllib.request.urlopen('https://pypi.org/pypi/uv/0.12.1/json', timeout=30) as response:
    metadata = json.load(response)
url = next(x['url'] for x in metadata['urls'] if x['digests']['sha256']==expected)
with urllib.request.urlopen(url, timeout=90) as response:
    data = response.read()
if hashlib.sha256(data).hexdigest() != expected:
    raise ValueError("uv checksum mismatch")
with zipfile.ZipFile(io.BytesIO(data)) as wheel:
    Path('/uv').write_bytes(wheel.read(next(n for n in wheel.namelist() if n.endswith('/scripts/uv'))))
Path('/uv').chmod(0o755)
PY
FROM python:3.12-slim
COPY --from=uv /uv /bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY apps/backend/pyproject.toml apps/backend/
RUN uv sync --locked --package opspilot --no-dev --no-install-workspace --no-cache
COPY apps/backend/src/ apps/backend/src/
COPY evals/datasets/dev/orders.jsonl .
ENV PATH="/app/.venv/bin:$PATH" PYTHONPATH=/app/apps/backend/src PYTHONDONTWRITEBYTECODE=1
CMD ["python", "-m", "opspilot.demo"]
