#!/usr/bin/env bash
# Executa uma suite de benchmark do quiceh no container e guarda o resultado.
#
#   bash projeto/medir.sh initial_cwin_bench
#   bash projeto/medir.sh initial_cwin_bench performance
#   bash projeto/medir.sh quic_benchmarks
#
# Item 3 (imagem quiceh-bench:item3-serie, Dockerfile.item3):
#   bash projeto/medir.sh quic_item3 performance validate
#   bash projeto/medir.sh quic_item3 performance series            # VReverso primeiro
#   ITEM3_FIRST=v1 bash projeto/medir.sh quic_item3 performance series
#   ITEM3_SEED=1 bash projeto/medir.sh quic_item3 performance interleaved
#   (ITEM3_ROUNDS rodadas, 5000 por omissao, cada sorteio repetido
#   ITEM3_REPEAT vezes seguidas, 1 por omissao; ITEM3_GROUP=variante mede, em
#   cada rodada, um bloco por variante, e misto sorteia tudo junto;
#   amostras.csv na pasta da rodada)
#
# Antes de medir: feche o navegador e demais aplicacoes. O REPRODUCE.md exige
# maquina ociosa, e este ambiente nao permite fixar a frequencia da CPU
# (ver docs/environment.md), o que torna a ociosidade ainda mais importante do que
# no protocolo original.
#
# A imagem fornece a toolchain e os binarios ja compilados; o protocolo de
# medicao vem daqui, montado por cima. Assim ajustar o runner nao exige
# reconstruir 2 GB de imagem.
set -euo pipefail
SUITE="${1:?uso: medir.sh <suite> [perfil] [modo do item 3]}"
PROFILE="${2:-default}"
MODE="${3:-}"
CORE="${CORE:-0}"
IMG="${IMG:-quiceh-bench:v1}"
if [[ -n "$MODE" ]]; then
  case "$SUITE:$MODE" in
    quic_item3:validate|quic_item3:control|quic_item3:series|quic_item3:interleaved|quic_benchmarks:control) ;;
    *) echo "Unsupported pilot suite/mode: $SUITE:$MODE" >&2; exit 2 ;;
  esac
  # The controls of 06/12 used quiceh-bench:item3-piloto and the Criterion
  # series quiceh-bench:item3-serie (see ambiente.txt). The interleaved mode
  # came later, in a new build of the same Dockerfile.item3.
  case "$MODE" in
    interleaved) IMG="${ITEM3_IMAGE:-quiceh-bench:item3-intercalado}" ;;
    *)           IMG="${ITEM3_IMAGE:-quiceh-bench:item3-serie}" ;;
  esac
fi
# Item 3 conditions, in order (syntax in projeto/docker/item3/pilot.rs,
# Order::parse). ITEM3_FIRST=v1 measures QUIC v1 before VReverso.
ITEM3_SERIES="${ITEM3_SERIES:-ordered,swap-1,swap-3,swap-8,swap-17,swap-39,rev-2,hold-1x16,hold-2x16,hold-4x16,hold-8x16,rev-4,rev-13}"
ITEM3_FIRST="${ITEM3_FIRST:-v3}"
ITEM3_ROUNDS="${ITEM3_ROUNDS:-5000}"
ITEM3_REPEAT="${ITEM3_REPEAT:-1}"
ITEM3_GROUP="${ITEM3_GROUP:-variante}"
ITEM3_SEED="${ITEM3_SEED:-1}"
case "$ITEM3_FIRST" in v1|v3) ;; *) echo "ITEM3_FIRST must be v1 or v3" >&2; exit 2 ;; esac
RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# Docker Desktop needs a native host path, including for Git Bash /tmp.
if [[ "$OSTYPE" == msys* ]]; then RAIZ="$(cd "$RAIZ" && pwd -W)"; fi
case "${RUNNER:-run-bench.sh}" in
  run-bench.sh|control/run-bench.sh|series/run-bench.sh) ;;
  *) echo "Unknown benchmark runner" >&2; exit 2 ;;
esac
mkdir -p "${RAIZ}/new-runs"

# --- Measurement lock ---------------------------------------------------------
# A second measurement refuses to start while locked. A battery
# that holds the lock across its runs exports TRAVA_MEDICAO_DONA with the
# lock's path, and the runs it starts leave the lock alone.
if [[ -d "${RAIZ}/.git" ]]; then
  TRAVA="${RAIZ}/.git/medicao.lock"
else
  TRAVA="${RAIZ}/medicao.lock"
fi
if [[ "${TRAVA_MEDICAO_DONA:-}" != "${TRAVA}" ]]; then
  if ! ( set -o noclobber
         echo "medir.sh, pid $$, desde $(date -u +%Y-%m-%dT%H:%M:%SZ): $*" > "${TRAVA}" ) 2>/dev/null; then
    echo "ABORTADO: trava de medicao presente em ${TRAVA}:" >&2
    cat "${TRAVA}" >&2 2>/dev/null || true
    echo "  Outra medicao em curso? Se nao houver, apague a trava a mao." >&2
    exit 3
  fi
  trap 'rm -f "${TRAVA}"' EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM
