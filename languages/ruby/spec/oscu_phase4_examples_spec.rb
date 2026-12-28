# frozen_string_literal: true
require_relative '../oscu_client'

RSpec.describe 'Phase 4 OSCU redacted collection examples (synthetic only)' do
  fixture = JSON.parse(File.read(File.expand_path('../../../contracts/fixtures/phase4-oscu-examples.json', __dir__)))
  operations = fixture.fetch('operations')
  writes = operations.select { |op| op.fetch('mutates') }

  def build_fixture_client(transport)
    KraPin::DirectOscuClient.new(consumer_key: 'fixture-key', consumer_secret: 'fixture-secret',
                                 app_id: 'fixture-app-id', transport: transport)
  end

  def context_for(operation)
    operation.fetch('headers').reject { |name| name == 'apigee_app_id' }
             .to_h { |name| [name, "fixture-#{name}"] }
  end

  def fixture_transport(calls, operation_result = {status: 200, body: '{"fixture":true}'})
    lambda do |url, headers, body, timeout, method|
      calls << {url: url, headers: headers, body: body, timeout: timeout, method: method}
      if url == KraPin::DirectOscuClient::TOKEN_URL
        {status: 200, body: '{"access_token":"fixture-token","expires_in":3600}'}
      else
        raise operation_result if operation_result.is_a?(Exception)
        operation_result
      end
    end
  end

  it 'covers exactly all 23 documented example operations and 11 write operations' do
    expect(fixture.fetch('scope')).to eq('offline-example-shape-only')
    expect(operations.map { |op| op.fetch('id') }.uniq.length).to eq(23)
    expect(writes.length).to eq(11)
    expect(build_fixture_client(->(*) { raise 'unexpected fixture transport' }).operations.keys.sort)
      .to eq(operations.map { |op| op.fetch('id') }.sort)
    insurance = operations.find { |op| op['id'] == 'branch-insurance-information' }
    # This key is example evidence transcribed from a malformed raw collection
    # body. Do not interpret the normalized fixture as a validated wire schema.
    expect(insurance.fetch('raw_json_valid')).to be false
    expect(insurance.fetch('payload')).to include('isrccCd')
  end

  operations.each do |op|
    it "forwards complete synthetic example for #{op.fetch('id')} preserving method, path, headers and JSON shape" do
      calls = []
      client = build_fixture_client(fixture_transport(calls))
      manifest = client.operations.fetch(op.fetch('id'))
      %w[method path headers mutates].each { |field| expect(manifest.fetch(field)).to eq(op.fetch(field)) }
      context = context_for(op)
      result = client.invoke(op.fetch('id'), op.fetch('payload'), context, confirm_mutation: op.fetch('mutates'))
      expect(result).to eq({'fixture' => true})
      expect(calls.length).to eq(2)
      token = calls.first
      expect(token).to include(url: KraPin::DirectOscuClient::TOKEN_URL, method: 'GET', body: nil)
      expect(token[:headers]['Authorization']).to eq("Basic #{Base64.strict_encode64('fixture-key:fixture-secret')}")
      actual = calls.last
      expect(actual).to include(url: fixture.fetch('base_url') + op.fetch('path'), method: op.fetch('method'))
      expect(JSON.parse(actual[:body])).to eq(op.fetch('payload'))
      expect(actual[:headers]).to eq(context.merge('apigee_app_id' => 'fixture-app-id',
        'Authorization' => 'Bearer fixture-token', 'Accept' => 'application/json', 'Content-Type' => 'application/json'))
    end
  end

  writes.each do |op|
    it "requires confirmation before any synthetic transport for #{op.fetch('id')}" do
      calls = []
      client = build_fixture_client(fixture_transport(calls))
      expect do
        client.invoke(op.fetch('id'), op.fetch('payload'), context_for(op))
      end.to raise_error(ArgumentError, /confirmation/)
      expect(calls).to be_empty
    end

    it "does not replay #{op.fetch('id')} on unverified HTTP or malformed outcomes" do
      [
        {status: 301, body: '{}'}, {status: 401, body: '{}'}, {status: 422, body: '{}'},
        {status: 429, body: '{}'}, {status: 503, body: '{}'}, {status: 200, body: ''},
        {status: 200, body: 'malformed'}, IOError.new('synthetic failure')
      ].each do |failure|
        calls = []
        client = build_fixture_client(fixture_transport(calls, failure))
        expect do
          client.invoke(op.fetch('id'), op.fetch('payload'), context_for(op), confirm_mutation: true)
        end.to raise_error(KraPin::OscuError) { |error| expect(error.outcome_unknown).to be true }
        expect(calls.map { |call| call[:method] }).to eq(%w[GET POST])
        expect(calls.last[:url]).to eq(fixture.fetch('base_url') + op.fetch('path'))
      end
    end
  end
end
