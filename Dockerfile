FROM eclipse-temurin:25-jre AS backend
WORKDIR /app
COPY --chown=10001:10001 backend/target/agentfoundry-backend-*.jar app.jar
USER 10001:10001
EXPOSE 8080
ENTRYPOINT ["java", "-jar", "/app/app.jar"]

FROM nginx:stable-alpine AS frontend
COPY deploy/nginx.conf /etc/nginx/conf.d/default.conf
COPY --chown=nginx:nginx frontend/dist/ /srv/agentfoundry/
EXPOSE 8081
