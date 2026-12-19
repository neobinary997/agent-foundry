FROM python:3.12-slim AS build
RUN sed -i "s|http://deb.debian.org|https://deb.debian.org|g" /etc/apt/sources.list.d/debian.sources && apt-get update && apt-get install -y --no-install-recommends openjdk-21-jdk-headless maven
WORKDIR /build
COPY pom.xml .
COPY src src
RUN mvn -B -ntp package

FROM eclipse-temurin:21-jre
COPY --from=build /build/target/orders-1.0.jar /orders.jar
CMD ["java", "-jar", "/orders.jar"]
