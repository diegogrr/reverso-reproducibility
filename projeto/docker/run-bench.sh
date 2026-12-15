#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# Executa uma suite de benchmark do quiceh seguindo o protocolo do REPRODUCE.md
# dos autores, registrando junto o ambiente em que a medicao foi feita.
#
#   run-bench <suite> [perfil] [modo]
#
# Variaveis: CORE (default 0), OUTDIR (default /resultados), RUN_TAG.
# Modos do item 3 (validate, control, series, interleaved): ver projeto/medir.sh.
#
# Por que NAO usamos `cargo bench` aqui: o Docker normaliza os mtimes ao gravar
# as camadas, e o cargo faz fingerprint por mtime — resultado, ele recompila a
# suite inteira a cada execucao, dentro de um container efemero, jogando fora as
# camadas que a imagem pre-compilou. Chamamos o binario do Criterion direto:
# nao recompila, nao depende do estado do cargo e a medicao comeca na hora.
# ---------------------------------------------------------------------------
set -euo pipefail

SUITE="${1:?uso: run-bench <suite> [perfil] [modo]}"
PROFILE="${2:-default}"
MODE="${3:-}"
CORE="${CORE:-0}"
OUTDIR="${OUTDIR:-/resultados}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
# Item 3: the series run name carries the variant measured first.
case "$MODE" in
  series)      RUN_MODE="series-${ITEM3_FIRST:?}" ;;
  interleaved) RUN_MODE="interleaved-s${ITEM3_SEED:?}" ;;
  *)           RUN_MODE="$MODE" ;;
esac
RUN_TAG="${RUN_TAG:-${SUITE}_${PROFILE}_${RUN_MODE:+${RUN_MODE}_}${STAMP}}"
DEST="${OUTDIR}/${RUN_TAG}"
mkdir -p "${DEST}"

# O `cargo bench` sem --profile usa o perfil `bench`, que grava em target/release.
case "${PROFILE}" in
  default|bench|release) TDIR=release ;;
  *)                     TDIR="${PROFILE}" ;;
esac

# O bench abre examples/cert.crt por caminho relativo: o CWD tem de ser a raiz
# do pacote quiceh, nao a do workspace.
cd /opt/quiceh/quiceh

ARGS=(--bench)
case "$MODE" in
  validate) export ITEM3_VALIDATE=1 ;;
  control) ARGS+=('/(13500|202500)$' --noplot) ;;
  series) ARGS+=(--noplot) ;;
  # Criterion stays out: the suite times its own interleaved rounds and
  # writes one line per flight to ITEM3_OUT.
  interleaved) export ITEM3_ROUNDS="${ITEM3_ROUNDS:?}" ITEM3_REPEAT="${ITEM3_REPEAT:?}" ITEM3_GROUP="${ITEM3_GROUP:?}" ITEM3_OUT="${DEST}/amostras.csv" ;;
  "") ;;
  *) echo "Unknown pilot mode: $MODE" >&2; exit 2 ;;
esac
BIN="$(find "/opt/quiceh/target/${TDIR}/deps" -maxdepth 1 -type f -executable \
        -name "${SUITE}-*" ! -name '*.d' -printf '%T@ %p\n' 2>/dev/null \
      | sort -rn | head -1 | cut -d' ' -f2-)"
if [ -z "${BIN}" ]; then
  echo "ERRO: binario de ${SUITE} nao encontrado em target/${TDIR}/deps" >&2
  echo "      perfis compilados: $(ls /opt/quiceh/target 2>/dev/null | tr '\n' ' ')" >&2
  exit 1
fi

