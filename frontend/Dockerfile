# ==============================================================================
# Frontend InvoiceFlow - build statique React + Vite servi par nginx
# ==============================================================================
# Deux étapes :
#   1. build  - TypeScript (tsc -b) puis bundle Vite dans /app/dist ;
#   2. runtime- nginx sert les fichiers statiques et gere le fallback SPA
#      (toutes les routes client renvoient index.html).
#
# L'URL de l'API est injectee a la construction via le build arg VITE_API_URL
# (le frontend appelle l'API directement depuis le navigateur).
# ==============================================================================

FROM node:20-alpine AS build

WORKDIR /app

# Couche de dependances (cachee tant que package*.json ne change pas)
COPY package.json package-lock.json ./
RUN npm ci

# Code source
COPY . .

ARG VITE_API_URL=http://localhost:8100
ENV VITE_API_URL=${VITE_API_URL}

RUN npm run build


FROM nginx:1.27-alpine AS runtime

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html

EXPOSE 80

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
    CMD wget --quiet --spider http://127.0.0.1/ || exit 1

CMD ["nginx", "-g", "daemon off;"]
