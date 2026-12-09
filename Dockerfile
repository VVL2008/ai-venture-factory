FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PORT=8080 OPERATOR_DB_PATH=/data/operator.sqlite3
WORKDIR /app
COPY operator/telegram_bot.py /app/telegram_bot.py
EXPOSE 8080
CMD ["python", "telegram_bot.py"]
