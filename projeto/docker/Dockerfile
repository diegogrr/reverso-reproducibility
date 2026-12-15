# ---------------------------------------------------------------------------
# Harness de benchmark do quiceh (QUIC VReverso) — imagem reproduzivel.
#
# Motivo de existir: o Dockerfile do proprio repositorio quiceh serve as
# aplicacoes de interoperabilidade em modo DEBUG e fixa rust:1.66, anterior ao
# minimo 1.82 exigido pelo Cargo.toml do projeto. Nao serve para medicao.
# Esta imagem compila as tres suites de benchmark nos dois perfis prescritos
# pelo REPRODUCE.md dos autores (default/ThinLTO e performance/fat LTO).
#
# Cadeia de dependencias nao documentada pelo artefato (ver docs/environment.md):
# cmake, libclang, runtime do LLVM e headers builtin do clang. Todos os quatro
# vem dos pacotes Debian abaixo; bindgen e exigido pelos DOIS backends
# criptograficos (aws-lc, padrao, e boringssl-boring-crate).
# ---------------------------------------------------------------------------
ARG RUST_VERSION=1.98
FROM rust:${RUST_VERSION}-bookworm

# Commit fixado: branch protocol_reverso, 25/08/2026 (ver docs/environment.md)
ARG QUICEH_COMMIT=afa5481451330460b3a4450b957b377d1573d44a
ARG QUICEH_REPO=https://github.com/UNamur-PSLab/quiceh.git

# --- Camada 1: dependencias de sistema (cara, raramente muda) --------------
RUN apt-get update && apt-get install -y --no-install-recommends \
        cmake \
        clang \
        libclang-dev \
        llvm-dev \
        build-essential \
        pkg-config \
        git \
        ca-certificates \
        iproute2 \
        iputils-ping \
        gnuplot-nox \
        python3 \
        python3-numpy \
        python3-scipy \
        python3-matplotlib \
        jq \
        bc \
        util-linux \
    && rm -rf /var/lib/apt/lists/*

# --- Camada 2: codigo-fonte no commit fixado -------------------------------
WORKDIR /opt
RUN git clone --filter=blob:none "${QUICEH_REPO}" quiceh \
    && cd quiceh \
    && git checkout "${QUICEH_COMMIT}" \
    && git rev-parse HEAD > /opt/QUICEH_COMMIT.txt \
    && git log -1 --format=%ci > /opt/QUICEH_DATE.txt

WORKDIR /opt/quiceh

# --- Camada 3: compilacao das suites, uma camada por combinacao ------------
# Separadas de proposito: se uma falhar, as anteriores permanecem em cache.
# Fig. 3a do artigo — o resultado de manchete (~30%), nos dois perfis.
RUN cargo bench --bench initial_cwin_bench --no-run
RUN cargo bench --bench initial_cwin_bench --profile performance --no-run
# Fig. 3b — varredura de tamanho de IO (foi a suite medida no notebook 1).
RUN cargo bench --bench quic_benchmarks --no-run
# Fig. 3c — HTTP/3, nos dois perfis.
RUN cargo bench --bench h3_benchmarks --no-run
RUN cargo bench --bench h3_benchmarks --profile performance --no-run

# --- Camada 4: runner ------------------------------------------------------
COPY run-bench.sh /usr/local/bin/run-bench
RUN chmod +x /usr/local/bin/run-bench

ENV CARGO_TERM_COLOR=never
ENTRYPOINT ["/usr/local/bin/run-bench"]
