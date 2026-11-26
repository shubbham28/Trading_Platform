# node 24 ships npm 11, which is what generated package-lock.json. Under npm 10
# (node 20) `npm ci` rejects that lock with "Missing: esbuild@... from lock
# file" -- the two npm majors resolve optional dependencies differently.
FROM node:24-alpine AS builder

WORKDIR /app

COPY package*.json ./
RUN npm ci

COPY . .
RUN npm run build

FROM node:24-alpine

WORKDIR /app

COPY package*.json ./
RUN npm ci --only=production

COPY --from=builder /app/dist ./dist

EXPOSE 3001

CMD ["node", "dist/index.js"]
