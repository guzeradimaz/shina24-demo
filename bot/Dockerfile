FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY shina_bot ./shina_bot
COPY prices.json .
ENV DB_PATH=/app/state/shina.db HTTP_HOST=0.0.0.0 HTTP_PORT=8815
RUN useradd -m bot && mkdir -p /app/state && chown bot /app/state
USER bot
EXPOSE 8815
CMD ["python", "-m", "shina_bot.main"]
