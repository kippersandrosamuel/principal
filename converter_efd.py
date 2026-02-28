#!/usr/bin/env python3
"""Conversor inicial de XML NF-e (entrada) para EFD ICMS/IPI (SPED Fiscal).

Escopo MVP:
- Lê XML NF-e (modelo 55) de entrada.
- Aplica regras de mapeamento CFOP/CST globais e de produtos por empresa.
- Gera TXT SPED com blocos 0, C e 9 essenciais.

Observação: esta versão é um acelerador inicial e pode exigir ajustes fiscais
conforme regras contábeis da empresa.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Dict, List, Optional, Tuple
import xml.etree.ElementTree as ET

NFE_NS = {"nfe": "http://www.portalfiscal.inf.br/nfe"}


def d(value: Optional[str], places: str = "0.01") -> Decimal:
    if not value:
        return Decimal("0.00")
    return Decimal(value).quantize(Decimal(places), rounding=ROUND_HALF_UP)


def only_digits(value: Optional[str]) -> str:
    if not value:
        return ""
    return "".join(ch for ch in value if ch.isdigit())


@dataclass
class Item:
    num_item: int
    cod_item: str
    descr: str
    ncm: str
    cfop: str
    unid: str
    qtd: Decimal
    vl_item: Decimal
    cst_icms: str
    aliq_icms: Decimal
    vl_bc_icms: Decimal
    vl_icms: Decimal


@dataclass
class Nota:
    chave: str
    numero: str
    serie: str
    data_emissao: str
    data_entrada: str
    vl_total: Decimal
    emitente_cnpj: str
    emitente_nome: str
    emitente_ie: str
    emitente_uf: str
    ind_pgto: str
    items: List[Item]


class NFToEFDConverter:
    def __init__(self, config: Dict):
        self.config = config

    def parse_xml(self, xml_path: Path, company_id: str) -> Nota:
        tree = ET.parse(xml_path)
        root = tree.getroot()

        inf_nfe = root.find(".//nfe:infNFe", NFE_NS)
        if inf_nfe is None:
            raise ValueError("XML inválido: tag infNFe não encontrada.")

        ide = inf_nfe.find("nfe:ide", NFE_NS)
        emit = inf_nfe.find("nfe:emit", NFE_NS)
        total = inf_nfe.find("nfe:total/nfe:ICMSTot", NFE_NS)

        if ide is None or emit is None or total is None:
            raise ValueError("XML inválido: ide/emit/total ausentes.")

        chave = inf_nfe.attrib.get("Id", "").replace("NFe", "")
        numero = (ide.findtext("nfe:nNF", default="", namespaces=NFE_NS) or "").strip()
        serie = (ide.findtext("nfe:serie", default="", namespaces=NFE_NS) or "").strip()
        dh_emi = ide.findtext("nfe:dhEmi", default="", namespaces=NFE_NS) or ""
        d_emi = ide.findtext("nfe:dEmi", default="", namespaces=NFE_NS) or ""
        d_ent = ide.findtext("nfe:dhSaiEnt", default="", namespaces=NFE_NS) or ""

        data_emissao = self._normalize_date(dh_emi or d_emi)
        data_entrada = self._normalize_date(d_ent or dh_emi or d_emi)

        emitente_cnpj = only_digits(emit.findtext("nfe:CNPJ", default="", namespaces=NFE_NS))
        emitente_nome = (emit.findtext("nfe:xNome", default="", namespaces=NFE_NS) or "").strip()
        emitente_ie = (emit.findtext("nfe:IE", default="", namespaces=NFE_NS) or "").strip()
        emitente_uf = (emit.findtext("nfe:enderEmit/nfe:UF", default="", namespaces=NFE_NS) or "").strip()

        ind_pag = (ide.findtext("nfe:indPag", default="0", namespaces=NFE_NS) or "0").strip()
        vl_total = d(total.findtext("nfe:vNF", default="0", namespaces=NFE_NS))

        items: List[Item] = []
        for idx, det in enumerate(inf_nfe.findall("nfe:det", NFE_NS), start=1):
            prod = det.find("nfe:prod", NFE_NS)
            imposto = det.find("nfe:imposto", NFE_NS)
            if prod is None or imposto is None:
                continue

            c_prod = (prod.findtext("nfe:cProd", default="", namespaces=NFE_NS) or "").strip()
            mapped_c_prod = self._map_product_code(company_id, c_prod)

            cfop_xml = (prod.findtext("nfe:CFOP", default="", namespaces=NFE_NS) or "").strip()
            cst_xml, aliq_icms, vbc_icms, vicms = self._extract_icms(imposto)
            cfop, cst_icms = self._map_cfop_cst(cfop_xml, cst_xml)

            item = Item(
                num_item=idx,
                cod_item=mapped_c_prod or c_prod,
                descr=(prod.findtext("nfe:xProd", default="", namespaces=NFE_NS) or "").strip(),
                ncm=(prod.findtext("nfe:NCM", default="", namespaces=NFE_NS) or "").strip(),
                cfop=cfop,
                unid=(prod.findtext("nfe:uCom", default="UN", namespaces=NFE_NS) or "UN").strip(),
                qtd=d(prod.findtext("nfe:qCom", default="0", namespaces=NFE_NS), places="0.000"),
                vl_item=d(prod.findtext("nfe:vProd", default="0", namespaces=NFE_NS)),
                cst_icms=cst_icms,
                aliq_icms=aliq_icms,
                vl_bc_icms=vbc_icms,
                vl_icms=vicms,
            )
            items.append(item)

        return Nota(
            chave=chave,
            numero=numero,
            serie=serie,
            data_emissao=data_emissao,
            data_entrada=data_entrada,
            vl_total=vl_total,
            emitente_cnpj=emitente_cnpj,
            emitente_nome=emitente_nome,
            emitente_ie=emitente_ie,
            emitente_uf=emitente_uf,
            ind_pgto=ind_pag,
            items=items,
        )

    def generate_efd(self, nota: Nota, output_path: Path, period: str) -> None:
        company = self.config["company"]
        lines: List[str] = []

        counters: Dict[str, int] = {}

        def add(reg: str, *fields: str) -> None:
            line = "|" + "|".join([reg, *fields]) + "|"
            lines.append(line)
            counters[reg] = counters.get(reg, 0) + 1

        ini, fim = self._period_dates(period)

        add("0000", "015", ini, fim, company["name"], company["cnpj"], company.get("uf", "RS"), company.get("ie", ""), "", "1")
        add("0001", "0")
        add("0005", "", company.get("address", ""), company.get("number", ""), "", company.get("district", ""), company.get("city_code", ""), company.get("city", ""), company.get("cep", ""), company.get("phone", ""), "", "")

        participant_code = f"FORN{nota.emitente_cnpj[-8:]}"
        add("0150", participant_code, nota.emitente_nome, "1058", nota.emitente_cnpj, "", nota.emitente_ie, "", nota.emitente_uf, "")

        units = sorted({it.unid for it in nota.items if it.unid})
        for u in units:
            add("0190", u, u)

        for it in nota.items:
            add("0200", it.cod_item, it.descr, "", it.ncm, "", it.unid, "00", "")

        add("0400", "5102", "Operação tributada")
        add("0450", "OBS1", "Lançamento automático por conversor XML->EFD")

        add("C001", "0")
        add(
            "C100",
            "0",
            "0",
            participant_code,
            "55",
            "00",
            "0",
            nota.numero,
            nota.chave,
            nota.data_emissao,
            nota.data_entrada,
            self._money(nota.vl_total),
            "0",
            "0",
            "0",
            "0",
            self._money(nota.vl_total),
            "1",
            "0",
            "",
            "",
            "",
            "",
            "",
            "",
            "",
            "",
            "",
            nota.serie,
            "",
            "",
            "",
            "",
            "",
        )

        for it in nota.items:
            add(
                "C170",
                str(it.num_item),
                it.cod_item,
                it.descr,
                self._qty(it.qtd),
                it.unid,
                self._money(it.vl_item),
                "0",
                "0",
                "0",
                "",
                it.cfop,
                "",
                it.cst_icms,
                self._money(it.vl_bc_icms),
                self._money(it.aliq_icms),
                self._money(it.vl_icms),
                "0",
                "0",
                "0",
                "0",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
            )

        for cst, cfop, aliq, vbc, vicms in self._group_c190(nota.items):
            add("C190", cst, cfop, self._money(aliq), self._money(vbc), self._money(vicms), "0", "0", "0", "")

        add("C990", str(counters.get("C001", 0) + counters.get("C100", 0) + counters.get("C170", 0) + counters.get("C190", 0) + 2))

        add("9001", "0")
        for reg, qty in sorted(counters.items()):
            add("9900", reg, str(qty))
        add("9900", "9001", "1")
        add("9900", "9900", str(counters.get("9900", 0) + 1))
        add("9990", str(counters.get("9001", 0) + counters.get("9900", 0) + 2))
        add("9999", str(len(lines) + 1))

        output_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def _extract_icms(self, imposto: ET.Element) -> Tuple[str, Decimal, Decimal, Decimal]:
        icms = imposto.find("nfe:ICMS", NFE_NS)
        if icms is None:
            return "000", Decimal("0.00"), Decimal("0.00"), Decimal("0.00")

        child = next(iter(icms), None)
        if child is None:
            return "000", Decimal("0.00"), Decimal("0.00"), Decimal("0.00")

        cst = (child.findtext("nfe:CST", default="", namespaces=NFE_NS) or child.findtext("nfe:CSOSN", default="", namespaces=NFE_NS) or "000").strip()
        p_icms = d(child.findtext("nfe:pICMS", default="0", namespaces=NFE_NS))
        vbc = d(child.findtext("nfe:vBC", default="0", namespaces=NFE_NS))
        vicms = d(child.findtext("nfe:vICMS", default="0", namespaces=NFE_NS))
        return cst.zfill(3), p_icms, vbc, vicms

    def _map_cfop_cst(self, cfop_xml: str, cst_xml: str) -> Tuple[str, str]:
        rules = self.config.get("global_rules", {}).get("cfop_cst_map", [])
        for rule in rules:
            if rule.get("from_cfop") == cfop_xml and rule.get("from_cst") == cst_xml:
                return rule.get("to_cfop", cfop_xml), rule.get("to_cst", cst_xml)
        return cfop_xml, cst_xml

    def _map_product_code(self, company_id: str, original_code: str) -> str:
        companies = self.config.get("company_product_map", {})
        company_map = companies.get(company_id, {})
        return company_map.get(original_code, original_code)

    def _group_c190(self, items: List[Item]) -> List[Tuple[str, str, Decimal, Decimal, Decimal]]:
        buckets: Dict[Tuple[str, str, Decimal], Tuple[Decimal, Decimal]] = {}
        for it in items:
            key = (it.cst_icms, it.cfop, it.aliq_icms)
            base, icms = buckets.get(key, (Decimal("0.00"), Decimal("0.00")))
            buckets[key] = (base + it.vl_bc_icms, icms + it.vl_icms)

        out = []
        for (cst, cfop, aliq), (base, icms) in sorted(buckets.items()):
            out.append((cst, cfop, aliq, base, icms))
        return out

    @staticmethod
    def _normalize_date(value: str) -> str:
        if not value:
            return ""
        value = value.strip()
        if "T" in value:
            return value.split("T", 1)[0].replace("-", "")
        return value.replace("-", "")

    @staticmethod
    def _period_dates(period: str) -> Tuple[str, str]:
        year, month = period.split("-")
        first = dt.date(int(year), int(month), 1)
        if int(month) == 12:
            nxt = dt.date(int(year) + 1, 1, 1)
        else:
            nxt = dt.date(int(year), int(month) + 1, 1)
        last = nxt - dt.timedelta(days=1)
        return first.strftime("%d%m%Y"), last.strftime("%d%m%Y")

    @staticmethod
    def _money(value: Decimal) -> str:
        return f"{value.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):f}"

    @staticmethod
    def _qty(value: Decimal) -> str:
        return f"{value.quantize(Decimal('0.000'), rounding=ROUND_HALF_UP):f}"


def load_config(path: Path) -> Dict:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def main() -> None:
    parser = argparse.ArgumentParser(description="Conversor XML NF-e para EFD ICMS/IPI (entrada)")
    parser.add_argument("--xml", required=True, help="Caminho do XML da NF-e")
    parser.add_argument("--config", default="config/rules.json", help="Arquivo JSON com regras")
    parser.add_argument("--company-id", required=True, help="Identificador da empresa no arquivo de regras")
    parser.add_argument("--period", required=True, help="Período AAAA-MM")
    parser.add_argument("--output", default="saida_sped.txt", help="Arquivo TXT de saída")

    args = parser.parse_args()

    config = load_config(Path(args.config))
    converter = NFToEFDConverter(config=config)
    nota = converter.parse_xml(Path(args.xml), args.company_id)
    converter.generate_efd(nota, Path(args.output), args.period)

    print(f"SPED gerado com sucesso: {args.output}")


if __name__ == "__main__":
    main()
