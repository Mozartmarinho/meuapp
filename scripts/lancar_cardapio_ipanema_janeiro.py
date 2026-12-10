#!/usr/bin/env python3
"""Lança o cardápio de janeiro/2027 só no Hospital Federal de Ipanema.

O cardápio do paciente já estava neste hospital, numerado como dia do mês.
Ipanema gira por semana (ciclo de 4 semanas a partir de 04/01/2027). Este
script reposiciona essas linhas no ciclo e grava o cardápio do servidor na
dieta do acompanhante. O cadastro de Bonsucesso não é alterado.
"""
from __future__ import annotations

import re
import sys
import unicodedata
import zipfile
from datetime import date, timedelta
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import create_app  # noqa: E402
from models import db  # noqa: E402
from models_nutricao import NutCardapio, NutDieta  # noqa: E402
from nutricao_service import (  # noqa: E402
    dia_semana_do_slot,
    invalidar_cache_cardapios,
    slot_ciclo_cardapio,
)
from nutricao_tenant import HFB_NOME, HFI_NOME  # noqa: E402

SERVIDOR_DOCX = Path('/home/administrador/Transferências/CARDÁPIO SERVIDOR JANEIRO 27.docx')
W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
HR_FLAGS = (
    'hr_desjejum', 'hr_colacao', 'hr_almoco', 'hr_merenda', 'hr_jantar', 'hr_ceia',
)
# O cadastro antigo começa no domingo 24/01 e segue semanas de domingo a sábado.
DOMINGOS_ANTIGOS = (
    date(2027, 1, 24),
    date(2027, 1, 3),
    date(2027, 1, 10),
    date(2027, 1, 17),
)
CHAVE_LINHA = {
    'SALADA': 'salada',
    'SALADAS': 'salada',
    'PRATO PRINCIPAL': 'prato',
    'OPCAO': 'opcao',
    'GUARNICAO': 'guarnicao',
    'ACOMPANHAMENTO': 'acompanhamento',
    'SUCO': 'suco',
    'SOBREMESA': 'sobremesa',
    'FRUTA': 'fruta',
    'FURTA': 'fruta',
    'SOPA': 'sopa',
}


def _sem_acento(texto):
    base = unicodedata.normalize('NFKD', texto or '')
    return ''.join(c for c in base if not unicodedata.combining(c))


def _norm_label(texto):
    return re.sub(r'\s+', ' ', _sem_acento(texto)).strip().upper()


def _limpa(texto, limite=255):
    texto = re.sub(r'\s+', ' ', texto or '').strip(' -')
    texto = re.sub(r'\s+\)', ')', texto)
    if texto.count(')') > texto.count('('):
        texto = texto.replace(')', '').strip()
    if len(texto) > limite:
        texto = texto[:limite].rstrip()
    return texto


def _tabelas(path):
    root = ET.fromstring(zipfile.ZipFile(path).read('word/document.xml'))
    body = root.find(f'{W}body')
    tabelas = []
    for child in list(body):
        if child.tag != f'{W}tbl':
            continue
        linhas = []
        for tr in child.findall(f'{W}tr'):
            celulas = []
            for tc in tr.findall(f'{W}tc'):
                partes = [t.text or '' for t in tc.iter(f'{W}t')]
                celulas.append(re.sub(r'\s+', ' ', ''.join(partes)).strip())
            linhas.append(celulas)
        tabelas.append(linhas)
    return tabelas


def _datas_janeiro(texto):
    return [date(2027, 1, int(dia)) for dia in re.findall(r'(\d{1,2})/01', texto or '')]


