require 'json'
require 'rack'
require 'net/http'
require 'uri'
require 'openssl'
require 'thread'
require 'digest'

SERVICE_MUTATES = {
 'authorization'=>false,'pin-checker-by-pin'=>false,'pin-checker-by-id'=>false,
 'fetch-taxpayer-obligations'=>false,'know-kra-tax-service-office'=>false,
 'tax-compliance-certificate-application'=>true,'tax-compliance-certificate-checker'=>false,
 'vat-exemption-checker'=>false,'it-exemption-checker'=>false,'nil-return-filing'=>true,
 'tot-return-filing'=>true,'income-tax-withholding-prn-generation'=>true,
 'vat-withholding-prn-generation'=>true,'rental-withholding-prn-generation'=>true,
 'excise-license-checker-by-pin'=>false,'excise-license-checker-by-certificate-number'=>false,
 'customs-declaration-status-checker'=>false,'customs-tax-calculator'=>false,
 'import-certificate-checker-by-pin'=>false,'import-certificate-checker-by-cert-number'=>false,
 'invoice-checker'=>false,'etims-oscu-integrator-automated-testing'=>true
}.freeze

class KraPinApp
  MAX_BODY = 65_536
  MAX_RESPONSE = 1_048_576
  MAX_KEYS = 256
  PIN_FORMAT = /\A[A-Z0-9]{9,20}\z/
  ID_FORMAT = /\A[A-Z0-9]{5,20}\z/

  def initialize(fixture_control: nil)
    @fixture_control = fixture_control
    return if @fixture_control

    @env = ENV.fetch('KRA_ENVIRONMENT', 'sandbox')
    raise 'Invalid KRA_ENVIRONMENT' unless %w[sandbox production].include?(@env)
    raise 'Production is disabled pending verified KRA release gates' if @env == 'production'
    mock = ENV.fetch('KRA_MOCK', 'true')
    raise 'KRA_MOCK must be true or false' unless %w[true false].include?(mock)
    @mock = mock == 'true'
    @base = 'https://sbx.kra.go.ke'
    keys = ENV.fetch('PROXY_API_KEYS', '').split(',').map(&:strip).reject(&:empty?)
    raise 'PROXY_API_KEYS required' if keys.empty? || keys.size > MAX_KEYS
    raise 'Invalid proxy key length' unless keys.all? { |key| key.bytesize <= 256 }
    @key_digests = keys.map { |key| Digest::SHA256.hexdigest(key) }.uniq.freeze
    @cache = {}
    @hits = {}
    @mutex = Mutex.new
    @token_mutex = Mutex.new
    @service_paths = read_config('KRA_SERVICE_PATHS_JSON')
    @service_methods = read_config('KRA_SERVICE_METHODS_JSON')
    @scopes = read_config('PROXY_API_KEY_SCOPES_JSON')
    unless @mock
      raise 'KRA credentials required' if credentials.any?(&:empty?)
      raise 'Live proxy keys must be at least 32 bytes' unless keys.all? { |key| key.bytesize >= 32 }
      raise 'Every live proxy key must have explicit service scope' unless @key_digests.all? { |digest| @scopes.key?(digest) }
      @scopes.each do |digest, services|
        raise 'Invalid proxy service scope' unless digest.match?(/\A[0-9a-f]{64}\z/) &&
          @key_digests.include?(digest) && services.is_a?(Array) &&
          services.all? { |service| SERVICE_MUTATES.key?(service) }
      end
    end
  end

  def call(env)
    req = Rack::Request.new(env)
    path = req.path
    # Explicit constructor-only fixture injection. No environment flag can
    # activate this path from the ordinary Rack config.
    if @fixture_control
      service = path.delete_prefix('/v1/kra/')
      return @fixture_control.not_found unless req.post? && path.start_with?('/v1/kra/') && SERVICE_MUTATES.key?(service)
      return @fixture_control.call(req, service)
    end
    return reply(200, {status: 'ok', environment: @env, mock: @mock}) if req.get? && path == '/health'
    return reply(404, {detail: 'Not found'}) unless req.post?
    legacy = {'/v1/pin/verify' => 'pin-checker-by-pin', '/v1/pin/verify-by-id' => 'pin-checker-by-id'}
    service = legacy[path] || (path.start_with?('/v1/kra/') ? path.delete_prefix('/v1/kra/') : nil)
    return reply(404, {detail: 'Unknown KRA service'}) unless SERVICE_MUTATES.key?(service)

    key = req.get_header('HTTP_X_API_KEY').to_s
    return reply(401, {detail: 'Invalid or missing X-API-Key'}) if key.empty? || key.bytesize > 256
    digest = Digest::SHA256.hexdigest(key)
    return reply(401, {detail: 'Invalid or missing X-API-Key'}) unless @key_digests.any? { |x| OpenSSL.fixed_length_secure_compare(x, digest) }
    return reply(403, {detail: 'Service not authorized'}) unless @mock || @scopes.fetch(digest, []).include?(service)
    return reply(429, {detail: 'Rate limit exceeded'}) unless rate(digest)
    return reply(415, {detail: 'Content-Type must be application/json'}) unless req.media_type == 'application/json' || (@mock && req.media_type.nil?)
    raw = req.body.read(MAX_BODY + 1).to_s
    return reply(413, {detail: 'Request too large'}) if raw.bytesize > MAX_BODY
    begin
      body = JSON.parse(raw, max_nesting: 32)
    rescue JSON::ParserError, JSON::NestingError
      return reply(422, {detail: 'Invalid JSON'})
    end
    return reply(422, {detail: 'JSON object required'}) unless body.is_a?(Hash)
    return reply(400, {detail: 'consent must be true'}) unless body['consent'] == true
    if legacy.key?(path)
      return verify_pin(service, body)
    end
    return reply(422, {detail: 'payload must be a JSON object'}) unless body['payload'].is_a?(Hash)
    if SERVICE_MUTATES[service]
      idempotency = req.get_header('HTTP_IDEMPOTENCY_KEY')
      return reply(400, {detail: 'Idempotency-Key (16-128 chars) is required'}) unless idempotency.is_a?(String) && idempotency.bytesize.between?(16,128)
    end
    return reply(501, {error: {code: 'mock_service_not_implemented', message: 'No simulated filing or lookup is fabricated for catalog operations'}}) if @mock
    return reply(501, {error: {code: 'mutating_operation_disabled', message: 'Durable idempotency and KRA contract approval required'}}) if SERVICE_MUTATES[service]
    invoke_service(service, body['payload'])
  rescue StandardError
    reply(502, {error: {code: 'upstream_error', message: 'Request failed'}})
  end

  private

  def read_config(name)
    value = JSON.parse(ENV.fetch(name, '{}'))
    raise "#{name} must be a JSON object" unless value.is_a?(Hash)
    value
  end

  def credentials
    [ENV.fetch('KRA_PIN_CONSUMER_KEY', ''), ENV.fetch('KRA_PIN_CONSUMER_SECRET', '')]
  end

  def invoke_service(service, _payload)
    if service == 'authorization'
      key, secret = credentials
      token(key, secret)
      return reply(200, {authorized: true, token_type: 'Bearer'})
    end
    # Mapping alone does not establish lawful taxpayer access or validated
    # business-level response semantics. Do not expose generic upstream data.
    reply(501, {error: {code: 'service_not_configured', message: 'Verified service contract and taxpayer authorization required'}})
  end

  def verify_pin(service, body)
    by_id = service == 'pin-checker-by-id'
    input = body[by_id ? 'taxpayer_id' : 'pin']
    return reply(422, {detail: 'Invalid identifier format'}) unless input.is_a?(String)
    value = input.strip.upcase
    return reply(422, {detail: 'Invalid identifier format'}) unless value.match?(by_id ? ID_FORMAT : PIN_FORMAT)
    type = body.fetch('taxpayer_type', 'KE')
    return reply(422, {detail: 'Invalid taxpayer type'}) unless type.is_a?(String) && type.match?(/\A[A-Za-z]{2}\z/)
    if @mock
      found = by_id ? value == '00000000' : value == 'A000000000B'
      return reply(200, {found: found, pin: found ? 'A000000000B' : nil, taxpayer_name: found ? 'DEMO T*****' : nil, environment: @env, mock: true, raw: nil})
    end
    # Legacy PIN request and response semantics remain unverified. Do not turn an
    # arbitrary object or HTTP status into a verified taxpayer result.
    reply(501, {error: {code: 'service_not_configured', message: 'Legacy live PIN response contract must be verified before enabling'}})
  end

  def request_json(uri, request)
    status = nil
    raw = +''
    Net::HTTP.start(uri.hostname, uri.port, use_ssl: true, open_timeout: 5, read_timeout: 20, write_timeout: 10, max_retries: 0) do |http|
      http.request(request) do |response|
        status = response.code.to_i
        response.read_body do |chunk|
          raise 'Upstream response too large' if raw.bytesize + chunk.bytesize > MAX_RESPONSE
          raw << chunk
        end
      end
    end
    data = status.between?(200, 299) ? JSON.parse(raw, max_nesting: 32) : nil
    [status, data]
  end

  def reply(status, data)
    [status, {'content-type' => 'application/json', 'cache-control' => 'no-store', 'x-content-type-options' => 'nosniff'}, [JSON.generate(data)]]
  end

  def rate(digest)
    @mutex.synchronize do
      now = Process.clock_gettime(Process::CLOCK_MONOTONIC)
      q = (@hits[digest] || []).select { |time| now - time < 60 }
      return false if q.size >= 30
      q << now
      @hits[digest] = q
      true
    end
  end

  def token(key, secret)
    @token_mutex.synchronize do
      now = Process.clock_gettime(Process::CLOCK_MONOTONIC)
      old = @cache[key]
      return old[:value] if old && old[:expires] > now + 60
      uri = URI("#{@base}/v1/token/generate?grant_type=client_credentials")
      req = Net::HTTP::Get.new(uri)
      req.basic_auth(key, secret)
      status, data = request_json(uri, req)
      raise 'KRA token request failed' unless status.between?(200, 299) && data.is_a?(Hash)
      value = data['access_token']
      ttl = Integer(data.fetch('expires_in'), exception: false)
      raise 'Invalid KRA token response' unless value.is_a?(String) && !value.empty? && !value.match?(/[\s\x00-\x1f]/) && ttl && ttl.positive?
      @cache[key] = {value: value, expires: now + [ttl, 3600].min}
      value
    end
  end
end
