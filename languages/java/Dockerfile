FROM maven:3.9-eclipse-temurin-21@sha256:99e61abcff91a9b1333463bd8451fb18495d6eba9250ac66a338b518f8278320 AS build
# Upgrade known fixable OS findings and fail if the official repositories cannot meet the floor.
RUN set -eu; apt-get update; apt-get install -y --no-install-recommends --only-upgrade \
    apt libapt-pkg6.0t64 libbrotli1 libc-bin libc6 libssl3t64 locales login openssl passwd \
    ; for item in \
      'apt=2.8.4ubuntu0.1' 'libapt-pkg6.0t64=2.8.4ubuntu0.1' 'libbrotli1=1.1.0-2ubuntu0.1' 'libc-bin=2.39-0ubuntu8.13' 'libc6=2.39-0ubuntu8.13' 'libssl3t64=3.0.13-0ubuntu3.16' 'locales=2.39-0ubuntu8.13' 'login=1:4.13+dfsg1-4ubuntu3.4' 'openssl=3.0.13-0ubuntu3.16' 'passwd=1:4.13+dfsg1-4ubuntu3.4'; do \
      package="${item%%=*}"; minimum="${item#*=}"; \
      dpkg --compare-versions "$(dpkg-query -W -f='${Version}' "$package")" ge "$minimum" || exit 1; \
    done; rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY pom.xml .
COPY src ./src
RUN mvn -q -DskipTests package
FROM eclipse-temurin:21-jre@sha256:29a28010cbba870b62ada5c495c258393aef8476c9ba886059de4901024bbd6b
# Upgrade known fixable OS findings and fail if the official repositories cannot meet the floor.
RUN set -eu; apt-get update; apt-get install -y --no-install-recommends --only-upgrade \
    libc-bin libc-gconv-modules-extra libc6 locales login.defs passwd \
    ; for item in \
      'libc-bin=2.43-2ubuntu2.8' 'libc-gconv-modules-extra=2.43-2ubuntu2.8' 'libc6=2.43-2ubuntu2.8' 'locales=2.43-2ubuntu2.8' 'login.defs=1:4.17.4-2ubuntu3.2' 'passwd=1:4.17.4-2ubuntu3.2'; do \
      package="${item%%=*}"; minimum="${item#*=}"; \
      dpkg --compare-versions "$(dpkg-query -W -f='${Version}' "$package")" ge "$minimum" || exit 1; \
    done; rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY --from=build /app/target/kra-pin-service-1.0.0.jar app.jar
USER 10001:10001
EXPOSE 8000
ENTRYPOINT ["java","-jar","app.jar"]
