# frozen_string_literal: true

require_relative 'app'
require_relative 'phase3_fixture_http'
require 'rackup/handler/webrick'

begin
  controller = KraPin::Phase3FixtureHttp.new
  app = KraPinApp.new(fixture_control: controller)
  Rackup::Handler::WEBrick.run(app, Host: '127.0.0.1', Port: controller.http_port,
                                AccessLog: [], Logger: WEBrick::Log.new(File::NULL), RequestTimeout: 10) do |server|
    %w[INT TERM].each { |signal| Signal.trap(signal) { server.shutdown } }
  end
rescue StandardError, LoadError
  # Exit generic and without logging credentials, requests or database errors.
  exit 1
end
