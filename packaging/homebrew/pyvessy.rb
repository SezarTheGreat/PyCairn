class Pyvessy < Formula
  desc "Interactive TUI & CLI dashboard for Python virtual environments and dependencies"
  homepage "https://github.com/SezarTheGreat/pyvessy"
  version "0.1.0"
  license "MIT"

  on_macos do
    on_arm do
      url "https://github.com/SezarTheGreat/pyvessy/releases/download/v#{version}/pyvessy-#{version}-macos-arm64.tar.gz"
      sha256 "REPLACE_WITH_SHA256_MACOS_ARM64"
    end
    on_intel do
      url "https://github.com/SezarTheGreat/pyvessy/releases/download/v#{version}/pyvessy-#{version}-macos-x86_64.tar.gz"
      sha256 "REPLACE_WITH_SHA256_MACOS_X86_64"
    end
  end

  on_linux do
    on_intel do
      url "https://github.com/SezarTheGreat/pyvessy/releases/download/v#{version}/pyvessy-#{version}-linux-x86_64.tar.gz"
      sha256 "REPLACE_WITH_SHA256_LINUX_X86_64"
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
