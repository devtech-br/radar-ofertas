# Radar de ofertas — DEV & TECH Ofertas

Lê canais públicos de ofertas, filtra o nicho do canal, junta repetidas e posta
no @devtechbr_ofertas pelo bot. Roda no GitHub Actions de 15 em 15 minutos, das 8h às 23h (repo privado: cabe nos 2.000 min/mês grátis).

## Regras (config.json)
- Até 2 posts por hora (`max_per_hour`), no máximo 1 normal por rodada.
- Super ofertas (`super_offers`) saem sempre, mesmo passando do limite.
- Prioridade: hardware primeiro (`priority`), depois desconto.
- Links dos outros canais nunca são repostados: o radar abre o link, acha o produto
  na loja e posta o link limpo (sem rastreio nem afiliado de terceiros).
- `affiliate_enabled`: quando virar `true`, os posts ganham `#anuncio`
  e a função `affiliate()` em radar.py passa a gerar o nosso link.

## Secrets do repositório (Settings → Secrets and variables → Actions)
- `TELEGRAM_BOT_TOKEN`: token do bot.
- `SOURCES`: canais de referência separados por vírgula (ficam em segredo, fora do código).

## Ligar e desligar
Variável `RADAR_ATIVO` (aba Variables, ao lado dos Secrets): `true` liga as rodadas
automáticas; qualquer outro valor, ou apagar a variável, desliga. É o botão de emergência.

## Testar
Actions → radar-ofertas → Run workflow → deixe "Só simular" marcado.
O log mostra as candidatas e o post que sairia, sem postar nada.

## Rodar local
    SOURCES="canal1,canal2" python radar.py --dry-run --ignore-hours --lookback 240

## Rodar numa máquina virtual (de 5 em 5 minutos)
Na máquina (Debian/Ubuntu), com um token do GitHub só de leitura deste repositório:

    git clone https://SEU_TOKEN@github.com/devtech-br/radar-ofertas.git radar && sudo bash radar/setup_vm.sh

O script pede o token do bot e os canais de referência, cria um timer do systemd e
faz `git pull` antes de cada rodada. Depois que estiver rodando, desligue o cron-job.org
para não ter duas máquinas postando.
