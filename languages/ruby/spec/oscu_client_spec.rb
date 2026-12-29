require_relative '../oscu_client'

RSpec.describe KraPin::DirectOscuClient do
  def build_client(transport = ->(*) { raise "unexpected synthetic request" })
    KraPin::DirectOscuClient.new(
      consumer_key: 'key',
      consumer_secret: 'secret',
      app_id: 'app',
      transport: transport
    )
  end

  it 'rejects default network transport' do
    expect { build_client(nil) }.to raise_error(ArgumentError, /synthetic/)
  end

  it 'loads all 23 operations from the packaged manifest' do
    expect(build_client.operations.size).to eq(23)
  end

  it 'rejects unknown operations before network access' do
    called = false
    client = build_client(->(*) { called = true })
    expect { client.invoke('not-real', {}, {}) }.to raise_error(ArgumentError, /Unknown OSCU/)
    expect(called).to be false
  end

  it 'requires explicit confirmation for mutating operations' do
    called = false
    client = build_client(->(*) { called = true })
    expect { client.invoke('save-item', {}, { 'tin' => 'P1', 'bhfId' => '00', 'cmcKey' => 'x' }) }.to raise_error(ArgumentError, /confirmation/)
    expect(called).to be false
  end

  it 'uses the fixed sandbox token and operation URLs with bearer authentication' do
    calls = []
    transport = lambda do |url, headers, body, timeout, method|
      calls << [url, headers, body, timeout, method]
      if url.include?('/v1/token/generate')
        { status: 200, body: '{"access_token":"token","expires_in":3600}' }
      else
        { status: 200, body: '{"ok":true}' }
      end
    end
    client = build_client(transport)
    expect(client.invoke('branch-list', {}, { 'tin' => 'P123', 'bhfId' => '00', 'cmcKey' => 'ctx' })).to eq({ 'ok' => true })
    expect(calls[0][0]).to eq('https://sbx.kra.go.ke/v1/token/generate?grant_type=client_credentials')
    expect(calls[1][0]).to eq('https://sbx.kra.go.ke/etims-oscu/api/v1/branchList')
    expect(calls[1][1]['Authorization']).to eq('Bearer token')
    expect(calls.map(&:last)).to eq(%w[GET POST])
  end

  it 'marks mutating server errors and malformed responses as unknown outcomes' do
    [
      { status: 503, body: '{"error":"temporary"}' },
      { status: 200, body: 'not-json' }
    ].each do |operation_response|
      transport = lambda do |url, _headers, _body, _timeout, _method|
        if url.include?('/v1/token/generate')
          { status: 200, body: '{"access_token":"token","expires_in":3600}' }
        else
          operation_response
        end
      end
      client = build_client(transport)
      expect do
        client.invoke('save-item', { 'itemCd' => 'item-1' },
                      { 'tin' => 'P1', 'bhfId' => '00', 'cmcKey' => 'ctx' },
                      confirm_mutation: true)
      end.to raise_error(KraPin::OscuError) { |error|
        expect(error.code).to eq('oscu_outcome_unknown')
        expect(error.outcome_unknown).to be true
      }
    end
  end

  it 'does not automatically replay any mutation on timeout, server failure, invalid or oversized reply' do
    outcomes = [
      RuntimeError.new('fixture transport failed'),
      { status: 503, body: '{}' },
      { status: 200, body: 'bad json' },
      { status: 200, body: '' },
      { status: 200, body: 'a' * (KraPin::DirectOscuClient::MAX_RESPONSE_BYTES + 1) },
      { status: '200', body: '{}' }
    ]
    outcomes.each do |fault|
      calls = []
      transport = lambda do |url, *_args|
        calls << url
        if url.include?('/v1/token/generate')
          { status: 200, body: '{"access_token":"fixture-token","expires_in":3600}' }
        else
          raise fault if fault.is_a?(Exception)
          fault
        end
      end
      expect do
        build_client(transport).invoke('save-item', {}, { 'tin' => 'P1', 'bhfId' => '00', 'cmcKey' => 'ctx' },
                                       confirm_mutation: true)
      end.to raise_error(KraPin::OscuError) { |error| expect(error.outcome_unknown).to be true }
      expect(calls.length).to eq(2)
    end
  end

  it 'rejects oversized payloads and malformed tenant context before requesting tokens' do
    client = build_client
    ctx = { 'tin' => 'P1', 'bhfId' => '00', 'cmcKey' => 'ctx' }
    expect do
      client.invoke('save-item', { 'itemCd' => 'a' * KraPin::DirectOscuClient::MAX_REQUEST_BYTES },
                    ctx, confirm_mutation: true)
    end.to raise_error(ArgumentError, /size limit/)
    expect do
      client.invoke('save-item', {}, ctx.merge('tin' => 123), confirm_mutation: true)
    end.to raise_error(ArgumentError, /invalid required OSCU context/)
  end

  it 'rejects invalid token response shapes before contacting an operation' do
    calls = []
    client = build_client(lambda do |url, *_args|
      calls << url
      { status: 200, body: '["not a token"]' }
    end)
    expect do
      client.invoke('branch-list', {}, { 'tin' => 'P1', 'bhfId' => '00', 'cmcKey' => 'ctx' })
    end.to raise_error(KraPin::OscuError) { |error| expect(error.code).to eq('oscu_auth_failed') }
    expect(calls).to eq([KraPin::DirectOscuClient::TOKEN_URL])
  end
end
