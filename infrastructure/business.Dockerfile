FROM eclipse-temurin:21-jre-jammy@sha256:1eac8b8fee11ca7d6725a48bc5d41992ed1561504ebae25490d2d062847e8269
WORKDIR /opt/app
COPY .local/observability-tools/opentelemetry-javaagent-2.33.1.jar /opt/app/agent.jar
RUN echo 'e43a270df53c6f423e0ab157be9c27ccc01d5dc3232e162fe54777573db2f149  /opt/app/agent.jar' | sha256sum --check
ARG SERVICE
ARG JAR_ROOT=.
COPY ${JAR_ROOT}/${SERVICE}/target/${SERVICE}-0.1.0-SNAPSHOT.jar /opt/app/service.jar
USER 65532:65532
ENTRYPOINT ["java", "-Duser.timezone=UTC", "-Xms48m", "-Xmx224m", "-XX:ActiveProcessorCount=2", "-javaagent:/opt/app/agent.jar", "-jar", "/opt/app/service.jar"]
