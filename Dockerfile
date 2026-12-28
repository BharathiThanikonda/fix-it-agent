FROM python:3.14-slim
WORKDIR /app

# Install packages first, so Docker can reuse this layer when only app.py changes
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py .

# 0.0.0.0 accepts requests from outside the container
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000"]
