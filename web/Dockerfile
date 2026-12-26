# Builds the web app, then serves it with Caddy, which also passes /api to the API container.
FROM node:26-slim AS build
WORKDIR /web
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
RUN npm run build

FROM caddy:2-alpine
# The original program file carries a network privilege that a container without privileges may not start.
# A plain copy has none, and port 8080 needs none.
RUN cp /usr/bin/caddy /usr/local/bin/caddy-plain
COPY Caddyfile bridge.Caddyfile /etc/caddy/
COPY --from=build /web/dist /srv
USER 10001
EXPOSE 8080
CMD ["caddy-plain", "run", "--config", "/etc/caddy/Caddyfile", "--adapter", "caddyfile"]
