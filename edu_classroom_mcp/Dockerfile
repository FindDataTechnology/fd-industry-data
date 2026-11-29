FROM python:3.12-slim

RUN pip install --no-cache-dir "fastmcp>=4.2.4,<5"

WORKDIR /app
COPY edu_assembly /app/edu_assembly
COPY edu_classroom_mcp /app/edu_classroom_mcp

ENV PYTHONUNBUFFERED=1 \
    EDU_CLASSROOM_PORT=8413

EXPOSE 8413
CMD ["python", "-m", "edu_classroom_mcp.server"]
