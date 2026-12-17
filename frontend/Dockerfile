FROM node:24-trixie-slim AS build

# Set the working directory in the container
WORKDIR /app

# Copy package.json and package-lock.json
COPY package*.json .npmrc ./
COPY vendor ./vendor

# Install project dependencies
RUN npm ci --ignore-scripts

# Copy the rest of the application code
COPY . .

# Build the Nuxt.js application
ARG LOCAL_INTAKE_CASES=0
RUN npm run build

FROM node:24-trixie-slim
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/* && \
    rm -rf /usr/local/lib/node_modules/npm /opt/yarn-* && \
    rm -f /usr/local/bin/npm /usr/local/bin/npx /usr/local/bin/yarn /usr/local/bin/yarnpkg
WORKDIR /app
ENV NODE_ENV=production
COPY --from=build --chown=node:node /app/.output ./.output
USER node
EXPOSE 3000

# Command to run the application
CMD ["node", ".output/server/index.mjs"]
