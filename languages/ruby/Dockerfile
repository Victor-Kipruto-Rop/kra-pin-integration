FROM ruby:3.3-alpine
WORKDIR /app
RUN apk add --no-cache build-base
COPY Gemfile Gemfile.lock ./
ENV BUNDLE_FROZEN=true BUNDLE_WITHOUT=fixture
RUN bundle install
COPY . .
USER 10001:10001
EXPOSE 8000
CMD ["bundle","exec","rackup","-o","0.0.0.0","-p","8000"]
