FROM python:3.12-slim

WORKDIR /srv

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ app/
COPY db/ db/

# data/ is a mounted volume (see docker-compose.yml) -- the SQLite file lives
# there so it survives container rebuilds and is a plain file to back up.
RUN mkdir -p data

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
