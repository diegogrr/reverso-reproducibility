# Do artigo às amostras

Execute `python reproduce.py` na raiz e abra a pasta indicada depois de `Reports`. A tabela usa as legendas e as seções da versão de 13/12/2026. A Figura 3 é do estudo de Rochet. A Figura 1 é a do artigo de Silva.

| Local no artigo | Evidência e cálculo | Relatório em `audit-output/run-…/` |
| --- | --- | --- |
| §3, condições de chegada | `metricas-reordenacao.py` refaz as 13 ordens e compara as contagens com os registros PILOT das execuções de 06/12 | `metrics.txt`, `intercalada.csv` |
| §4.1, reprodução da Figura 3.a | `analisar-figura3a.py` reúne B3 e L por perfil. As faixas incluem Peek e ZC, usando a mediana e a média do Criterion | `window-performance.txt`, `window-default.txt` |
| §4.1, contenção e energia | O mesmo script separa L, C e E pelo inventário `diagnostico-3a_20261209T031835Z/execucoes.tsv`. As duas execuções de agosto estão na linha de base | `contention.txt`, `baseline.txt` |
| §4.1, Figuras 3.b e 3.c | `analisar-criterion.py` lê os perfis originais e os controles. `auditoria-item5/bench.py` recalcula as três médias de redução de tempo na varredura | `baseline.txt`, `independent.txt` |
| §4.2, custos de preservação e de chegada | `analisar-item3.py` calcula custos em 06/12. `conferir-item3.py` confere estimadores, efeito da ordem e modelos | `intercalada.txt`, `estimators.txt` |
| §4.2, retenção de 4 a 30 posições | `analisar-trilha-b.py` lê B2. `auditoria-item5/bench.py` calcula o contraste pareado e os erros de previsão a partir das amostras | `battery.md`, `independent.txt` |
| §4.3, QP3 | Primeira passagem da média por zero nas inversões B2, réplicas sem passagem, sinais por execução e limite de preservação | `battery.md`, `independent.txt`, `bound.txt` |
| §4.3, comparação de métodos | 06/12, sementes 1 e 2 em blocos, semente 3 mista, séries Criterion por ordem. Em 08/12, B1 e B2 com dispersão dos tempos de B1 | `intercalada.csv`, `serie.csv`, `estimators.txt`, `widths.txt`, `battery.md` |
| §4.3, réplica EC2 | `frente-aws/analisar-aws.py` verifica E1 e E2 por máquina. A referência histórica de agosto na seção E2 é diagnóstica. Para o artigo use B3 e L | `aws.md`, `aws-intercalada.csv` |
| §4.4, cenários | Faixa sintética do firewall. Projeções Starlink pelos modelos por chegada e por abertura, por sentido e controle de congestionamento | `scenarios.txt`, `starlink.md` |
| §4.4, empates e extrapolação | `reproduce.py` combina as contagens por transferência com os custos recalculados de 06/12. Com `--traces`, `auditoria-item5/traces.py` refaz as contagens a partir dos registros originais | `scenarios.txt`, opcionalmente `traces.txt` |
| Figura 1, painéis a–d | `item5/dados-figura1.py` usa o novo `trilha-b.csv` e os percentis de `item3/starlink.csv`. Os painéis a–c usam performance e o painel d compara os dois perfis | `figura1-dados.tex`, `figure.txt`, `figure.tex`, `figura1.tex` |

## Como localizar uma execução

Todos os scripts da tabela estão em `projeto/`. No CSV de 06/12, a coluna `rodada` indica a pasta em `resultados/`. Para a bateria de 08/12, cruze o identificador B1–B4 com a coluna `pasta` de `resultados/bateria-trilha-b_20261208T234920Z/execucoes.tsv`. Na réplica, use `resultados-aws/<instancia>/<rodada>/`. A letra do pseudônimo corresponde à última letra da zona. Os dados das duas CPUs são analisados separadamente.

Cada `ambiente.txt` identifica CPU, compilação, revisão do quiceh, modo de execução e estado de saída. No Criterion, `criterion/<grupo>/<variante>/<condição>/new/sample.json` contém os vetores `times` e `iters`. O tempo por iteração em ns é a divisão termo a termo. `estimates.json` contém as estimativas do Criterion. No modo intercalado, `amostras.csv` registra rodada, posição, repetição, condição, variante e tempo em ns. `ambiente-aws.txt` acrescenta os contadores da CPU e a verificação do binário.

## Escopo da conferência

O pacote conserva as amostras, os metadados técnicos e as linhas de validação PILOT usadas no cálculo. Omite cópias duplicadas do Criterion, gráficos automáticos, logs operacionais e identificadores das instâncias, das imagens de máquina e do ambiente de trabalho. Os hashes dos binários e das imagens Docker foram preservados. Os scripts de análise mantêm seus nomes e a hierarquia original para que os caminhos relativos continuem válidos.

`SHA256SUMS` identifica os arquivos do pacote de reprodução com quebras de linha LF. A verificação compara os quatro CSVs por linha e coluna, com tolerâncias absoluta e relativa de 10⁻⁹ para números, e exige igualdade dos dados da figura. As estatísticas complementares ficam nos relatórios para conferência com o texto. O teste não valida automaticamente a interpretação científica, a origem dos dados externos nem todas as frases do artigo.
