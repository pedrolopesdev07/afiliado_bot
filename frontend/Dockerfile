FROM node:22-alpine
WORKDIR /app
COPY package*.json ./
RUN npm ci
COPY . .
ARG API_ORIGIN
ARG NEXT_PUBLIC_API_URL=/api/v1
ENV API_ORIGIN=${API_ORIGIN} NEXT_PUBLIC_API_URL=${NEXT_PUBLIC_API_URL}
RUN npm run build
RUN mkdir -p .next/standalone/.next && cp -r .next/static .next/standalone/.next/static && cp -r public .next/standalone/public
ENV HOSTNAME=0.0.0.0
EXPOSE 3000
CMD ["node",".next/standalone/server.js"]
