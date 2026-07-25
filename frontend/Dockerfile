FROM node:22-alpine AS deps

WORKDIR /app

COPY package.json ./
RUN npm install

COPY . .

FROM deps AS dev

EXPOSE 5173
CMD ["npm", "run", "dev"]

FROM deps AS build

ARG VITE_API_BASE_URL=/api
ENV VITE_API_BASE_URL=$VITE_API_BASE_URL
RUN npm run build

FROM nginx:1.27-alpine AS production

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

EXPOSE 80
CMD ["nginx", "-g", "daemon off;"]
