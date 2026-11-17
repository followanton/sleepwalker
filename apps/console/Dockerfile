# syntax=docker/dockerfile:1

# Build stage: compiles the console into static files. The build has no
# VITE_* values, so one image works with any backend; the entrypoint writes
# the configuration when the container starts.
FROM node:22-alpine AS build
WORKDIR /app
ENV PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
RUN npm run build

# Runtime stage: nginx serves the static files as the unprivileged nginx user.
FROM nginx:stable-alpine
COPY docker/nginx.conf /etc/nginx/nginx.conf
COPY docker/security-headers.conf /etc/nginx/snippets/security-headers.conf
COPY docker/entrypoint.sh /usr/local/bin/sleepwalker-console-entrypoint
COPY --from=build /app/dist /usr/share/nginx/html
# index.html is rendered from a template at every start; only index.html and
# config.js are writable by the nginx user.
RUN chmod 0755 /usr/local/bin/sleepwalker-console-entrypoint \
 && mv /usr/share/nginx/html/index.html /usr/share/nginx/index.html.template \
 && touch /usr/share/nginx/html/index.html \
 && chown nginx:nginx /usr/share/nginx/html/index.html /usr/share/nginx/html/config.js \
 && mkdir -p /var/cache/nginx \
 && chown -R nginx:nginx /var/cache/nginx
USER nginx
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
  CMD wget -q -O /dev/null http://127.0.0.1:8080/healthz || exit 1
ENTRYPOINT ["/usr/local/bin/sleepwalker-console-entrypoint"]
CMD ["nginx", "-g", "daemon off;"]
