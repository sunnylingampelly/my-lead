# The email service image (ECS Fargate, ARM64). Build from this folder:
#   docker buildx build --platform linux/arm64 -t <ecr-repo>:<tag> --push .
FROM maven:3.9-eclipse-temurin-21 AS build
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
ADD https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem /opt/rds/global-bundle.pem
RUN chmod 644 /opt/rds/global-bundle.pem \
    && groupadd --system app && useradd --system --gid app --home /app app
WORKDIR /app
COPY --from=build /src/service/target/email-service-*.jar /app/app.jar
USER app
EXPOSE 8020
ENTRYPOINT ["java", "-jar", "/app/app.jar"]
