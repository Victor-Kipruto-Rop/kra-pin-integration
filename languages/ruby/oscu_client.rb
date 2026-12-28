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
      headers['Authorization'] = "Bearer #{access_token}"
      begin
        response = request("#{API_BASE}#{operation.fetch('path')}", headers, encoded_payload, operation.fetch('method'))
      rescue StandardError => error
        if operation.fetch('mutates')
          raise OscuError.new('oscu_outcome_unknown', 'KRA OSCU request outcome is unknown; reconcile before resubmitting', outcome_unknown: true), cause: error
        end
        raise OscuError.new('oscu_upstream_unreachable', 'Could not reach KRA OSCU'), cause: error
      end
      if response[:status] == 401
        @access_token = nil
        @token_expires_at = 0
      end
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

    def access_token
      return @access_token if @access_token && Time.now.to_i < @token_expires_at - 60
      basic = Base64.strict_encode64("#{@consumer_key}:#{@consumer_secret}")
      response = request(TOKEN_URL, { 'Authorization' => "Basic #{basic}", 'Accept' => 'application/json' }, nil, 'GET')
      unless response[:status].between?(200, 299)
        raise OscuError.new('oscu_auth_failed', 'KRA rejected OSCU token request')
      end
      body = JSON.parse(response[:body], max_nesting: 32)
      raise ArgumentError, 'Invalid token response' unless body.is_a?(Hash)
      token = body['access_token']
      raise ArgumentError, 'Invalid token' unless token.is_a?(String) && !token.empty? && !token.match?(/[\s\x00-\x1f]/)
      ttl = Integer(body.fetch('expires_in'), exception: false)
      raise ArgumentError, 'Invalid token expiry' unless ttl && ttl.positive?
      @access_token = token
      @token_expires_at = Time.now.to_i + [ttl, 3600].min
      @access_token
    rescue StandardError => error
      raise OscuError.new('oscu_auth_failed', 'KRA returned an invalid OSCU token response'), cause: error
    end

    def request(url, headers, body, method)
      response = @transport.call(url, headers, body, @timeout, method)
      unless response.is_a?(Hash) && response[:status].is_a?(Integer) && response[:status].between?(100, 599) &&
             response[:body].is_a?(String) && response[:body].bytesize <= MAX_RESPONSE_BYTES
        raise ArgumentError, 'Invalid or oversized OSCU fixture response'
      end
      response
    end
  end
end