fi

# Git Bash/MSYS reescreve argumentos que parecem caminhos POSIX: sem isto,
# "-e OUTDIR=/resultados" chega ao container como
# "OUTDIR=C:/Program Files/Git/resultados" e o resultado se perde num
# container efemero. Descoberto na primeira execucao.
export MSYS_NO_PATHCONV=1
export MSYS2_ARG_CONV_EXCL='*'

# --- Guarda de ociosidade -------------------------------------------------
# O REPRODUCE.md exige maquina ociosa. Isto virou verificacao, e nao conselho,
# depois de uma medicao perdida: um `docker build` interrompido pelo cliente
# CONTINUA compilando dentro do daemon. A medicao rodou com a VM saturada e
# teve de ser descartada -- contencao de cache e queda do boost multicore
# aparecem como tempo de CPU real, e a metrica CPUTime nao filtra isso.
#
# O criterio e o percentual OCIOSO da CPU, nao o loadavg: nesta VM o Docker
# Desktop mantem loadavg perto de 3 mesmo com 81% de CPU ociosa (I/O do vhdx
# em estado D entra na conta), o que tornava um limiar por loadavg inutilmente
# restritivo. Medimos duas amostras de 1 s e usamos a segunda.
IDLE_MIN="${IDLE_MIN:-98}"     # percentual minimo de CPU ociosa exigido
ESPERA="${ESPERA:-300}"        # quanto tempo aceitamos esperar assentar

ocioso() {
  docker run --rm --pid=host alpine:latest \
    sh -c 'top -b -n2 -d1 2>/dev/null | grep "^CPU" | tail -1' 2>/dev/null \
    | sed -n 's/.*[^0-9]\([0-9]\+\)% idle.*/\1/p'
}

IDLE="$(ocioso)"
ESPERADO=0
while [ -n "${IDLE}" ] && [ "${IDLE}" -lt "${IDLE_MIN}" ]; do
  if [ "${ESPERADO}" -ge "${ESPERA}" ]; then
    echo "ABORTADO: CPU da VM com apenas ${IDLE}% ociosa (minimo ${IDLE_MIN}%)," >&2
    echo "          apos ${ESPERA}s de espera. A medicao nao seria valida." >&2
    echo "  Inspecione: docker run --rm --pid=host alpine top -b -n1 | head -12" >&2
    echo "  Para medir assim mesmo (nao recomendado): FORCE=1 bash projeto/medir.sh ..." >&2
    [ "${FORCE:-0}" = "1" ] && break || exit 1
  fi
  echo "aguardando a VM assentar: ${IDLE}% ocioso < ${IDLE_MIN}% (${ESPERADO}/${ESPERA}s)"
  sleep 30
  ESPERADO=$((ESPERADO + 30))
  IDLE="$(ocioso)"
done
echo "CPU da VM: ${IDLE:-?}% ociosa (minimo ${IDLE_MIN}%) -- prosseguindo"

EXTRA_ENV=()
if [[ -n "$MODE" ]]; then
  [[ -n "$IDLE" ]] || { echo "Missing CPU idle reading" >&2; exit 1; }
  IMAGE_ID="$(docker image inspect --format '{{.Id}}' "$IMG")"
  EXTRA_ENV=(-e "ITEM3_IMAGE_ID=$IMAGE_ID" -e "ITEM3_IDLE=$IDLE")
  # Never in control mode: ITEM3_SERIES switches the suite to the series.
  case "$MODE" in
    validate) EXTRA_ENV+=(-e "ITEM3_SERIES=$ITEM3_SERIES") ;;
    series)   EXTRA_ENV+=(-e "ITEM3_SERIES=$ITEM3_SERIES" -e "ITEM3_FIRST=$ITEM3_FIRST") ;;
    interleaved)
      EXTRA_ENV+=(-e "ITEM3_SERIES=$ITEM3_SERIES" -e "ITEM3_ROUNDS=$ITEM3_ROUNDS"
                  -e "ITEM3_REPEAT=$ITEM3_REPEAT" -e "ITEM3_GROUP=$ITEM3_GROUP"
                  -e "ITEM3_SEED=$ITEM3_SEED") ;;
  esac
fi
# Not exec: the lock has to go away when the run ends.
set +e
docker run --rm \
  --cpuset-cpus="${CORE}" \
  -e CORE="${CORE}" "${EXTRA_ENV[@]}" \
  -e OUTDIR=/resultados \
  -v "${RAIZ}/new-runs:/resultados" \
  -v "${RAIZ}/projeto/docker/${RUNNER:-run-bench.sh}:/usr/local/bin/run-bench:ro" \
  --entrypoint bash \
  "${IMG}" /usr/local/bin/run-bench "${SUITE}" "${PROFILE}" "${MODE}"
STATUS=$?
set -e
exit "${STATUS}"
