{ pkgs ? import <nixpkgs> {}, ... }:

let
  python = pkgs.python314.withPackages (ps: with ps; [
    fastapi
    uvicorn
    pydantic-settings
    sqlalchemy
    alembic
    psycopg
    pgvector
    argon2-cffi
    httpx
    websockets
    ijson
    fastembed
    opencv4
    numpy
    pillow
    rapidocr-onnxruntime
  ]);
in
pkgs.mkShell
{
  packages = with pkgs; [nodejs_24 python pipenv];
  shellHook = ''
    unset LD_LIBRARY_PATH
  '';
}