# --- 1. Registro do ambiente ----------------------------------------------
# Regra do projeto: valor absoluto sem a maquina anexada nao significa nada.
{
  echo "# Ambiente da medicao"
  echo
  echo "data_utc: ${STAMP}"
  echo "suite: ${SUITE}"
  echo "perfil: ${PROFILE} (target/${TDIR})"
  echo "binario: ${BIN}"
  echo "taskset_core: ${CORE}"
  echo
  echo "## CPU"
  grep -m1 '^model name' /proc/cpuinfo | sed 's/^/  /' || true
  echo "  nucleos_visiveis_no_cgroup: $(nproc)"
  echo "  cpus_online_no_host: $(cat /sys/devices/system/cpu/online 2>/dev/null || echo '?')"
  echo
  echo "## Frequencia"
  if [ -d /sys/devices/system/cpu/cpu0/cpufreq ]; then
    echo "  governor: $(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor 2>/dev/null || echo '?')"
  else
    echo "  cpufreq: AUSENTE — o passo 1 do REPRODUCE.md (cpupower frequency-set)"
    echo "           NAO e executavel neste ambiente. Limitacao declarada."
    echo "           Mitigacao: a metrica do Criterion aqui e TEMPO DE CPU"
    echo "           (with_measurement(CPUTime)), nao tempo de parede."
  fi
  echo
  echo "## Kernel e toolchain"
  echo "  kernel: $(uname -r)"
  echo "  rustc: $(rustc --version)"
  echo "  cmake: $(cmake --version | head -1)"
  echo "  clang: $(clang --version | head -1)"
  echo
  echo "## Artefato"
  echo "  repo: github.com/frochet/quiceh"
  echo "  commit: $(cat /opt/QUICEH_COMMIT.txt)"
  echo "  commit_data: $(cat /opt/QUICEH_DATE.txt)"
  echo
  echo "## Amostragem"
  if [[ "$MODE" == validate ]]; then
    echo "  validacao funcional com trace, sem cronometragem"
  elif [[ "$MODE" == interleaved ]]; then
    echo "  rodadas intercaladas fora do Criterion: em cada rodada, um voo de cada"
    echo "  condicao com cada variante, em ordem sorteada; relogio CPUTime (ProcessTime)"
  else
  echo "  fixada no codigo da suite: sample_size(5000), measurement_time(1s)"
  echo "  nenhum parametro de amostragem e passado na linha de comando"
  fi
  if [[ -n "$MODE" ]]; then
    echo "modo_item3: $MODE"
    echo "imagem: ${ITEM3_IMAGE_ID:?}"
    echo "cpu_ociosa_antes_pct: ${ITEM3_IDLE:?}"
    echo "args: ${ARGS[*]}"
    # item3-piloto carries item3-bench.patch; item3-serie, item3-cargo.patch.
    sha256sum /tmp/item3-*.patch benches/quic_item3.rs benches/item3/pilot.rs "$BIN"
    case "$MODE" in
      control)
        echo "ordem: VReverso, v1; condicao: em ordem; descarte inicial: 13500; alvo: 202500" ;;
      series)
        echo "primeira_variante: ${ITEM3_FIRST}"
        echo "condicoes: warmup (13500, descartada), ${ITEM3_SERIES:?}"
        echo "volume_por_condicao: 202500" ;;
      interleaved)
        echo "semente: ${ITEM3_SEED}"
        echo "rodadas: ${ITEM3_ROUNDS}"
        echo "repeticoes_por_sorteio: ${ITEM3_REPEAT}"
        echo "agrupamento: ${ITEM3_GROUP}"
        echo "condicoes: ${ITEM3_SERIES:?}"
        echo "volume_por_condicao: 202500" ;;
      validate)
        echo "condicoes: ${ITEM3_SERIES:-padrao do pilot.rs}" ;;
    esac
  fi
} > "${DEST}/ambiente.txt"

echo "=== Ambiente ==="
cat "${DEST}/ambiente.txt"

# --- 2. Execucao -----------------------------------------------------------
# CRITERION_HOME faz o Criterion gravar direto no volume montado.
export CRITERION_HOME="${DEST}/criterion"
mkdir -p "${CRITERION_HOME}"

echo
echo "=== taskset -c ${CORE} ${BIN} ${ARGS[*]}"
START=$(date +%s)
set +e
taskset -c "${CORE}" "${BIN}" "${ARGS[@]}" 2>&1 | tee "${DEST}/bench.log"
STATUS=${PIPESTATUS[0]}
set -e
END=$(date +%s)
{
  echo "duracao_s: $((END-START))"
  echo "exit_status: ${STATUS}"
} >> "${DEST}/ambiente.txt"

echo
echo "=== Resultados em ${DEST} (duracao $((END-START))s, status ${STATUS})"
exit "${STATUS}"
