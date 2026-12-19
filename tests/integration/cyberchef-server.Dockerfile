# CyberChef-server for the integration tests, pinned to a known commit and CyberChef version.
# Upstream's install step pulls whatever CyberChef release is newest, which changes the API's behaviour under the tests.
#
#   docker build -f tests/integration/cyberchef-server.Dockerfile -t cyberchef-server tests/integration
#   docker run --rm -p 3000:3000 cyberchef-server
FROM node:18.20.4-alpine

ARG CYBERCHEF_SERVER_REF=f3c248fda1bbbc6b1495062a2f7202804ec4238c
ARG CYBERCHEF_VERSION=11.7.0

WORKDIR /CyberChef-server
RUN wget -qO- "https://github.com/gchq/CyberChef-server/archive/${CYBERCHEF_SERVER_REF}.tar.gz" \
        | tar xz --strip-components=1 \
    && npm install --ignore-scripts \
    && npm install "cyberchef@${CYBERCHEF_VERSION}" --no-save --ignore-scripts \
    && node postinstall.js \
    && npm cache clean --force

ENV NODE_ENV=production
EXPOSE 3000
CMD ["node", "index.mjs"]
