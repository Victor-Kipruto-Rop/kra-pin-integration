require_relative '../offline_review'

RSpec.describe KraPin::OfflineReview do
  vectors = JSON.parse(File.read(File.expand_path('../../../contracts/fixtures/phase2-vectors.json', __dir__)))
  raise 'Unexpected fixture corpus' unless vectors['synthetic_only'] == true && vectors['version'] == described_class::VERSION

  vectors.fetch('vectors').each do |vector|
    it "matches shared vector #{vector.fetch('id')}" do
      expect(described_class.evaluate_fixture(vector.fetch('service'), vector.fetch('request_json'),
                                             vector.fetch('http_status'), vector.fetch('response_json')))
        .to eq(vector.fetch('expected'))
    end
  end

  {
    'duplicate members' => '{"k":1,"k":2}',
    'non-object JSON' => '[]',
    'Infinity' => '{"k":Infinity}',
    'oversized body' => '{' + (' ' * 65_536) + '}',
    'invalid UTF-8' => "\xFF".b
  }.each do |name, raw|
    it "rejects malformed JSON: #{name}" do
      expect { described_class.decode(raw) }.to raise_error(described_class::InvalidFixture)
    end
  end
end
