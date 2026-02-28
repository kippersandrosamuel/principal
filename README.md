# Conversor NF-e (XML) -> SPED Fiscal (EFD ICMS/IPI)

Projeto inicial para converter **NF-e de entrada** em arquivo **TXT do SPED Fiscal**, seguindo a estrutura oficial do EFD ICMS/IPI para os blocos essenciais de escrituração.

## O que já faz

- Lê XML de NF-e (modelo 55).
- Gera registros:
  - Bloco 0: `0000`, `0001`, `0005`, `0150`, `0190`, `0200`, `0400`, `0450`
  - Bloco C: `C001`, `C100`, `C170`, `C190`, `C990`
  - Bloco 9: `9001`, `9900`, `9990`, `9999`
- Suporta regras de configuração:
  - **Global (todas empresas):** de/para de `CFOP` + `CST`.
  - **Por empresa:** de/para de códigos de produto.

## Estrutura de configuração

Arquivo: `config/rules.json`

- `global_rules.cfop_cst_map`: regras gerais do sistema.
- `company_product_map.<company-id>`: regras específicas da empresa.

## Como executar

```bash
python3 converter_efd.py \
  --xml /caminho/nota_entrada.xml \
  --config config/rules.json \
  --company-id empresa_rs_1 \
  --period 2026-02 \
  --output sped_entrada.txt
```

## Sobre o erro de “não consigo carregar XML”

Se você não consegue enviar o XML por chat, rode localmente no servidor/pasta onde o arquivo está:

1. Copie o XML para uma pasta conhecida (exemplo: `/workspace/principal/exemplos/nota.xml`).
2. Rode o comando com o caminho absoluto no parâmetro `--xml`.
3. Se der erro, valide se o XML é de NF-e com namespace `http://www.portalfiscal.inf.br/nfe`.

## Limitações da versão inicial

- Conversão focada em entrada.
- Não cobre todos os registros opcionais do layout.
- Pode exigir parametrizações fiscais adicionais por cenário contábil.
