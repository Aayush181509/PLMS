# Development image for the PLMS React frontend.
# Runs Vite's dev server with hot reload — code comes in via a volume mount
# in docker-compose, so edits on your machine show up instantly.

FROM node:20-alpine

WORKDIR /app

COPY package*.json ./
RUN npm install

EXPOSE 5173

# --host 0.0.0.0 is required so Vite is reachable from outside the container
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0"]
