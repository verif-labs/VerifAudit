ARG PYTHON_VERSION=3.15
FROM python:${PYTHON_VERSION}-slim
WORKDIR /app
LABEL org.opencontainers.image.source="https://github.com/verif-labs/VerifAudit"
COPY pyproject.toml README.md LICENSE ./
COPY verifaudit ./verifaudit
RUN pip install --no-cache-dir '.[web]'
USER 10001:10001
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
EXPOSE 8003
CMD ["verifaudit-web", "--host", "0.0.0.0", "--port", "8003"]
