# frozen_string_literal: true

# Local fixture evaluator. This module is not imported by the API and has no
# credentials, transport, or provider dependency.
require 'json'
require 'date'

module KraPin
  module OfflineReview
    MAX_JSON_BYTES = 65_536
    REGISTRY = File.expand_path('../../contracts/phase2-contract-review.json', __dir__)
    VERSION = '2026-12-28.fixture.1'
    REVIEWED_PROJECTIONS = {
      'fetch-taxpayer-obligations' => 'obligation-list',
      'know-kra-tax-service-office' => 'station',
      'excise-license-checker-by-pin' => 'excise-list'
    }.freeze

    class InvalidFixture < StandardError; end

    class UniqueObject < Hash
      def []=(key, value)
        raise InvalidFixture, 'Duplicate JSON member' if key?(key)

        super
      end
    end

    module_function

    def decode(raw)
      unless raw.instance_of?(String) && raw.bytesize.between?(1, MAX_JSON_BYTES)
        raise InvalidFixture, 'Fixture size'
      end

      utf8 = raw.dup.force_encoding(Encoding::UTF_8)
      raise InvalidFixture, 'Invalid JSON encoding' unless utf8.valid_encoding?

      value = JSON.parse(utf8, object_class: UniqueObject, max_nesting: 100, allow_nan: false)
      raise InvalidFixture, 'Object required' unless value.is_a?(Hash)

      value
    rescue JSON::ParserError, EncodingError, SystemStackError
      raise InvalidFixture, 'Invalid JSON'
    end

    def check_schema(schema)
      return if schema == false
      raise InvalidFixture, 'Unsupported schema' unless schema.is_a?(Hash)

      supported = {
        'object' => %w[type properties required additionalProperties],
        'array' => %w[type items maxItems],
        'string' => %w[type minLength maxLength pattern enum const]
      }
      kind = schema['type']
      raise InvalidFixture, 'Unsupported schema' unless supported.key?(kind) && (schema.keys - supported[kind]).empty?

      case kind
      when 'object'
        properties = schema['properties']
        required = schema['required']
        unless schema['additionalProperties'].equal?(false) && properties.is_a?(Hash) &&
               required.is_a?(Array) && (required - properties.keys).empty?
          raise InvalidFixture, 'Object schema must be closed'
        end
        properties.each_value { |child| check_schema(child) }
      when 'array'
        unless schema['maxItems'].instance_of?(Integer) && schema['maxItems'] >= 0
          raise InvalidFixture, 'Array schema must be bounded'
        end
        check_schema(schema['items'])
      when 'string'
        %w[minLength maxLength].each do |name|
          next unless schema.key?(name)

          raise InvalidFixture, 'Invalid string bound' unless schema[name].instance_of?(Integer) && schema[name] >= 0
        end
        if schema.key?('enum') && (!schema['enum'].is_a?(Array) || !schema['enum'].all? { |entry| entry.is_a?(String) })
          raise InvalidFixture, 'Invalid string enum'
        end
        raise InvalidFixture, 'Invalid string const' if schema.key?('const') && !schema['const'].is_a?(String)

        if schema.key?('pattern')
          raise InvalidFixture, 'Invalid pattern' unless schema['pattern'].is_a?(String)

          Regexp.new("\\A(?:#{schema['pattern']})\\z")
        end
      end
    rescue RegexpError
      raise InvalidFixture, 'Invalid schema pattern'
    end

    def matches?(value, schema)
      return false if schema == false

      case schema.fetch('type')
      when 'object'
        props = schema.fetch('properties')
        value.is_a?(Hash) && (schema.fetch('required') - value.keys).empty? &&
          (value.keys - props.keys).empty? &&
          value.all? { |key, item| matches?(item, props.fetch(key)) }
      when 'array'
        value.instance_of?(Array) && value.length <= schema.fetch('maxItems') &&
          value.all? { |item| matches?(item, schema.fetch('items')) }
      when 'string'
        value.instance_of?(String) && value.valid_encoding? &&
          value.length.between?(schema.fetch('minLength', 0), schema.fetch('maxLength', MAX_JSON_BYTES)) &&
          !value.match?(/\A[[:space:]]*\z/) &&
          value.codepoints.none? { |cp| cp < 32 || (127..159).cover?(cp) || (0xd800..0xdfff).cover?(cp) } &&
          (!schema.key?('pattern') || Regexp.new("\\A(?:#{schema['pattern']})\\z").match?(value)) &&
          (!schema.key?('enum') || schema['enum'].include?(value)) &&
          (!schema.key?('const') || schema['const'] == value)
      else
        false
      end
    end

    def load_registry
      records = decode(File.binread(REGISTRY))
      raise InvalidFixture, 'Unknown registry' unless records['version'] == VERSION

      services = {}
      reviewed = []
      records.fetch('services').each do |service|
        key = service.fetch('id')
        unless service['live_enabled'].equal?(false) && !services.key?(key)
          raise InvalidFixture, 'Unsafe registry'
        end
        if service['review_status'] == 'example_shape_testable'
          unless service.key?('request') && service.key?('response') &&
                 REVIEWED_PROJECTIONS.key?(key) && REVIEWED_PROJECTIONS[key] == service['projection']
            raise InvalidFixture, 'Incomplete fixture'
          end
          reviewed << key
          %w[request response negative_response].each { |field| check_schema(service[field]) if service.key?(field) }
        end
        services[key] = service
      end
      raise InvalidFixture, 'Incomplete registry' unless services.length == 22 && reviewed.sort == REVIEWED_PROJECTIONS.keys.sort
      services
    end

    def outcome(name, data = nil)
      result = {'outcome' => name, 'synthetic' => true}
      result['data'] = data unless data.nil?
      result
    end

    def evaluate_fixture(service_id, request, status, response)
      service = load_registry[service_id]
      unless service && service['review_status'] == 'example_shape_testable'
        return outcome('contract_unreviewed')
      end

      begin
        req = decode(request)
        raise InvalidFixture, 'Request schema mismatch' unless matches?(req, service.fetch('request'))
      rescue InvalidFixture
        return outcome('invalid_request')
      end

      begin
        raise InvalidFixture, 'Invalid HTTP status' unless status.instance_of?(Integer) && status == 200

        body = decode(response)
        if service.key?('negative_response') && matches?(body, service['negative_response'])
          return outcome('documented_negative_example')
        end
        raise InvalidFixture, 'Response schema mismatch' unless matches?(body, service.fetch('response'))

        case service.fetch('projection')
        when 'obligation-list'
          items = body.fetch('ObligationsList')
          ensure_unique(items, 'obligationId')
          data = {
            'obligations' => items.map do |item|
              {'id' => item.fetch('obligationId'), 'name' => item.fetch('obligationName'), 'type' => item.fetch('obligationType')}
            end,
            'subject_echo_verified' => false
          }
        when 'station'
          station = body.fetch('STATIONDATA')
          raise InvalidFixture, 'Subject mismatch' unless station.fetch('kraPin') == req.fetch('kraPin')

          data = {'station_name' => station.fetch('stationName'), 'subject_echo_verified' => true}
        when 'excise-list'
          raise InvalidFixture, 'Subject mismatch' unless body.fetch('PIN_Details').fetch('PINNo') == req.fetch('PINNo')

          items = body.fetch('ExciseLicenceDetails')
          ensure_unique(items, 'ExciseLicenceNo')
          data = {
            'licence_records' => items.map do |item|
              date = Date.strptime(item.fetch('DateOfIssue'), '%d/%m/%Y', Date::GREGORIAN)
              raise InvalidFixture, 'Invalid date' unless date.year.positive?

              {'class_of_goods' => item.fetch('ClassOfGoods'), 'issue_date' => date.iso8601,
               'small_brewer' => item.fetch('isSmallBrewer') == 'Y'}
            end,
            'subject_echo_verified' => true
          }
        else
          raise InvalidFixture, 'Unsupported projection'
        end
      rescue InvalidFixture, Date::Error
        return outcome('unrecognized_response')
      end
      outcome('documented_positive_example', data)
    end

    def ensure_unique(items, key)
      identifiers = items.map { |item| item.fetch(key) }
      raise InvalidFixture, 'Duplicate identifier' unless identifiers.uniq.length == identifiers.length
    end
  end
end
