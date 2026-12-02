# PLMS React frontend — one Dockerfile, two targets.
#   target dev  -> Vite dev server with hot reload (source bind-mounted by compose)
#   target prod -> static build served on port 3000 (put your server's nginx in front)

FROM node:20-alpine AS deps
WORKDIR /app
COPY package*.json ./
RUN npm ci

# ---- development ----
FROM deps AS dev
EXPOSE 5173
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0"]

# ---- production build ----
FROM deps AS build
COPY . .
ARG VITE_API_URL=/api
ENV VITE_API_URL=$VITE_API_URL
ARG VITE_GITLAB_PUBLIC_URL=
ENV VITE_GITLAB_PUBLIC_URL=$VITE_GITLAB_PUBLIC_URL
RUN npm run build

FROM node:20-alpine AS prod
RUN npm install -g serve@14.2.4
WORKDIR /srv
COPY --from=build /app/dist ./dist
EXPOSE 3000
# -s: single-page app fallback to index.html
CMD ["serve", "-s", "dist", "-l", "3000"]
