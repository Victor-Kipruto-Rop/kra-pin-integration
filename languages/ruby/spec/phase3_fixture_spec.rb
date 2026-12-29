require 'stringio'
require_relative '../phase3_fixture'

RSpec.describe KraPin::Phase3Fixture do
  let(:valid_env) do
    {
      'KRA_PHASE3_FIXTURE' => '1', 'KRA_PHASE3_HOST' => '127.0.0.1',
      'KRA_PHASE3_PORT' => '5432', 'KRA_PHASE3_DATABASE' => 'kra_phase3_fixture',
      'KRA_PHASE3_USER' => 'fixture_dispatch_login', 'KRA_PHASE3_PASSWORD' => 'opaque-fixture-only'
    }
  end
  let(:digest) { 'a' * 64 }
  let(:dispatch) do
    {
      'action' => 'dispatch', 'credential' => digest, 'operation' => 'kra:fixture-read',
      'context' => digest, 'purpose' => digest, 'idem_key' => nil,
      'fingerprint' => nil, 'ticket' => nil
    }
  end
  let(:finish) do
    {'action' => 'finish', 'tenant' => digest, 'operation' => 'oscu:fixture-save',
     'idem_key' => digest, 'ticket' => digest, 'state' => 'unknown'}
  end

  it 'allows only an explicitly opted-in loopback isolated role and database' do
    expect(described_class.config(valid_env)).to include(host: '127.0.0.1', hostaddr: '127.0.0.1', port: '5432',
                                                          dbname: 'kra_phase3_fixture', user: 'fixture_dispatch_login')
    {
      'KRA_PHASE3_FIXTURE' => '0', 'KRA_PHASE3_HOST' => 'localhost',
      'KRA_PHASE3_PORT' => '0', 'KRA_PHASE3_DATABASE' => 'postgres',
      'KRA_PHASE3_USER' => 'postgres', 'KRA_PHASE3_PASSWORD' => '',
      'PGHOSTADDR' => '192.0.2.1', 'PGSERVICE' => 'external', 'PGOPTIONS' => '-c role=postgres'
    }.each do |key, value|
      expect { described_class.config(valid_env.merge(key => value)) }.to raise_error(described_class::Invalid)
    end
    expect { described_class.config(valid_env.reject { |key, _| key == 'KRA_PHASE3_PASSWORD' }) }
      .to raise_error(described_class::Invalid)
  end

  it 'strictly validates dispatch and finish shapes including read null triplet' do
    expect(described_class.parse(dispatch.to_json)).to eq(dispatch)
    expect(described_class.parse(dispatch.merge('idem_key' => digest, 'fingerprint' => digest, 'ticket' => digest).to_json))
      .to include('ticket' => digest)
    expect(described_class.parse(finish.to_json)).to eq(finish)
    [
      dispatch.merge('credential' => digest.upcase), dispatch.merge('operation' => 'kra:injection;'),
      dispatch.merge('idem_key' => digest), dispatch.merge('extra' => true), finish.merge('state' => 'pending'),
      finish.merge('ticket' => nil), dispatch.reject { |key, _| key == 'ticket' }
    ].each do |request|
      expect { described_class.parse(request.to_json) }.to raise_error(described_class::Invalid)
    end
  end

  it 'rejects malformed, duplicate, non-object, oversized and invalid UTF-8 NDJSON' do
    ['{"action":"dispatch","action":"finish"}', '[]', '{"foo":NaN}', "{\"foo\":\"\xFF\"}".b,
     'a' * (described_class::MAX_LINE_BYTES + 1)].each do |line|
      expect { described_class.parse(line) }.to raise_error(described_class::Invalid)
    end
  end

  it 'uses fixed SQL with parameters and returns only controlled dispatch projection' do
    connection = double('connection')
    result = double('result', ntuples: 1)
    expect(result).to receive(:[]).with(0).and_return({'decision' => 'authorized', 'tenant' => digest})
    expect(result).to receive(:clear)
    expect(connection).to receive(:exec_params).with(described_class::DISPATCH_SQL,
       [digest, 'kra:fixture-read', digest, digest, nil, nil, nil]).and_return(result)
    expect(described_class.execute(connection, dispatch)).to eq({'decision' => 'authorized', 'tenant' => digest})
  end

  it 'uses finish parameters and decodes only a boolean result' do
    connection = double('connection')
    result = double('result', ntuples: 1)
    expect(result).to receive(:[]).with(0).and_return({'finished' => 't'})
    expect(result).to receive(:clear)
    expect(connection).to receive(:exec_params).with(described_class::FINISH_SQL,
       [digest, 'oscu:fixture-save', digest, digest, 'unknown']).and_return(result)
    expect(described_class.execute(connection, finish)).to eq({'finished' => true})
  end

  it 'rejects unknown database decision or invalid tenant projection' do
    [
      {'decision' => 'unrecognized', 'tenant' => nil}, {'decision' => 'authorized', 'tenant' => nil},
      {'decision' => 'denied', 'tenant' => digest}
    ].each do |row|
      connection = double('connection')
      result = double('result', ntuples: 1)
      allow(result).to receive(:[]).with(0).and_return(row)
      allow(result).to receive(:clear)
      allow(connection).to receive(:exec_params).and_return(result)
      expect { described_class.execute(connection, dispatch) }.to raise_error(described_class::Unavailable)
    end
  end

  it 'returns generic invalid NDJSON without connecting on malformed input or fixture config' do
    input = StringIO.new('x' * (described_class::MAX_LINE_BYTES + 10) + "\n" + dispatch.to_json + "\n")
    output = StringIO.new
    described_class.cli(input: input, output: output, env: {})
    expect(output.string.lines.map { |line| JSON.parse(line) }).to eq([{'error' => 'invalid'}, {'error' => 'invalid'}])
  end
  it 'accepts the exact payload size with LF but rejects oversize or unterminated frames before DB access' do
    exact = dispatch.to_json.ljust(described_class::MAX_LINE_BYTES)
    expect(described_class.parse(exact)).to eq(dispatch)
    connect = double('connection')
    expect(described_class).to receive(:connect).with(valid_env).once.and_return(connect)
    expect(described_class).to receive(:execute).with(connect, dispatch).once.and_return({'decision' => 'denied', 'tenant' => nil})
    expect(connect).to receive(:close).once
    output = StringIO.new
    described_class.cli(
      input: StringIO.new(exact + "\n" + exact + " \n" + dispatch.to_json),
      output: output, env: valid_env
    )
    expect(output.string.lines.map { |line| JSON.parse(line) }).to eq([
      {'decision' => 'denied', 'tenant' => nil}, {'error' => 'invalid'}, {'error' => 'invalid'}
    ])
  end

  it 'requires valid UTF-8 password bytes and never connects for invalid config or malformed frames' do
    ['x' * 4097, "\xFF".b, "abc\0def"].each do |password|
      expect { described_class.config(valid_env.merge('KRA_PHASE3_PASSWORD' => password)) }
        .to raise_error(described_class::Invalid)
    end
    expect(described_class.config(valid_env.merge('KRA_PHASE3_PASSWORD' => 'x' * 4096))).to include(password: 'x' * 4096)
    expect(described_class).not_to receive(:connect)
    output = StringIO.new
    described_class.cli(input: StringIO.new(dispatch.to_json + "\n{broken}\n"), output: output, env: {})
    expect(output.string.lines.map { |line| JSON.parse(line) }).to eq([{'error' => 'invalid'}, {'error' => 'invalid'}])
  end
end
