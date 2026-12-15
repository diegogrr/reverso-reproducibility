#!/usr/bin/env bash
# Retrieve TCP traces outside the checkout. See docs/environment.md.
set -u
B=rsync://m1856124@dataserv.ub.tum.de/m1856124
N="${PARALELO:-8}"
K="${LISTAS:-$((N * 8))}"
DEST="${1:?supply a new directory outside the repository}"
[ $# -gt 0 ] && shift
[ $# -gt 0 ] || set -- tcp

RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
case "$(realpath -m "$DEST")/" in
  "$RAIZ"/*) echo "destino dentro do repositorio: $DEST" >&2; exit 2 ;;
esac
command -v rsync > /dev/null || { echo "rsync ausente; rode no Ubuntu do WSL" >&2; exit 2; }
LISTAS="$DEST/listas"
mkdir -p "$LISTAS" "$DEST/logs"
LOG="$DEST/download.log"
log() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) $*" | tee -a "$LOG"; }

# "size path" of every file under $1 that the filter keeps. rsync names the
# entries from the last component of $1, so the parent path is put back.
listar() {
  local pai
  pai="$(dirname "$1")/"
  [ "$pai" = "./" ] && pai=""
  rsync --no-motd -r --list-only "$B/$1" < /dev/null |
    awk -v pai="$pai" '$1 !~ /^d/ && $5 ~ /\.csv$|(^|\/)info\.txt$|\.log$/ {
      gsub(",", "", $2); print $2, pai $5 }'
}

# One list: network failures retried up to 5 times, then the SHA-512 check of
# its files. --chmod keeps the files writable: the server's are read-only,
# which on a Windows drive would set the read-only attribute and break resumed
# copies.
baixar_lista() {
  local id="$1" lista="$LISTAS/l$1.txt" llog="$DEST/logs/lista_$1.log" n rc=0 sha
  for n in 1 2 3 4 5; do
    rsync -t --partial --timeout=300 --chmod=D755,F644 --info=name1,stats2 \
      --files-from="$lista" "$B/" "$DEST/" >> "$llog" 2>&1
    rc=$?
    case $rc in
      5|10|12|30|35) log "lista $id: tentativa $n falhou, exit=$rc"; sleep 60 ;;
      *) break ;;
    esac
  done
  awk 'NR == FNR { quero["./" $0]; next } ($2 in quero)' "$lista" \
    "$DEST/Checksums.sha512" > "$LISTAS/l$id.sha512"
  if (cd "$DEST" && sha512sum -c --quiet "$LISTAS/l$id.sha512") >> "$llog" 2>&1; then
    sha="ok"
  else
    sha="FALHOU"
    [ $rc -eq 0 ] && rc=1
  fi
  log "lista $id: exit=$rc; $(wc -l < "$lista") arquivos, $(wc -l < "$LISTAS/l$id.sha512") com SHA-512, conferencia $sha"
  return $rc
}

log "INICIO destino=$DEST caminhos=$* conexoes=$N listas=$K ($(rsync --version | head -1))"
rsync -t --timeout=300 --chmod=F644 "$B/Checksums.sha512" "$DEST/" >> "$LOG" 2>&1 \
  || { log "ERRO: Checksums.sha512 nao baixado"; exit 1; }

: > "$LISTAS/inventario.txt"
for p in "$@"; do
  listar "$p" >> "$LISTAS/inventario.txt" || { log "ERRO: listagem de $p"; exit 1; }
done
log "inventario: $(wc -l < "$LISTAS/inventario.txt") arquivos, $(awk '{ s += $1 } END { printf "%.2f", s / 1e9 }' "$LISTAS/inventario.txt") GB"

# Largest file first to the least loaded list. rsync sorts each list itself,
# so the order inside a list does not matter.
rm -f "$LISTAS"/[lwa]*.txt "$LISTAS"/*.sha512 "$LISTAS"/*.tmp
sort -k1,1nr "$LISTAS/inventario.txt" | awk -v n="$K" -v dir="$LISTAS" '{
  m = 0; for (i = 1; i < n; i++) if (carga[i] < carga[m]) m = i
  carga[m] += $1
  print $2 > (dir "/l" sprintf("%03d", m) ".txt") }'

# The pool: at most N lists at a time; each finished list frees a connection.
ativos=0
st=0
for l in "$LISTAS"/l*.txt; do
  id="$(basename "$l" .txt)"
  if [ "$ativos" -ge "$N" ]; then
    wait -n || st=1
    ativos=$((ativos - 1))
  fi
  baixar_lista "${id#l}" &
  ativos=$((ativos + 1))
done
while [ "$ativos" -gt 0 ]; do
  wait -n || st=1
  ativos=$((ativos - 1))
done
log "FIM exit=$st; ocupa $(du -sh "$DEST" | cut -f1)"
exit $st
