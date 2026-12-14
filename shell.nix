let
  pkgs = import (fetchTarball {
    url = "https://github.com/NixOS/nixpkgs/archive/a349d4b3ce421fa2a68b233bf13609665ebf0884.tar.gz";
    sha256 = "1xmp76sdbga06xqd9vallq5d8jscg8hsrqnfiyk6qpl2jz47a8qa";
  }) { };
in
pkgs.mkShell {
  packages = [
    pkgs.uv
    pkgs.python313
    pkgs.py-spy
    pkgs.nginx
    pkgs.curl
    pkgs.cargo
    pkgs.rustc
    pkgs.maturin
    pkgs.pkg-config
    pkgs.openssl
    pkgs.cmake
    pkgs.perl
    pkgs.qemu-user
  ];
  OPENSSL_SOURCE = pkgs.srcOnly pkgs.openssl;
}
