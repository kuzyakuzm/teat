# Semi-manual OSINT holder finder

Автоматизация вашего метода (только публичные данные, без спама и «серых» схем):

1. Берёт топ холдеров токена.
2. Считает USD value и фильтрует `>= min-usd`.
3. Для каждого адреса делает OSINT-обогащение:
   - ENS
   - OpenSea профиль
   - Snapshot активность
   - Lens профиль
   - Google dork ссылки для ручной проверки
4. Выгружает `.json` и `.csv`.

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
```

## Usage

### Ethereum / Arbitrum / Base

```bash
export SCAN_API_KEY="your_scan_key"
python osint_holder_finder.py \
  --chain ethereum \
  --token-address 0x6982508145454ce325ddbe47a25d4ec3d2311933 \
  --min-usd 1000 \
  --limit 500 \
  --output-prefix pepe_osint
```

### Solana

```bash
python osint_holder_finder.py \
  --chain solana \
  --token-address DezXAZ8z7PnrnRJjz3wXBoRgixCa6h6kS7QHnX3yNfN \
  --coingecko-id bonk \
  --min-usd 1000 \
  --limit 500 \
  --output-prefix bonk_osint
```

## Output

- `*_osint.csv` — удобно фильтровать вручную.
- `*_osint.json` — полный экспорт.

Рекомендуемый следующий шаг: сортировать по `snapshot_votes`, `opensea_username`, `ens_name` и делать ручную валидацию контактов.

## Notes

- Некоторые API имеют rate limits.
- Для OpenSea можно задать `OPENSEA_API_KEY` для стабильности.
- Это инструмент для lawful/public intelligence и ручного ресерча, не для автоспама.
