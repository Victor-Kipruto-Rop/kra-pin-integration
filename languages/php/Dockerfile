FROM php:8.3-cli-alpine@sha256:b81219eb5ea552160b50778b391694647dd49b75436365358052e1cbb01359a6
# Fix upstream Alpine busybox vulnerabilities at build time; retain scan gate.
RUN apk add --no-cache 'busybox>=1.38.0-r12' 'busybox-binsh>=1.38.0-r12' 'ssl_client>=1.38.0-r12'
# Development-only server; production deployments should use PHP-FPM behind a hardened web server.
RUN apk add --no-cache curl-dev && docker-php-ext-install curl
WORKDIR /app
COPY . .
USER www-data
EXPOSE 8000
CMD ["php","-S","0.0.0.0:8000","-t","public"]
