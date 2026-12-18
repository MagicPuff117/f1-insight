FROM node:24-alpine AS ui
WORKDIR /src
COPY package*.json tsconfig.json ./
COPY apps/mobile/package.json apps/mobile/
RUN npm ci --no-audit --no-fund
COPY packages packages
COPY apps/web apps/web
RUN npm run build

FROM python:3.13-slim
WORKDIR /srv
COPY apps/backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY apps/backend apps/backend
COPY --from=ui /src/apps/web/dist apps/web/dist
RUN install -d -o 10001 -m 700 /srv/.state
USER 10001
CMD ["python", "-m", "uvicorn", "apps.backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
