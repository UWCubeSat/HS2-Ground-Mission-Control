# Yamcs server image. Build context is the repository root (see docker-compose.yml);
# Dockerfile.dockerignore next to this file limits what gets sent to the build.
FROM maven:3.9.9-eclipse-temurin-17

RUN apt-get update \
 && apt-get install -y --no-install-recommends git \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /yamcs

# pom.xml needs the patched org.yamcs:yamcs-mqtt:0.2.2-hs2, which is not on Maven
# Central. Build it with the same script used outside Docker.
COPY pom.xml mvnw ./
COPY .mvn ./.mvn
COPY mosquitto/install-yamcs-mqtt.sh mosquitto/yamcs-mqtt-0.2.2-hs2.patch ./mosquitto/
RUN bash mosquitto/install-yamcs-mqtt.sh

# Resolve dependencies in their own layer so source/config edits rebuild in seconds.
RUN mvn -B -q dependency:go-offline

COPY src/main/java ./src/main/java
COPY src/main/yamcs ./src/main/yamcs
RUN mvn -B -q compile

EXPOSE 8090 10015/udp

CMD ["mvn", "-B", "yamcs:run"]
