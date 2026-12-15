# syntax=docker/dockerfile:1.7
# The email service image (ECS Fargate, ARM64). Build from this folder, on any machine (x86 or ARM):
#   docker buildx build --platform linux/arm64 -t <ecr-repo>:<tag> --push .
#
# The build stage runs on the builder's own CPU ($BUILDPLATFORM): Java bytecode is the same everywhere.
# The runtime stage has no RUN step, so an x86 server can produce the ARM64 image without an emulator.
FROM --platform=$BUILDPLATFORM maven:3.9-eclipse-temurin-21 AS build
WORKDIR /src
COPY pom.xml .
COPY contract/pom.xml contract/
COPY service/pom.xml service/
COPY splitter-lambda/pom.xml splitter-lambda/
RUN mvn -B -q -pl service -am dependency:go-offline -DskipTests || true
COPY contract contract
COPY service service
RUN mvn -B -q -pl service -am package -DskipTests

FROM eclipse-temurin:21-jre
# Amazon RDS certificate bundle: the database connection verifies the server (sslMode=verify-full).
ADD --chmod=644 https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem /opt/rds/global-bundle.pem
WORKDIR /app
COPY --from=build --chown=10001:10001 /src/service/target/email-service-*.jar /app/app.jar
# Not root: a numeric user needs no useradd (and so no RUN step in this stage).
USER 10001:10001
EXPOSE 8020
ENTRYPOINT ["java", "-jar", "/app/app.jar"]
