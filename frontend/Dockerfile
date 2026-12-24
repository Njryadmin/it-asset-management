# Build stage
FROM node:20-alpine AS builder

WORKDIR /app

# The lock file is committed, so installs are reproducible and fail loudly when
# package.json and package-lock.json disagree.
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

COPY . .
RUN npm run build

# Production stage
FROM nginx:alpine

# perl is used by the entrypoint to resolve {{#VAR}} conditional blocks
RUN apk add --no-cache perl

COPY --from=builder /app/dist /usr/share/nginx/html

COPY docker/nginx.conf /etc/nginx/nginx.conf.template
COPY docker/docker-entrypoint.sh /docker-entrypoint.sh

# Hosts that check files out without permission bits (fnOS btrfs) would leave
# the entrypoint unreadable and the static files unservable by nginx workers.
RUN chmod -R a+rX /usr/share/nginx/html /etc/nginx/nginx.conf.template && \
    chmod 0755 /docker-entrypoint.sh

EXPOSE 80 443

ENTRYPOINT ["/docker-entrypoint.sh"]
CMD ["nginx", "-g", "daemon off;"]
