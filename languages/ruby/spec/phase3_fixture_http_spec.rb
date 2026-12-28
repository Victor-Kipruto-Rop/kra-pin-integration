require 'stringio'
require 'rack/mock'
require_relative '../app'
require_relative '../phase3_fixture_http'

RSpec.describe KraPin::Phase3FixtureHttp do
  let(:env) do
    {
      'KRA_PHASE3_FIXTURE' => '1', 'KRA_PHASE3_HTTP' => '1', 'KRA_PHASE3_HOST' => '127.0.0.1',
      'KRA_PHASE3_PORT' => '5432', 'KRA_PHASE3_DATABASE' => 'kra_phase3_fixture',
      'KRA_PHASE3_USER' => 'fixture_dispatch_login', 'KRA_PHASE3_PASSWORD' => 'opaque',
      'KRA_PHASE3_HTTP_PORT' => '12345', 'KRA_PHASE3_EFFECT_PORT' => '12346',
      'KRA_PHASE3_HMAC_KEY' => '1' * 64, 'KRA_PHASE3_EFFECT_TOKEN' => '2' * 64
    }
  end
  let(:controller) { described_class.new(env) }
  let(:app) { Rack::MockRequest.new(KraPinApp.new(fixture_control: controller)) }
  let(:key) { 'fixture-key-' + ('a' * 64) }
  let(:payload) do
    {'subject' => 'fixture-subject', 'branch' => 'fixture-branch', 'device' => 'fixture-device',
     'purpose' => 'fixture-purpose', 'value' => 'fixture-value'}
  end
  let(:body) { {'consent' => true, 'payload' => payload}.to_json }
  let(:tenant) { 'b' * 64 }
  let(:read_path) { '/v1/kra/pin-checker-by-pin' }
  let(:write_path) { '/v1/kra/nil-return-filing' }
  let(:idem) { 'fixture-idempotency-12345' }

  def post(path, raw_body, raw_key = key, raw_idem = nil)
    options = {:input => raw_body, 'CONTENT_TYPE' => 'application/json'}
    options['HTTP_X_API_KEY'] = raw_key if raw_key
    options['HTTP_IDEMPOTENCY_KEY'] = raw_idem if raw_idem
    app.post(path, options)
  end

  def digest(domain, *parts)
    OpenSSL::HMAC.hexdigest('SHA256', [env['KRA_PHASE3_HMAC_KEY']].pack('H*'),
      (['kra-http-fixture-v1', domain] + parts).join("\0"))
  end

  it 'gates config and rejects public environment activation without injection' do
    expect { described_class.new(env.merge('KRA_PHASE3_HTTP' => '0')) }.to raise_error(KraPin::Phase3Fixture::Invalid)
    expect { described_class.new(env.merge('KRA_PHASE3_EFFECT_PORT' => 'localhost')) }.to raise_error(KraPin::Phase3Fixture::Invalid)
    expect { described_class.new(env.merge('KRA_PHASE3_HMAC_KEY' => 'anything')) }.to raise_error(KraPin::Phase3Fixture::Invalid)
    overrides = env.merge('KRA_ENVIRONMENT' => 'sandbox', 'KRA_MOCK' => 'true', 'PROXY_API_KEYS' => 'ordinary-test-key')
    previous = overrides.keys.to_h { |name| [name, ENV[name]] }
    begin
      ENV.update(overrides)
      ordinary_app = Rack::MockRequest.new(KraPinApp.new)
      expect(ordinary_app.post(read_path, input: body, 'HTTP_X_API_KEY' => key).status).to eq(401)
    ensure
      previous.each { |name, value| ENV[name] = value }
    end
  end

  it 'rejects malformed and unauthorized inputs before database or effect' do
    expect(KraPin::Phase3Fixture).not_to receive(:connect)
    expect(controller).not_to receive(:effect)
    expect(post(read_path, body, nil).status).to eq(401)
    expect(post(read_path, body, key + ',' + key).status).to eq(401)
    expect(post(read_path, '{"consent":true,"consent":true}').status).to eq(422)
    expect(post(read_path, 'x' * 8193).status).to eq(422)
    expect(post(read_path, {'payload' => payload}.to_json).status).to eq(400)
    expect(post(read_path, {'consent' => false, 'payload' => payload}.to_json).status).to eq(400)
    expect(post(read_path, {'consent' => true, 'payload' => payload.merge('subject' => 123)}.to_json).status).to eq(422)
    expect(post(write_path, body).status).to eq(400)
    expect(post(write_path, body, key, idem + ',' + idem).status).to eq(400)
    expect(post('/v1/kra/authorization', body).status).to eq(404)
  end

  it 'uses HMAC digests and nullable read triad before effect; no raw values reach DB' do
    connection = double('connection')
    expect(KraPin::Phase3Fixture).to receive(:connect).and_return(connection)
    expect(KraPin::Phase3Fixture).to receive(:execute).with(connection, {
      'action' => 'dispatch', 'credential' => digest('credential', key), 'operation' => "kra:#{described_class::READ_SERVICE}",
      'context' => digest('context', *payload.values_at('subject', 'branch', 'device')),
      'purpose' => digest('purpose', payload['purpose']), 'idem_key' => nil, 'fingerprint' => nil, 'ticket' => nil
    }).ordered.and_return({'decision' => 'authorized', 'tenant' => tenant})
    expect(controller).to receive(:effect).with('read').ordered.and_return(true)
    expect(connection).to receive(:close)
    result = post(read_path, body)
    expect(result.status).to eq(200)
    expect(result['cache-control']).to eq('no-store')
    expect(JSON.parse(result.body)).to eq({'status' => 'fixture_read', 'mock' => true})
  end

  it 'reserves write, calls effect once, and records only an unknown outcome on uncertainty' do
    connection = double('connection')
    expect(KraPin::Phase3Fixture).to receive(:connect).and_return(connection)
    expect(SecureRandom).to receive(:hex).with(32).and_return('c' * 64)
    ticket = digest('ticket', 'c' * 64)
    expect(KraPin::Phase3Fixture).to receive(:execute).with(connection, {
      'action' => 'dispatch', 'credential' => digest('credential', key), 'operation' => "kra:#{described_class::WRITE_SERVICE}",
      'context' => digest('context', *payload.values_at('subject', 'branch', 'device')),
      'purpose' => digest('purpose', payload['purpose']), 'idem_key' => digest('idem', idem),
      'fingerprint' => digest('fingerprint', *payload.values_at('subject', 'branch', 'device', 'purpose'), 'fixture-uncertain'),
      'ticket' => ticket
    }).ordered.and_return({'decision' => 'reserved', 'tenant' => tenant})
    expect(controller).to receive(:effect).with('write').once.ordered.and_return(true)
    expect(KraPin::Phase3Fixture).to receive(:execute).with(connection, {
      'action' => 'finish', 'tenant' => tenant, 'operation' => "kra:#{described_class::WRITE_SERVICE}",
      'idem_key' => digest('idem', idem), 'ticket' => ticket, 'state' => 'unknown'
    }).ordered.and_return({'finished' => true})
    expect(connection).to receive(:close)
    result = post(write_path, {'consent' => true, 'payload' => payload.merge('value' => 'fixture-uncertain')}.to_json, key, idem)
    expect(result.status).to eq(502)
    expect(JSON.parse(result.body)).to eq({'error' => 'outcome_unknown'})
  end

  it 'never calls effect for denial, replay or unresolved outcomes' do
    expect(controller).not_to receive(:effect)
    {
      'denied' => 403, 'unauthenticated' => 401, 'rate-limited' => 429, 'conflict' => 409,
      'pending' => 409, 'unknown' => 409, 'reconciled-not-applied' => 409, 'invalid-idempotency' => 400,
      'completed' => 200, 'reconciled-applied' => 200
    }.each do |decision, status|
      connection = double('connection')
      expect(KraPin::Phase3Fixture).to receive(:connect).and_return(connection)
      expect(KraPin::Phase3Fixture).to receive(:execute).once.and_return({'decision' => decision, 'tenant' => tenant})
      expect(connection).to receive(:close)
      result = post(write_path, body, key, idem)
      expect(result.status).to eq(status)
      expect(result['retry-after']).to eq('60') if decision == 'rate-limited'
    end
  end
end
