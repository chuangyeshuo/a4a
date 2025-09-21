# 多阶段构建
# 第一阶段：构建React应用
FROM node:16-alpine as build

WORKDIR /app

# 复制package文件
COPY client/web/package*.json ./

# 安装依赖
RUN npm ci --only=production

# 复制源代码
COPY client/web/src ./src
COPY client/web/public ./public
COPY client/web/tsconfig.json ./

# 构建应用
RUN npm run build

# 第二阶段：使用nginx提供静态文件服务
FROM nginx:alpine

# 复制构建产物
COPY --from=build /app/build /usr/share/nginx/html

# 复制nginx配置
COPY docker/client-web/nginx.conf /etc/nginx/conf.d/default.conf

# 暴露端口
EXPOSE 80

# 健康检查
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD curl -f http://localhost/ || exit 1

# 启动nginx
CMD ["nginx", "-g", "daemon off;"]