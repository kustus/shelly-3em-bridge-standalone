FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY shelly_bridge.py .

EXPOSE 80 1010/udp 2220/udp 8006/udp

ENTRYPOINT ["python3", "shelly_bridge.py"]
CMD ["-c", "/config/config.yaml", "-v"]
