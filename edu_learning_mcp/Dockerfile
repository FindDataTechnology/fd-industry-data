FROM python:3.12-slim

RUN pip install --no-cache-dir "fastmcp>=4.2.4,<5"

WORKDIR /app
COPY edu_learning /app/edu_learning
COPY edu_learning_mcp /app/edu_learning_mcp

ENV PYTHONUNBUFFERED=1 \
    EDU_LEARNING_PORT=8414 \
    EDU_LEARNING_DATA=/data/edu_learning

RUN mkdir -p /data/edu_learning
VOLUME ["/data/edu_learning"]

EXPOSE 8414
CMD ["python", "-m", "edu_learning_mcp.server"]