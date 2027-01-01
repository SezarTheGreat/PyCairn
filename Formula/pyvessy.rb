class Pyvessy < Formula
  desc "Interactive TUI & CLI dashboard for Python virtual environments and dependencies"
  homepage "https://github.com/SezarTheGreat/pyvessy"
  version "0.1.4"
  license "MIT"

  on_macos do
    on_arm do
      url "https://github.com/SezarTheGreat/pyvessy/releases/download/v#{version}/pyvessy-#{version}-macos-arm64.tar.gz"
      sha256 "608101117e5de7091f9ec31617ff997a43d3de82a5adb753c369b8cf5abdd4ff"
    end
  end

  on_linux do
    on_intel do
      url "https://github.com/SezarTheGreat/pyvessy/releases/download/v#{version}/pyvessy-#{version}-linux-x86_64.tar.gz"
      sha256 "ac255cacec2d74850c379cdcdba690243822ae41e8ecc486feeedda9a4b2e4a6"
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
