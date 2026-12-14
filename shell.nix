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
    pkgs.rustfmt
    pkgs.clippy
    pkgs.perl
    pkgs.qemu-user
  ];
  OPENSSL_SOURCE = pkgs.srcOnly pkgs.openssl;
  CRYPTOGAMS_SOURCE = pkgs.fetchFromGitHub {
    owner = "dot-asm";
    repo = "cryptogams";
    rev = "4acc4a308eab6049d1cf1c7ba61b353a36ce0e2d";
    sha256 = "1bx4sxkjjmw8dqbyjp130236bq5vl9ink3kyp7xzkhi6illzl69w";
  };
}
