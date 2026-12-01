FROM node:20-slim AS frontend-build
WORKDIR /app/frontend
COPY frontend/package*.json ./
COPY frontend/index.html frontend/*.config.js ./
COPY frontend/src/ ./src/
RUN npm install && npm run build

FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY server.py main.py ./
COPY src/ ./src/
COPY samples/ ./samples/
COPY web/ ./web/
COPY --from=frontend-build /app/frontend/dist ./frontend/dist

ENV PORT=7860
EXPOSE 7860
CMD ["python", "server.py"]
