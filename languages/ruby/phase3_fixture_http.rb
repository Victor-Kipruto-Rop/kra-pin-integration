# frozen_string_literal: true

# Explicitly injected fixture-only route controller; excluded from the runtime
# image and never imported by config.ru. No KRA or provider transport exists.
require 'json'
require 'openssl'
require 'securerandom'
require 'net/http'
require_relative 'phase3_fixture'

module KraPin
  class Phase3FixtureHttp
    READ_SERVICE = 'pin-checker-by-pin'
    WRITE_SERVICE = 'nil-return-filing'
    BODY_FIELDS = %w[branch device purpose subject value].freeze
    FIXTURE_VALUE = /\Afixture-[a-z0-9-]{1,64}\z/
    FIXTURE_KEY = /\Afixture-key-[0-9a-f]{64}\z/
    IDEM_KEY = /\A[A-Za-z0-9._:-]{16,128}\z/
    HMAC_PREFIX = 'kra-http-fixture-v1'

    attr_reader :http_port

    def initialize(env = ENV)
      Phase3Fixture.config(env)
      raise Phase3Fixture::Invalid unless env['KRA_PHASE3_HTTP'] == '1'
      @http_port = port(env['KRA_PHASE3_HTTP_PORT'])
      @effect_port = port(env['KRA_PHASE3_EFFECT_PORT'])
      raise Phase3Fixture::Invalid if [@http_port, @effect_port, env['KRA_PHASE3_PORT'].to_i].uniq.length != 3
      hmac = env['KRA_PHASE3_HMAC_KEY']
      @effect_token = env['KRA_PHASE3_EFFECT_TOKEN']
      raise Phase3Fixture::Invalid unless Phase3Fixture.digest?(hmac) && Phase3Fixture.digest?(@effect_token)
      @hmac_key = [hmac].pack('H*')
      @env = env.to_h.freeze
    end

    def not_found
      reply(404, error: 'not_found')
    end

    def call(req, service)
      return not_found unless [READ_SERVICE, WRITE_SERVICE].include?(service)
      raw_key = req.get_header('HTTP_X_API_KEY')
      return reply(401, error: 'unauthenticated') unless raw_key.is_a?(String) && FIXTURE_KEY.match?(raw_key)

      raw = req.body&.read(Phase3Fixture::MAX_LINE_BYTES + 1).to_s
      return reply(422, error: 'invalid') unless raw.bytesize.between?(1, Phase3Fixture::MAX_LINE_BYTES)
      utf8 = raw.dup.force_encoding(Encoding::UTF_8)
      return reply(422, error: 'invalid') unless utf8.valid_encoding?
      begin
        body = JSON.parse(utf8, object_class: Phase3Fixture::UniqueObject, allow_nan: false, max_nesting: 16)
      rescue JSON::ParserError, Phase3Fixture::Invalid, EncodingError
        return reply(422, error: 'invalid')
      end
      return reply(422, error: 'invalid') unless body.is_a?(Hash) && (body.keys - %w[consent payload]).empty?
      return reply(400, error: 'invalid') unless body['consent'].equal?(true)
      payload = body['payload']
      unless body.keys.sort == %w[consent payload] && payload.is_a?(Hash) &&
             payload.keys.sort == BODY_FIELDS &&
             payload.values.all? { |value| value.is_a?(String) && FIXTURE_VALUE.match?(value) }
        return reply(422, error: 'invalid')
      end
      write = service == WRITE_SERVICE
      raw_idem = req.get_header('HTTP_IDEMPOTENCY_KEY')
      return reply(400, error: 'invalid') if write && !(raw_idem.is_a?(String) && IDEM_KEY.match?(raw_idem))

      subject, branch, device, purpose, value = payload.values_at('subject', 'branch', 'device', 'purpose', 'value')
      dispatch = {
        'action' => 'dispatch', 'credential' => digest('credential', raw_key),
        'operation' => "kra:#{service}", 'context' => digest('context', subject, branch, device),
        'purpose' => digest('purpose', purpose),
        'idem_key' => write ? digest('idem', raw_idem) : nil,
        'fingerprint' => write ? digest('fingerprint', subject, branch, device, purpose, value) : nil,
        'ticket' => write ? digest('ticket', SecureRandom.hex(32)) : nil
      }
      connection = Phase3Fixture.connect(@env)
      decision = Phase3Fixture.execute(connection, dispatch)
      case decision['decision']
      when 'authorized'
        return reply(503, error: 'unavailable') if write || !effect('read')
        reply(200, status: 'fixture_read', mock: true)
      when 'reserved'
        return reply(503, error: 'unavailable') unless write
        applied = effect('write') && value != 'fixture-uncertain'
        finish = dispatch.slice('operation', 'idem_key', 'ticket').merge(
          'action' => 'finish', 'tenant' => decision['tenant'], 'state' => applied ? 'completed' : 'unknown'
        )
        finished = Phase3Fixture.execute(connection, finish)
        return reply(503, error: 'unavailable') unless finished['finished'].equal?(true)
        applied ? reply(200, status: 'fixture_completed', mock: true) : reply(502, error: 'outcome_unknown')
      when 'completed', 'reconciled-applied'
        write ? reply(200, status: 'fixture_replayed', mock: true) : reply(503, error: 'unavailable')
      when 'denied' then reply(403, error: 'denied')
      when 'unauthenticated' then reply(401, error: 'unauthenticated')
      when 'rate-limited' then reply(429, {error: 'rate_limited'}, {'retry-after' => '60'})
      when 'conflict' then reply(409, error: 'conflict')
      when 'pending', 'unknown', 'reconciled-not-applied' then reply(409, error: 'outcome_unresolved')
      when 'invalid-idempotency' then reply(400, error: 'invalid')
      else reply(503, error: 'unavailable')
      end
    rescue StandardError, LoadError
      reply(503, error: 'unavailable')
    ensure
      connection&.close
    end

    private

    def port(value)
      raise Phase3Fixture::Invalid unless value.instance_of?(String) &&
        /\A[1-9][0-9]{0,4}\z/.match?(value) && value.to_i.between?(1, 65_535)
      value.to_i
    end

    def digest(domain, *parts)
      OpenSSL::HMAC.hexdigest('SHA256', @hmac_key, ([HMAC_PREFIX, domain] + parts).join("\0").encode(Encoding::UTF_8))
    end

    def effect(kind)
      # nil proxy address disables all inherited HTTP_PROXY and related config.
      http = Net::HTTP.new('127.0.0.1', @effect_port, nil)
      http.open_timeout = 3
      http.read_timeout = 3
      http.write_timeout = 3
      http.max_retries = 0
      request = Net::HTTP::Post.new('/effect')
      request['Authorization'] = "Bearer #{@effect_token}"
      request['Content-Type'] = 'application/json'
      request.body = JSON.generate(kind: kind)
      status = nil
      http.start do |client|
        client.request(request) do |response|
          status = response.code
          bytes = 0
          response.read_body do |chunk|
            bytes += chunk.bytesize
            raise IOError if bytes > 4096
          end
        end
      end
      status == '204'
    rescue StandardError
      false
    end

    def reply(status, body, extra = {})
      [status, {'content-type' => 'application/json', 'cache-control' => 'no-store',
                'x-content-type-options' => 'nosniff'}.merge(extra), [JSON.generate(body)]]
    end
  end
end
