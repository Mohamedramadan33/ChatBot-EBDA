FROM python:3.11-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DATA_DIR=/data

COPY requirements-demo.txt ./
RUN pip install --no-cache-dir -r requirements-demo.txt

COPY . .

EXPOSE 8000
CMD ["python", "-m", "uvicorn", "python_backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
