# frozen_string_literal: true
require_relative '../oscu_client'

RSpec.describe 'OSCU synthetic OAuth lifecycle' do
  let(:context) { {'tin' => 'fixture-tin', 'bhfId' => 'fixture-branch', 'cmcKey' => 'fixture-cmc'} }
  let(:token_url) { KraPin::DirectOscuClient::TOKEN_URL }

  def build_fixture_client(token_responses, operation_responses, calls)
    transport = lambda do |url, headers, body, _timeout, method|
      calls << [url, headers, body, method]
      responses = url == KraPin::DirectOscuClient::TOKEN_URL ? token_responses : operation_responses
      result = responses.shift
      raise result if result.is_a?(Exception)
      raise 'unexpected extra synthetic call' if result.nil?
      result
    end
    KraPin::DirectOscuClient.new(consumer_key: 'fixture-key', consumer_secret: 'fixture-secret',
                                 app_id: 'fixture-app', transport: transport)
  end

  def token(value, ttl)
    {status: 200, body: JSON.generate(access_token: value, expires_in: ttl)}
  end

  def ok
    {status: 200, body: '{"fixture":true}'}
  end

  it 'caches a valid token for subsequent independent calls and accepts documented local integer/string TTL shapes' do
    calls = []
    client = build_fixture_client([token('fixture-one', '300')], [ok, ok], calls)
    allow(client).to receive(:monotonic_time).and_return(1000.0, 1100.0)
    2.times { expect(client.invoke('branch-list', {}, context)).to eq({'fixture' => true}) }
    expect(calls.map(&:last)).to eq(%w[GET POST POST])
    expect(calls.drop(1).map { |entry| entry[1]['Authorization'] }).to eq(['Bearer fixture-one'] * 2)
  end

  it 'refreshes short TTL without reissuing the previous operation' do
    calls = []
    client = build_fixture_client([token('fixture-short', 1), token('fixture-refresh', 300)], [ok, ok], calls)
    allow(client).to receive(:monotonic_time).and_return(1000.0, 1000.1)
    2.times { client.invoke('branch-list', {}, context) }
    expect(calls.map(&:last)).to eq(%w[GET POST GET POST])
    expect([calls[1][1]['Authorization'], calls[3][1]['Authorization']]).to eq(['Bearer fixture-short', 'Bearer fixture-refresh'])
  end

  it 'caps a valid long TTL at 3600 seconds and refreshes conservatively by the 60-second margin' do
    calls = []
    client = build_fixture_client([token('fixture-capped', 86400), token('fixture-refresh', 300)], [ok, ok, ok], calls)
    allow(client).to receive(:monotonic_time).and_return(1000.0, 4539.0, 4540.0)
    3.times { client.invoke('branch-list', {}, context) }
    expect(calls.map(&:last)).to eq(%w[GET POST POST GET POST])
    expect(calls[2][1]['Authorization']).to eq('Bearer fixture-capped')
    expect(calls[4][1]['Authorization']).to eq('Bearer fixture-refresh')
  end

  [['branch-list', false, 'oscu_request_rejected'], ['save-item', true, 'oscu_outcome_unknown']].each do |op, mutation, error_code|
    it "invalidates a 401 for #{op} without replaying the failed operation" do
      calls = []
      client = build_fixture_client([token('fixture-one', 3600), token('fixture-two', 3600)],
                                    [{status: 401, body: '{}'}, ok], calls)
      expect { client.invoke(op, {}, context, confirm_mutation: mutation) }
        .to raise_error(KraPin::OscuError) do |error|
          expect(error.code).to eq(error_code)
          expect(error.outcome_unknown).to eq(mutation)
        end
      expect(calls.map(&:last)).to eq(%w[GET POST])
      # Caller explicitly issues a distinct read, not an automatic mutation replay.
      client.invoke('branch-list', {}, context)
      expect(calls.map(&:last)).to eq(%w[GET POST GET POST])
      expect(calls.last[1]['Authorization']).to eq('Bearer fixture-two')
    end
  end

  it 'rejects malformed/missing/oversized tokens and noncanonical or out-of-range TTL before any operation' do
    invalid_responses = [
      {status: 401, body: '{}'}, {status: 500, body: '{}'}, IOError.new('fixture auth failure'),
      {status: 200, body: 'bad json'}, {status: 200, body: '[]'}, {status: 200, body: '{}'},
      {status: 200, body: '{"access_token":"fixture"}'},
      {status: 200, body: '{"expires_in":3600}'},
      {status: 200, body: '{"access_token":"fixture","access_token":"duplicate","expires_in":3600}'},
      {status: 200, body: '{"access_token":"fixture","expires_in":3600,"expires_in":1}'},
      {status: 200, body: "{\"access_token\":\"\xFF\",\"expires_in\":3600}".b},
      token(nil, 300), token(15, 300), token('', 300), token('fixture token', 300),
      token("fixture\r\n", 300), token('fixture:token', 300), token('fixture=token', 300),
      token('a' * 4097, 300),
      token('fixture', nil), token('fixture', 0), token('fixture', -1), token('fixture', 86401),
      token('fixture', 1.5), token('fixture', true), token('fixture', ''), token('fixture', '01'),
      token('fixture', ' 1'), token('fixture', '+1'), token('fixture', '1.5'), token('fixture', '0'),
      token('fixture', '86401'), token('fixture', '1e2')
    ]
    invalid_responses.each do |response|
      calls = []
      client = build_fixture_client([response], [], calls)
      expect { client.invoke('branch-list', {}, context) }.to raise_error(KraPin::OscuError) do |error|
        expect(error.code).to eq('oscu_auth_failed')
        expect(error.outcome_unknown).to be false
      end
      expect(calls.map(&:last)).to eq(['GET'])
    end
  end

  it 'accepts the exact maximum valid bearer length and padding characters' do
    calls = []
    bearer = ('a' * 4088) + '._~+/-=='
    expect(bearer.bytesize).to eq(4096)
    client = build_fixture_client([token(bearer, '86400')], [ok], calls)
    expect(client.invoke('branch-list', {}, context)).to eq({'fixture' => true})
    expect(calls.last[1]['Authorization']).to eq("Bearer #{bearer}")
  end

  it 'does not reuse the stale token after a failed refresh' do
    calls = []
    client = build_fixture_client([token('fixture-stale', 1), {status: 401, body: '{}'}, token('fixture-new', 3600)], [ok, ok], calls)
    client.invoke('branch-list', {}, context)
    expect { client.invoke('branch-list', {}, context) }.to raise_error(KraPin::OscuError) { |error| expect(error.code).to eq('oscu_auth_failed') }
    expect(calls.map(&:last)).to eq(%w[GET POST GET])
    client.invoke('branch-list', {}, context)
    expect(calls.map(&:last)).to eq(%w[GET POST GET GET POST])
    expect(calls.last[1]['Authorization']).to eq('Bearer fixture-new')
  end
end
