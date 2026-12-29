require 'stringio'
ENV['PROXY_API_KEYS'] ||= 'ci-test-key'
ENV['KRA_MOCK'] ||= 'true'
ENV['KRA_ENVIRONMENT'] ||= 'sandbox'
ENV['REQUIRE_CONSENT'] ||= 'true'
require_relative '../app'
RSpec.describe KraPinApp do
 it 'declares all 22 catalog services' do
  expect(SERVICE_MUTATES.size).to eq(22)
 end

 it 'returns a health response' do
  status,headers,body=KraPinApp.new.call({'REQUEST_METHOD'=>'GET','PATH_INFO'=>'/health'})
  expect(status).to eq(200);expect(headers['content-type']).to include('application/json');expect(body.join).to include('"status":"ok"')
 end
end

RSpec.describe KraPinApp do
 it 'requires consent and idempotency for mutating catalog operations' do
  app=KraPinApp.new
  call=->(id,body,idem=nil){env={'REQUEST_METHOD'=>'POST','PATH_INFO'=>"/v1/kra/#{id}",'HTTP_X_API_KEY'=>'ci-test-key','rack.input'=>StringIO.new(body)};env['HTTP_IDEMPOTENCY_KEY']=idem if idem;app.call(env)}
  expect(call.call('pin-checker-by-pin',JSON.generate(consent:false,payload:{})).first).to eq(400)
  expect(call.call('nil-return-filing',JSON.generate(consent:true,payload:{})).first).to eq(400)
  expect(call.call('pin-checker-by-pin',JSON.generate(consent:true,payload:{})).first).to eq(501)
 end
end

RSpec.describe 'Ruby release safety gates' do
  def with_config(overrides)
    keys = overrides.keys
    previous = keys.to_h { |key| [key, ENV[key]] }
    overrides.each { |key, value| ENV[key] = value }
    yield
  ensure
    previous.each { |key, value| ENV[key] = value }
  end

  def request(app, service, body, key: 'ci-test-key', idem: nil)
    env = {'REQUEST_METHOD' => 'POST', 'PATH_INFO' => service,
           'CONTENT_TYPE' => 'application/json', 'HTTP_X_API_KEY' => key,
           'rack.input' => StringIO.new(body), 'HTTP_IDEMPOTENCY_KEY' => idem}
    app.call(env)
  end

  it 'denies production at startup' do
    with_config('KRA_ENVIRONMENT' => 'production') do
      expect { KraPinApp.new }.to raise_error(/Production is disabled/)
    end
  end

  it 'requires literal consent even if an inherited setting requests bypass' do
    with_config('REQUIRE_CONSENT' => 'false') do
      expect(request(KraPinApp.new, '/v1/pin/verify', '{"pin":"A000000000B"}').first).to eq(400)
    end
  end

  it 'returns only the synthetic PIN result with no-store headers' do
    result = request(KraPinApp.new, '/v1/pin/verify', '{"pin":"A000000000B","consent":true}')
    expect(result.first).to eq(200)
    expect(result[1]['cache-control']).to eq('no-store')
    expect(JSON.parse(result[2].join)).to include('found' => true, 'mock' => true, 'raw' => nil)
  end

  it 'rejects malformed, oversized and non-string identifier requests' do
    app = KraPinApp.new
    expect(request(app, '/v1/pin/verify', '{broken').first).to eq(422)
    expect(request(app, '/v1/pin/verify', 'x' * 65_537).first).to eq(413)
    expect(request(app, '/v1/pin/verify', '{"pin":123456789,"consent":true}').first).to eq(422)
  end

  it 'requires explicit scope for sandbox live configuration and gates taxpayer and mutation calls before upstream I/O' do
    key = 'test-live-key-' + ('a' * 32)
    scopes = {Digest::SHA256.hexdigest(key) => %w[pin-checker-by-pin nil-return-filing]}
    with_config('KRA_MOCK' => 'false', 'PROXY_API_KEYS' => key,
                'KRA_PIN_CONSUMER_KEY' => 'synthetic', 'KRA_PIN_CONSUMER_SECRET' => 'synthetic',
                'PROXY_API_KEY_SCOPES_JSON' => '{}') do
      expect { KraPinApp.new }.to raise_error(/explicit service scope/)
      ENV['PROXY_API_KEY_SCOPES_JSON'] = JSON.generate(scopes)
      app = KraPinApp.new
      expect(Net::HTTP).not_to receive(:start)
      expect(request(app, '/v1/kra/pin-checker-by-id', '{"payload":{},"consent":true}', key: key).first).to eq(403)
      expect(request(app, '/v1/kra/nil-return-filing', '{"payload":{},"consent":true}', key: key, idem: 'synthetic-key-0123').first).to eq(501)
      expect(request(app, '/v1/pin/verify', '{"pin":"A000000000B","consent":true}', key: key).first).to eq(501)
      expect(request(app, '/v1/kra/pin-checker-by-pin', '{"payload":{},"consent":true}', key: key).first).to eq(501)
    end
  end
end
