FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt requirements-semantic.txt requirements-llm.txt ./
ARG INSTALL_SEMANTIC=0
RUN pip install --no-cache-dir -r requirements.txt && if [ "$INSTALL_SEMANTIC" = 1 ]; then pip install --no-cache-dir -r requirements-semantic.txt; fi
COPY src ./src
COPY scripts ./scripts
COPY data/tickets_all.csv ./data/tickets_all.csv
ENV PYTHONUNBUFFERED=1
EXPOSE 8000
CMD ["uvicorn","src.api.main:app","--host","0.0.0.0","--port","8000"]
