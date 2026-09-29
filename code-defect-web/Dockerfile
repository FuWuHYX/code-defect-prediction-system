# Code Defect Web（Vue 3 静态构建 + Nginx 托管/反代）
# 基础镜像源可通过 --build-arg REGISTRY=<mirror>/library 覆盖
ARG REGISTRY=docker.io/library
FROM ${REGISTRY}/node:20-alpine AS build
WORKDIR /app

COPY package.json package-lock.json* ./
# 与本地开发一致：本机 npm 存在 peer 依赖解析 bug，需 legacy 模式
RUN npm install --legacy-peer-deps

COPY . .
RUN npm run build

FROM ${REGISTRY}/nginx:1.27-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html

EXPOSE 80
