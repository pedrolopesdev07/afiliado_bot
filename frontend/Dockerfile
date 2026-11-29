FROM node:22-alpine
WORKDIR /app
COPY package*.json ./
RUN npm ci
COPY . .
ARG API_ORIGIN
ENV API_ORIGIN=${API_ORIGIN}
RUN npm run build
RUN mkdir -p .next/standalone/.next && cp -r .next/static .next/standalone/.next/static && cp -r public .next/standalone/public
ENV HOSTNAME=0.0.0.0
EXPOSE 3000
CMD ["node",".next/standalone/server.js"]
