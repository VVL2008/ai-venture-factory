FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PORT=8080 OPERATOR_DB_PATH=/data/operator.sqlite3
RUN useradd --system --uid 10001 --create-home --home-dir /app operator && mkdir -p /data && chown -R operator:operator /app /data
WORKDIR /app
COPY --chown=operator:operator telegram_bot.py /app/telegram_bot.py
USER operator
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=3)"
CMD ["python", "telegram_bot.py"]
