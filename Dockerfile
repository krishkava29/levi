FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends poppler-utils && rm -rf /var/lib/apt/lists/*
COPY pyproject.toml README.md /src/
COPY levi /src/levi
RUN pip install --no-cache-dir --root-user-action=ignore /src && rm -rf /src \
 && useradd --uid 10001 --create-home levi && install -d -o levi -g levi -m 700 /data
USER levi
WORKDIR /data
ENV LEVI_HOME=/data PYTHONUNBUFFERED=1
VOLUME /data
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
  CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8765/healthz', timeout=4)"]
# LEVI_PUBLIC_URL must be set: Levi refuses to serve other computers without it
CMD ["levi", "serve", "--host", "0.0.0.0"]
