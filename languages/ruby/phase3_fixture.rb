# frozen_string_literal: true

# Isolated synthetic fixture control plane only. Not imported by the public
# Rack application or any provider SDK. No provider transport is available.
require 'json'

module KraPin
  module Phase3Fixture
    MAX_LINE_BYTES = 8_192
    DIGEST_PATTERN = /\A[0-9a-f]{64}\z/
    OPERATION_PATTERN = /\A(?:kra|oscu):[a-z0-9-]{1,96}\z/
    DISPATCH_KEYS = %w[action credential operation context purpose idem_key fingerprint ticket].sort.freeze
    FINISH_KEYS = %w[action tenant operation idem_key ticket state].sort.freeze
    DECISIONS = %w[unauthenticated denied invalid-idempotency rate-limited authorized reserved conflict pending completed unknown reconciled-applied reconciled-not-applied].freeze
    TENANT_DECISIONS = %w[authorized reserved conflict pending completed unknown reconciled-applied reconciled-not-applied].freeze

    DISPATCH_SQL = <<~SQL.freeze
      SELECT decision, tenant FROM kra_fixture.dispatch(
        $1::kra_fixture.digest, $2::kra_fixture.operation,
        $3::kra_fixture.digest, $4::kra_fixture.digest,
        $5::kra_fixture.digest, $6::kra_fixture.digest, $7::kra_fixture.digest
      )
    SQL
    FINISH_SQL = <<~SQL.freeze
      SELECT kra_fixture.finish(
        $1::kra_fixture.digest, $2::kra_fixture.operation,
        $3::kra_fixture.digest, $4::kra_fixture.digest, $5::text
      ) AS finished
    SQL
    IDENTITY_SQL = <<~SQL.freeze
      SELECT current_database() AS database, current_user AS username,
             host(inet_server_addr()) AS server_address, inet_server_port()::text AS server_port
    SQL

    class Invalid < StandardError; end
    class Unavailable < StandardError; end

    class UniqueObject < Hash
      def []=(key, value)
        raise Invalid if key?(key)
        super
      end
    end

    class << self
      def digest?(value)
        value.instance_of?(String) && value.valid_encoding? && DIGEST_PATTERN.match?(value)
      end

      def operation?(value)
        value.instance_of?(String) && value.valid_encoding? && OPERATION_PATTERN.match?(value)
      end

      def config(env)
        %w[KRA_PHASE3_FIXTURE KRA_PHASE3_HOST KRA_PHASE3_PORT KRA_PHASE3_DATABASE KRA_PHASE3_USER KRA_PHASE3_PASSWORD].each do |name|
          raise Invalid unless env[name].instance_of?(String) && !env[name].empty?
        end
        # libpq recognizes PGSERVICE, PGHOSTADDR, PGOPTIONS, etc. Do not allow
        # inherited config to alter the isolated fixture destination or auth.
        raise Invalid if env.keys.any? { |name| name.start_with?('PG') }
        raise Invalid unless env['KRA_PHASE3_FIXTURE'] == '1' &&
                             env['KRA_PHASE3_HOST'] == '127.0.0.1' &&
                             env['KRA_PHASE3_DATABASE'] == 'kra_phase3_fixture' &&
                             env['KRA_PHASE3_USER'] == 'fixture_dispatch_login'
        raw_port = env['KRA_PHASE3_PORT']
        raise Invalid unless /\A[1-9][0-9]{0,4}\z/.match?(raw_port) && raw_port.to_i.between?(1, 65_535)
        password = env['KRA_PHASE3_PASSWORD']
        raise Invalid unless password.bytesize.between?(1, 4096) &&
                             password.dup.force_encoding(Encoding::UTF_8).valid_encoding? && !password.include?("\0")
        {
          host: '127.0.0.1', hostaddr: '127.0.0.1', port: raw_port,
          dbname: 'kra_phase3_fixture', user: 'fixture_dispatch_login',
          password: password, connect_timeout: 5, sslmode: 'disable',
          gssencmode: 'disable', options: '-c statement_timeout=5000 -c lock_timeout=3000',
          application_name: 'kra_phase3_ruby_fixture'
        }
      end

      def parse(line)
        raise Invalid unless line.instance_of?(String) && line.bytesize.between?(1, MAX_LINE_BYTES)
        utf8 = line.dup.force_encoding(Encoding::UTF_8)
        raise Invalid unless utf8.valid_encoding?
        request = JSON.parse(utf8, object_class: UniqueObject, allow_nan: false, max_nesting: 16)
        raise Invalid unless request.is_a?(Hash)
        case request['action']
        when 'dispatch'
          raise Invalid unless request.keys.sort == DISPATCH_KEYS &&
                               operation?(request['operation']) &&
                               %w[credential context purpose].all? { |key| digest?(request[key]) }
          mutation = %w[idem_key fingerprint ticket].map { |key| request[key] }
          raise Invalid unless mutation.all?(&:nil?) || mutation.all? { |value| digest?(value) }
        when 'finish'
          raise Invalid unless request.keys.sort == FINISH_KEYS &&
                               operation?(request['operation']) &&
                               %w[tenant idem_key ticket].all? { |key| digest?(request[key]) } &&
                               %w[completed unknown].include?(request['state'])
        else
          raise Invalid
        end
        request
      rescue JSON::ParserError, EncodingError
        raise Invalid
      end

      def query_one(connection, sql, values)
        result = connection.exec_params(sql, values)
        raise Unavailable unless result.ntuples == 1
        result[0]
      ensure
        result&.clear
      end

      def connect(env)
        settings = config(env)
        require 'pg'
        connection = PG.connect(settings)
        connection.set_notice_processor { |_notice| }
        identity = query_one(connection, IDENTITY_SQL, [])
        unless identity['database'] == settings[:dbname] && identity['username'] == settings[:user] &&
               identity['server_address'] == '127.0.0.1' && identity['server_port'] == settings[:port]
          raise Unavailable
        end
        connection
      rescue Invalid
        raise
      rescue StandardError, LoadError
        connection&.close
        raise Unavailable
      end

      def execute(connection, request)
        if request['action'] == 'dispatch'
          row = query_one(connection, DISPATCH_SQL, %w[credential operation context purpose idem_key fingerprint ticket].map { |key| request[key] })
          decision = row['decision']
          tenant = row['tenant']
          raise Unavailable unless DECISIONS.include?(decision)
          raise Unavailable unless TENANT_DECISIONS.include?(decision) ? digest?(tenant) : tenant.nil?
          {'decision' => decision, 'tenant' => tenant}
        else
          row = query_one(connection, FINISH_SQL, %w[tenant operation idem_key ticket state].map { |key| request[key] })
          raise Unavailable unless %w[t f].include?(row['finished'])
          {'finished' => row['finished'] == 't'}
        end
      rescue StandardError
        raise Unavailable
      end

      def cli(input: $stdin, output: $stdout, env: ENV)
        connection = nil
        while (line = input.gets(MAX_LINE_BYTES + 2))
          begin
            # The limit counts JSON payload bytes, not the mandatory LF.
            # An unterminated final frame is invalid even if its JSON is valid.
            unless line.end_with?("\n")
              line = input.gets(MAX_LINE_BYTES + 2) until line.nil? || line.end_with?("\n")
              raise Invalid
            end
            raw = line.byteslice(0, line.bytesize - 1)
            raise Invalid if raw.bytesize > MAX_LINE_BYTES
            config(env)
            request = parse(raw)
            connection ||= connect(env)
            result = execute(connection, request)
          rescue Invalid
            result = {'error' => 'invalid'}
          rescue StandardError, LoadError
            connection&.close
            connection = nil
            result = {'error' => 'unavailable'}
          end
          output.puts(JSON.generate(result))
          output.flush
        end
      ensure
        connection&.close
      end
    end
  end
end
