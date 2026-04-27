FROM python:3.12-slim

RUN useradd --create-home appuser

WORKDIR /home/appuser

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY uptime.py .
RUN chown -R appuser:appuser /home/appuser

USER appuser

ENTRYPOINT ["python", "uptime.py"]
