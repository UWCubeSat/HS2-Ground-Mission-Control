FROM maven:3.9.9-eclipse-temurin-17 AS build

RUN apt-get update \
 && apt-get install -y --no-install-recommends git \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /yamcs

# Build and install the patched yamcs-mqtt before resolving dependencies
COPY pom.xml mvnw ./
COPY .mvn ./.mvn
COPY docker/yamcs/install-yamcs-mqtt.sh docker/yamcs/yamcs-mqtt-0.2.2-hs2.patch ./docker/yamcs/
RUN bash docker/yamcs/install-yamcs-mqtt.sh
RUN mvn -B -q dependency:go-offline

COPY src/main/java ./src/main/java
COPY src/main/yamcs ./src/main/yamcs
RUN mvn -B -q clean package

RUN mkdir /opt/yamcs \
 && tar -xzf target/*-bundle.tar.gz -C /opt/yamcs --strip-components=1 \
 && test -x /opt/yamcs/bin/yamcsd

# YAMCS login page customization (change uw-logo.png if needed)
COPY docker/yamcs/login ./login
RUN JAR=$(ls /opt/yamcs/lib/yamcs-core-*.jar) \
 && jar xf $JAR auth/static/auth.css \
 && cat login/login.css >> auth/static/auth.css \
 && cp login/uw-logo.png auth/static/yamcs300.png \ 
 && jar uf $JAR auth/static/auth.css auth/static/yamcs300.png

FROM eclipse-temurin:17-jre

RUN apt-get update \
 && apt-get install -y --no-install-recommends curl \
 && rm -rf /var/lib/apt/lists/*

RUN useradd --system --create-home yamcs
COPY --from=build --chown=yamcs:yamcs /opt/yamcs /opt/yamcs
RUN install -d -o yamcs -g yamcs /opt/yamcs/yamcs-data

WORKDIR /opt/yamcs
EXPOSE 8090 10015/udp
CMD ["bin/yamcsd"]