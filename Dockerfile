FROM python:3.11-slim

WORKDIR /app

RUN pip install flask requests python-dotenv

CMD ["python3", "playlist_engine.py"]
