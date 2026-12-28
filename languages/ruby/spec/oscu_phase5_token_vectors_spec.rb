# frozen_string_literal: true
require_relative '../oscu_client'

RSpec.describe 'Shared Phase 5 OSCU token vectors (synthetic only)' do
  fixture = JSON.parse(File.read(File.expand_path('../../../contracts/fixtures/phase5-oscu-token-vectors.json', __dir__)))
  vectors = fixture.fetch('cases')
  raise 'Unexpected token fixture' unless fixture.fetch('scope') == 'synthetic-token-fixture-only'

  it 'covers all 57 exact raw token responses, including 9 accepted' do
    expect(vectors.length).to eq(57)
    expect(vectors.count { |vector| vector.fetch('accepted') }).to eq(9)
  end

  vectors.each do |vector|
    it "matches token vector #{vector.fetch('id')} through the real SDK" do
      calls = []
      transport = lambda do |url, headers, body, _timeout, method|
        calls << [url, headers, body, method]
        if url == KraPin::DirectOscuClient::TOKEN_URL
          {status: vector.fetch('http_status'), body: vector.fetch('body')}
        else
          {status: 200, body: '{"synthetic":true}'}
        end
      end
      client = KraPin::DirectOscuClient.new(consumer_key: 'fixture-key', consumer_secret: 'fixture-secret',
                                           app_id: 'fixture-app-id', transport: transport)
      context = {'tin' => 'fixture-tin', 'bhfId' => 'fixture-branch', 'cmcKey' => 'fixture-cmc'}
      if vector.fetch('accepted')
        expect(client.invoke('branch-list', {}, context)).to eq({'synthetic' => true})
        expect(calls.map(&:last)).to eq(%w[GET POST])
        expect(calls.last[1]['Authorization']).to eq("Bearer #{JSON.parse(vector.fetch('body')).fetch('access_token')}")
      else
        expect { client.invoke('branch-list', {}, context) }.to raise_error(KraPin::OscuError) do |error|
          expect(error.code).to eq('oscu_auth_failed')
          expect(error.outcome_unknown).to be false
        end
        expect(calls.map(&:last)).to eq(['GET'])
      end
    end
  end
end
