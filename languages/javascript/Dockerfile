FROM node:24.24.0-alpine@sha256:deb5d6677935319519001805859a80efb24b45a7e9e291f574809f3b938eba6f
WORKDIR /app
COPY package.json package-lock.json ./
COPY src ./src
ENV NODE_ENV=production PORT=8000
USER node
EXPOSE 8000
CMD ["node","src/server.js"]
