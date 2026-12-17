FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json* ./
RUN npm ci || npm install
COPY . .
ARG NEXT_PUBLIC_FRAMESCOPE_API=http://localhost:8000
ENV NEXT_PUBLIC_FRAMESCOPE_API=$NEXT_PUBLIC_FRAMESCOPE_API
RUN npm run build

FROM node:22-alpine
WORKDIR /app
COPY --from=build /app/.next/standalone ./
COPY --from=build /app/.next/static ./.next/static
EXPOSE 3000
CMD ["node", "server.js"]