def _data_do_dia_antigo(dia_mes):
    base = (int(dia_mes) - 1) % 28
    return DOMINGOS_ANTIGOS[base // 7] + timedelta(days=base % 7)


def _chave_linha(row):
    return (
        row.dieta_id or (row.dieta or ''),
        row.tipo or '',
        tuple(bool(getattr(row, hr)) for hr in HR_FLAGS),
    )


def _assinatura(row):
    return tuple((getattr(row, f'item_{i}') or '').strip() for i in range(1, 11))


def _cliente_id(nome):
    from models import Cliente
    cli = Cliente.query.filter(Cliente.nome.ilike(nome)).one()
    return cli.id


def reposicionar_cardapio_paciente(ipanema_id):
    """Move o cardápio já lançado do índice mensal para o ciclo de 4 semanas."""
    marca = (
        NutCardapio.query.filter_by(
            cliente_id=ipanema_id, dieta='BRANDA', dia_mes=2, hr_almoco=True, ativo=True,
        ).first()
    )
    if marca is None or 'CHURRASCO' not in (marca.item_3 or '').upper():
        print('Cardápio do paciente já está no ciclo semanal.')
        return 0

    conferencias = (
        (2, 'CHURRASCO'),
        (9, 'BOB'),
        (16, 'PEIXE'),
        (23, 'CUBO'),
    )
    for dia, trecho in conferencias:
        row = NutCardapio.query.filter_by(
            cliente_id=ipanema_id, dieta='BRANDA', dia_mes=dia, hr_almoco=True, ativo=True,
        ).first()
        texto = (row.item_3 or '').upper() if row else ''
        if trecho not in texto:
            raise SystemExit(f'Cardápio de Ipanema no dia {dia} não confere ({texto!r}). Nada foi alterado.')

    linhas = NutCardapio.query.filter_by(cliente_id=ipanema_id).all()
    por_posicao = {}
    for row in linhas:
        por_posicao.setdefault((row.dia_mes, _chave_linha(row)), []).append(row)

    apagadas = 0
    for dia_extra, dia_gemeo in ((29, 1), (30, 2)):
        for chave, grupo in list(por_posicao.items()):
            if chave[0] != dia_extra:
                continue
            gemeos = por_posicao.get((dia_gemeo, chave[1]), [])
            for row in grupo:
                if not gemeos or any(_assinatura(row) != _assinatura(g) for g in gemeos):
                    raise SystemExit(
                        f'Linha extra dia {dia_extra} ({row.dieta}) difere do dia {dia_gemeo}. Nada foi alterado.'
                    )
                db.session.delete(row)
                apagadas += 1

    db.session.flush()
    movidas = 0
    for row in linhas:
        if row.dia_mes not in range(1, 29):
            continue
        slot = slot_ciclo_cardapio(_data_do_dia_antigo(row.dia_mes))
        row.dia_mes = slot
        row.dia_semana = dia_semana_do_slot(slot)
        movidas += 1
    print(f'Cardápio do paciente reposicionado: {movidas} linhas, {apagadas} repetições do dia 29/30 removidas.')
    return movidas


def _itens_refeicao(campos, jantar):
    return {
        'acompanhamento': campos.get('acompanhamento') or '',
        'prato_base': campos.get('prato') or '',
        'proteina_opcional': campos.get('opcao') or '',
        'guarnicao': campos.get('guarnicao') or '',
        'docinho_salada': '' if jantar else (campos.get('salada') or ''),
        'sobremesa': campos.get('sobremesa') or '',
        'fruta': campos.get('fruta') or '',
        'suco': campos.get('suco') or '',
        'vitamina_suco': campos.get('sopa') or '' if jantar else '',
        'outros': campos.get('salada') or '' if jantar else '',
    }


def ler_cardapio_servidor(path):
    tabelas = _tabelas(path)
    if tabelas and len(tabelas[-1]) == 1:
        tabelas[-2].extend(tabelas[-1])
        tabelas = tabelas[:-1]
    por_slot = {}
    for rows in tabelas:
        refeicao = 'almoco'
        colunas = []
        for indice, celula in enumerate(rows[0][1:], start=1):
            datas = _datas_janeiro(celula)
            if not datas:
                raise SystemExit(f'Cabeçalho sem data de janeiro: {celula!r}')
            slots = {slot_ciclo_cardapio(dia) for dia in datas}
            if len(slots) != 1:
                raise SystemExit(f'Datas da mesma coluna caem em semanas diferentes: {celula}')
            colunas.append((indice, slots.pop()))
        for row in rows[1:]:
            rotulo = _norm_label(row[0] if row else '')
            if rotulo.startswith('JANTAR'):
                refeicao = 'jantar'
                continue
            chave = CHAVE_LINHA.get(rotulo)
            if not chave:
                continue
            for indice, slot in colunas:
                texto = _limpa(row[indice] if indice < len(row) else '')
                destino = por_slot.setdefault(slot, {'almoco': {}, 'jantar': {}})
                if texto:
                    destino[refeicao][chave] = texto
    if len(por_slot) != 28:
        raise SystemExit(f'Esperava 28 dias no ciclo do servidor, veio {len(por_slot)}.')
    return por_slot


def gravar_cardapio_acompanhante(ipanema_id, por_slot):
    dieta = NutDieta.query.filter_by(cliente_id=ipanema_id, nome='ACOMP NORMAL').one()
    existentes = NutCardapio.query.filter_by(cliente_id=ipanema_id, dieta_id=dieta.id).all()
    for row in existentes:
        db.session.delete(row)
    db.session.flush()
    criadas = 0
    for slot, refeicoes in sorted(por_slot.items()):
        for nome_ref, jantar in (('almoco', False), ('jantar', True)):
            campos = refeicoes.get(nome_ref) or {}
            if not any(campos.values()):
                raise SystemExit(f'Servidor sem itens no slot {slot} {nome_ref}.')
            row = NutCardapio(
                cliente_id=ipanema_id,
                tipo='grandes',
                grupo_cardapio='PRINCIPAL',
                dia_mes=slot,
                dia_semana=dia_semana_do_slot(slot),
                dieta=dieta.nome,
                dieta_id=dieta.id,
                hr_almoco=not jantar,
                hr_jantar=jantar,
                ativo=True,
                usuario_alteracao='cardapio janeiro 27',
            )
            row.set_itens(_itens_refeicao(campos, jantar))
            db.session.add(row)
            criadas += 1
    print(f'Cardápio do servidor/acompanhante: {criadas} linhas em {dieta.nome}.')
    return criadas


def main():
    app = create_app()
    with app.app_context():
        ipanema_id = _cliente_id(HFI_NOME)
        bonsucesso_id = _cliente_id(HFB_NOME)
        antes = NutCardapio.query.filter_by(cliente_id=bonsucesso_id).count()
        reposicionar_cardapio_paciente(ipanema_id)
        gravar_cardapio_acompanhante(ipanema_id, ler_cardapio_servidor(SERVIDOR_DOCX))
        db.session.flush()
        depois = NutCardapio.query.filter_by(cliente_id=bonsucesso_id).count()
        if antes != depois:
            db.session.rollback()
            raise SystemExit(f'Bonsucesso mudou de {antes} para {depois} cardápios. Gravação desfeita.')
        segunda = NutCardapio.query.filter_by(
            cliente_id=ipanema_id, dieta='BRANDA', dia_mes=22, hr_almoco=True,
        ).one()
        if 'CHURRASCO' not in (segunda.item_3 or '').upper():
            db.session.rollback()
            raise SystemExit('Segunda 25/01 não ficou com o churrasco. Gravação desfeita.')
        acomp = NutCardapio.query.filter_by(
            cliente_id=ipanema_id, dieta='ACOMP NORMAL', dia_mes=22, hr_almoco=True,
        ).one()
        if 'LOMBO' not in (acomp.item_2 or '').upper():
            db.session.rollback()
            raise SystemExit('Almoço do acompanhante em 25/01 não ficou com o lombo. Gravação desfeita.')
        db.session.commit()
        invalidar_cache_cardapios()
        print(f'Bonsucesso permanece com {depois} cardápios.')
        print(f'Ipanema BRANDA 25/01 almoço: {segunda.item_3}')
        print(f'Ipanema ACOMP 25/01 almoço: {acomp.item_2} / {acomp.item_3}')


if __name__ == '__main__':
    main()
