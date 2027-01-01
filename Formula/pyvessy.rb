class Pyvessy < Formula
  desc "Interactive TUI & CLI dashboard for Python virtual environments and dependencies"
  homepage "https://github.com/SezarTheGreat/pyvessy"
  version "0.1.3"
  license "MIT"

  on_macos do
    on_arm do
      url "https://github.com/SezarTheGreat/pyvessy/releases/download/v#{version}/pyvessy-#{version}-macos-arm64.tar.gz"
      sha256 "282ae0d9089f4971173047d252477934107a5bd63047d6e51cbae95061736fad"
    end
  end

  on_linux do
    on_intel do
      url "https://github.com/SezarTheGreat/pyvessy/releases/download/v#{version}/pyvessy-#{version}-linux-x86_64.tar.gz"
      sha256 "437d3cac0e87d9cb35ea2ea9e713efba5782eccbe499f2c5c1bdc61ebbddfa62"
    end
  end

  def install
    libexec.install Dir["*"]
    bin.install_symlink libexec/"pyvessy.bin" => "pyvessy"
    bin.install_symlink libexec/"pyvessy.bin" => "pvs"
  end

  test do
    assert_match version.to_s, shell_output("#{bin}/pyvessy --version")
  end
end
