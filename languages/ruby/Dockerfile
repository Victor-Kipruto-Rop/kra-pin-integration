FROM ruby:3.3-alpine@sha256:6a1f01fd95af6c4664654f3db2f152e21ee9ee4af4428221f7548bbffc88ab77
# Fix upstream Alpine busybox vulnerabilities at build time; retain scan gate.
RUN apk add --no-cache 'busybox>=1.38.0-r12' 'busybox-binsh>=1.38.0-r12' 'ssl_client>=1.38.0-r12'
WORKDIR /app
RUN apk add --no-cache build-base
COPY Gemfile Gemfile.lock ./
ENV BUNDLE_FROZEN=true BUNDLE_WITHOUT=fixture
RUN bundle install
COPY . .
USER 10001:10001
EXPOSE 8000
CMD ["bundle","exec","rackup","-o","0.0.0.0","-p","8000"]
