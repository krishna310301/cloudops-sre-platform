FROM node:22-alpine@sha256:16e22a550f3863206a3f701448c45f7912c6896a62de43add43bb9c86130c3e2 AS deps

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY . .

FROM deps AS dev

EXPOSE 5173
CMD ["npm", "run", "dev"]

FROM deps AS build

ARG VITE_API_BASE_URL=/api
ENV VITE_API_BASE_URL=$VITE_API_BASE_URL
RUN npm run build

FROM nginx:stable-alpine@sha256:97d490c12ba55b4946b01546d1c3ed324e8d41ab1c9fcb2a616aa470620e5b46 AS production

COPY --from=build /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf
# The "backend" DNS name exists only inside the deployment network. Validate
# the production config with a temporary resolvable upstream, then restore the
# exact runtime config in the same layer.
RUN cp /etc/nginx/conf.d/default.conf /tmp/default.conf \
    && sed -i 's#http://backend:8000/#http://127.0.0.1:8000/#' /etc/nginx/conf.d/default.conf \
    && grep -Fq 'proxy_pass http://127.0.0.1:8000/;' /etc/nginx/conf.d/default.conf \
    && nginx -t \
    && mv /tmp/default.conf /etc/nginx/conf.d/default.conf

RUN sed -i '/^user /d; s#^pid .*#pid /tmp/nginx.pid;#' /etc/nginx/nginx.conf \
    && chown -R nginx:nginx /var/cache/nginx /var/run /etc/nginx/conf.d

USER nginx

EXPOSE 8080
CMD ["nginx", "-g", "daemon off;"]
