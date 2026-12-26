# Order service image.
# Base images come from the ECR Public mirror of the official Docker images, which avoids
# Docker Hub pull limits in CI, CodeBuild and ECS. Override with --build-arg if needed.
ARG MAVEN_IMAGE=public.ecr.aws/docker/library/maven:3.9-eclipse-temurin-21
ARG JRE_IMAGE=public.ecr.aws/docker/library/eclipse-temurin:21-jre-alpine

# ---- build: compile and package the Spring Boot jar ----
FROM ${MAVEN_IMAGE} AS build
WORKDIR /src

# Resolve dependencies in their own layer so source edits don't re-download them.
COPY pom.xml .
RUN mvn -B -ntp -q dependency:go-offline

COPY src ./src
# Tests run in CI (mvn verify); the image build only packages.
RUN mvn -B -ntp -q -DskipTests package \
    && cp target/spring-kafka-orders-*.jar /src/app.jar

# Split the fat jar into layers (dependencies change less often than application code).
RUN java -Djarmode=tools -jar app.jar extract --layers --launcher --destination /src/extracted

# ---- runtime: JRE only, non-root ----
FROM ${JRE_IMAGE}
WORKDIR /app

RUN addgroup -S -g 10001 app && adduser -S -u 10001 -G app app

COPY --from=build /src/extracted/dependencies/ ./
COPY --from=build /src/extracted/spring-boot-loader/ ./
COPY --from=build /src/extracted/snapshot-dependencies/ ./
COPY --from=build /src/extracted/application/ ./

USER app

# Size the heap from the container's memory limit instead of the host's.
ENV PORT=8080 \
    JAVA_TOOL_OPTIONS="-XX:MaxRAMPercentage=75 -XX:+ExitOnOutOfMemoryError"

EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=3s --start-period=40s --retries=3 \
    CMD wget -qO /dev/null "http://127.0.0.1:${PORT}/actuator/health/liveness" || exit 1

ENTRYPOINT ["java", "org.springframework.boot.loader.launch.JarLauncher"]
