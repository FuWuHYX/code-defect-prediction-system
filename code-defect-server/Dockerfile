# Code Defect Server（Spring Boot 3 / Java 17）
# 多阶段构建：Maven 编译打包 → JRE 精简运行
# 基础镜像源可通过 --build-arg REGISTRY=<mirror>/library 覆盖
ARG REGISTRY=docker.io/library
FROM ${REGISTRY}/maven:3.9-eclipse-temurin-17 AS build
WORKDIR /build

# 先拷 pom 利用 Docker 层缓存预热依赖
COPY pom.xml .
RUN mvn -q -B dependency:go-offline

COPY src ./src
RUN mvn -q -B clean package -DskipTests

FROM ${REGISTRY}/eclipse-temurin:17-jre
WORKDIR /app

COPY --from=build /build/target/*.jar /app/app.jar

EXPOSE 8080

ENTRYPOINT ["java", "-jar", "/app/app.jar"]
