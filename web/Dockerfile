# node 24 ships npm 11, which is what generated package-lock.json. Under npm 10
# (node 20) `npm ci` rejects that lock with "Missing: esbuild@... from lock
# file" -- the two npm majors resolve optional dependencies differently.
FROM node:24-alpine AS builder

WORKDIR /app

COPY package*.json ./
RUN npm ci

COPY . .
RUN npm run build

FROM nginx:alpine

COPY --from=builder /app/dist /usr/share/nginx/html

COPY nginx.conf /etc/nginx/conf.d/default.conf

EXPOSE 80

CMD ["nginx", "-g", "daemon off;"]
