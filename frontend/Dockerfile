FROM node:22-alpine AS build

WORKDIR /app

# The recorder plugin is a file: dependency, so it must exist before npm install.
COPY package.json package-lock.json* ./
COPY plugins ./plugins
RUN npm install

COPY . .
RUN npm run build

FROM nginx:alpine
COPY --from=build /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf
EXPOSE 80
CMD ["nginx", "-g", "daemon off;"]
