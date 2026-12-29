require 'json'
require 'base64'

module KraPin
  class OscuError < StandardError
    attr_reader :code, :outcome_unknown
    def initialize(code, message, outcome_unknown: false)
      super(message)
      @code = code
      @outcome_unknown = outcome_unknown
    end
  end

  # Offline fixture-only client for KRA direct eTIMS OSCU example operations.
  # The injected transport receives URL, headers, body, timeout, and HTTP method.
  class DirectOscuClient
    TOKEN_URL = 'https://sbx.kra.go.ke/v1/token/generate?grant_type=client_credentials'
    API_BASE = 'https://sbx.kra.go.ke/etims-oscu/api/v1'

    MAX_REQUEST_BYTES = 65_536
    MAX_RESPONSE_BYTES = 1_048_576
    MAX_TOKEN_RESPONSE_BYTES = 16_384
    MAX_TOKEN_BYTES = 4096
    MAX_EXPIRY_SECONDS = 86_400
    # Local synthetic safety policy: accept 1..86400 seconds, cache ≤3600.
    MAX_CACHE_SECONDS = 3600
    TOKEN_REFRESH_MARGIN = 60

    class DuplicateTokenMember < StandardError; end
    class UniqueTokenObject < Hash
      def []=(key, value)
        raise DuplicateTokenMember if key?(key)

        super
      end
    end

    attr_reader :operations

    def initialize(consumer_key:, consumer_secret:, app_id:, timeout: 20, transport: nil)
      raise ArgumentError, 'OSCU consumer credentials and app ID are required' if [consumer_key, consumer_secret, app_id].any?(&:empty?)
      raise ArgumentError, 'Explicit synthetic OSCU transport required' unless transport.respond_to?(:call)
      raise ArgumentError, 'timeout must be positive' unless timeout.positive?
      @consumer_key, @consumer_secret, @app_id = consumer_key, consumer_secret, app_id
      @timeout, @transport = timeout, transport
      manifest = JSON.parse(File.read(File.join(__dir__, 'etims_oscu_endpoints.json')))
      @operations = manifest.fetch('operations').to_h { |operation| [operation.fetch('id'), operation] }
      @access_token = nil
      @token_expires_at = 0
      @token_mutex = Mutex.new
    end

    def invoke(operation_id, payload, tenant_context = {}, confirm_mutation: false)
      operation = @operations[operation_id]
      raise ArgumentError, 'Unknown OSCU operation ID' unless operation
      raise ArgumentError, 'Unsupported fixture HTTP method' unless operation.fetch('method') == 'POST'
      raise ArgumentError, 'payload must be a JSON object' unless payload.is_a?(Hash)
      if operation.fetch('mutates') && confirm_mutation != true
        raise ArgumentError, 'Operation may mutate KRA state; explicit confirmation required'
      end

      headers = {
        'apigee_app_id' => @app_id,
        'Accept' => 'application/json',
        'Content-Type' => 'application/json'
      }
      operation.fetch('headers').each do |name|
        next if name == 'apigee_app_id'
        value = tenant_context[name]
        unless value.is_a?(String) && !value.strip.empty? && value.bytesize <= 4096 && !value.match?(/[\x00-\x1f\x7f]/)
          raise ArgumentError, "Missing or invalid required OSCU context: #{name}"
        end
        headers[name] = value
      end
      encoded_payload = JSON.generate(payload, max_nesting: 32)
      raise ArgumentError, 'OSCU request exceeds size limit' if encoded_payload.bytesize > MAX_REQUEST_BYTES
      token_used = access_token
      headers['Authorization'] = "Bearer #{token_used}"
      begin
        response = request("#{API_BASE}#{operation.fetch('path')}", headers, encoded_payload, operation.fetch('method'))
      rescue StandardError => error
        if operation.fetch('mutates')
          raise OscuError.new('oscu_outcome_unknown', 'KRA OSCU request outcome is unknown; reconcile before resubmitting', outcome_unknown: true), cause: error
        end
        raise OscuError.new('oscu_upstream_unreachable', 'Could not reach KRA OSCU'), cause: error
      end
      invalidate_token(token_used) if response[:status] == 401
      unless response[:status].between?(200, 299)
        if operation.fetch('mutates')
          raise OscuError.new('oscu_outcome_unknown', 'KRA OSCU returned an unverified HTTP outcome; reconcile before resubmitting', outcome_unknown: true)
        end
        raise OscuError.new('oscu_request_rejected', "KRA OSCU rejected request (HTTP #{response[:status]})")
      end
      begin
        if response[:body].strip.empty?
          return nil unless operation.fetch('mutates')
          raise JSON::ParserError, 'Empty mutation response'
        end
        JSON.parse(response[:body], max_nesting: 32)
      rescue JSON::ParserError
        if operation.fetch('mutates')
          raise OscuError.new('oscu_outcome_unknown', 'KRA OSCU returned an invalid response; reconcile before resubmitting', outcome_unknown: true)
        end
        raise OscuError.new('oscu_invalid_response', 'KRA OSCU returned a non-JSON response')
      end
    end

    private

    def monotonic_time
      Process.clock_gettime(Process::CLOCK_MONOTONIC)
    end

    def invalidate_token(token_used)
      @token_mutex.synchronize do
        if @access_token == token_used
          @access_token = nil
          @token_expires_at = 0
        end
      end
    end

    def access_token
      @token_mutex.synchronize do
        now = monotonic_time
        return @access_token if @access_token && now < @token_expires_at - TOKEN_REFRESH_MARGIN
        # Do not retain stale credentials after failed refresh.
        @access_token = nil
        @token_expires_at = 0
        basic = Base64.strict_encode64("#{@consumer_key}:#{@consumer_secret}")
        response = request(TOKEN_URL, { 'Authorization' => "Basic #{basic}", 'Accept' => 'application/json' }, nil, 'GET')
        raise ArgumentError, 'Token request failed' unless response[:status] == 200

        raw = response[:body].dup.force_encoding(Encoding::UTF_8)
        raise ArgumentError, 'Invalid token encoding' unless raw.valid_encoding?
        body = JSON.parse(raw, object_class: UniqueTokenObject, allow_nan: false, max_nesting: 16)
        raise ArgumentError, 'Invalid token response' unless body.is_a?(Hash)
        token = body.fetch('access_token')
        unless token.is_a?(String) && token.bytesize.between?(1, MAX_TOKEN_BYTES) &&
               token.valid_encoding? && token.match?(%r{\A[A-Za-z0-9._~+/-]+=*\z})
          raise ArgumentError, 'Invalid token'
        end
        ttl = body.fetch('expires_in')
        if ttl.is_a?(String) && ttl.match?(/\A[1-9][0-9]{0,9}\z/)
          ttl = ttl.to_i
        end
        raise ArgumentError, 'Invalid token expiry' unless ttl.instance_of?(Integer) && ttl.between?(1, MAX_EXPIRY_SECONDS)

        @access_token = token
        @token_expires_at = now + [ttl, MAX_CACHE_SECONDS].min
        @access_token
      end
    rescue StandardError
      raise OscuError.new('oscu_auth_failed', 'KRA returned an invalid OSCU token response'), cause: nil
    end

    def request(url, headers, body, method)
      response = @transport.call(url, headers, body, @timeout, method)
      max_bytes = url == TOKEN_URL ? MAX_TOKEN_RESPONSE_BYTES : MAX_RESPONSE_BYTES
      unless response.is_a?(Hash) && response[:status].is_a?(Integer) && response[:status].between?(100, 599) &&
             response[:body].is_a?(String) && response[:body].bytesize <= max_bytes
        raise ArgumentError, 'Invalid or oversized OSCU fixture response'
      end
      response
    end
  end
end
