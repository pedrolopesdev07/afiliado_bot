FROM node:22-bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY package*.json ./
RUN npm ci --omit=dev
COPY *.mjs ./
RUN mkdir -p /data && chown node:node /data
USER node
ENV WHATSAPP_SESSION_PATH=/data
EXPOSE 3100
CMD ["node", "server.mjs"]
