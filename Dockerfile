FROM eclipse-temurin:25-jre
WORKDIR /app
COPY --chmod=644 target/backend-*.jar app.jar
COPY --chown=10001:10001 frontend/dist/ public/
COPY --chmod=644 deploy/healthcheck.sh .
RUN mkdir -p /app/data/uploads && chown 10001:10001 /app/data/uploads
USER 10001:10001
EXPOSE 8080
HEALTHCHECK --interval=5s --timeout=8s --retries=3 --start-period=60s CMD ["bash", "/app/healthcheck.sh"]
ENTRYPOINT ["java", "-jar", "/app/app.jar"]
