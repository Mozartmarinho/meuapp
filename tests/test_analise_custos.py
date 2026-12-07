#!/usr/bin/env python3
"""Análise de custos usa mapa, saídas, acompanhantes, funcionários e preços."""
import json
import os
import sys
import unittest
from datetime import date, timedelta
from unittest.mock import patch

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
os.environ['DATABASE_URL'] = 'sqlite:///:memory:'

from app import create_app  # noqa: E402
from models import db  # noqa: E402
from models_nutricao import (  # noqa: E402
    NutDieta,
    NutEstoqueLocal,
    NutGrupoProduto,
    NutMapaRefeicao,
    NutPaciente,
    NutPrecoDietaTipo,
    NutProduto,
    NutRefeicaoAcompanhante,
    NutRefeicaoFuncionario,
    NutTipoRefeicao,
)
from nutricao_service import relatorio_analise_custos  # noqa: E402


class AnaliseCustosTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app()
        cls.app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///:memory:'
        cls.app.config['TESTING'] = True
        cls.ctx = cls.app.app_context()
        cls.ctx.push()
        db.create_all()

    @classmethod
    def tearDownClass(cls):
        db.session.remove()
        db.drop_all()
        cls.ctx.pop()

    def setUp(self):
        for model in (
            NutMapaRefeicao, NutRefeicaoAcompanhante, NutRefeicaoFuncionario,
            NutPrecoDietaTipo, NutProduto, NutPaciente, NutDieta, NutTipoRefeicao,
            NutGrupoProduto, NutEstoqueLocal,
        ):
            db.session.query(model).delete()
        db.session.commit()

    def test_creditos_debitos_e_saidas(self):
        hoje = date.today()
        dieta = NutDieta(nome='BRANDA CUSTO ZX', categoria='basica', ativo=True)
        tipo = NutTipoRefeicao(nome='Almoço', sigla='ALM', ordem=3, ativo=True)
        db.session.add_all([dieta, tipo])
        db.session.flush()
        db.session.add(NutPrecoDietaTipo(
            dieta_id=dieta.id, tipo_refeicao_id=tipo.id,
            valor_empresa=20, valor_paciente=0, valor_acompanhante=7,
        ))
        estoque = NutEstoqueLocal(nome='MATRIZ ZX', ativo=True)
        grupo = NutGrupoProduto(nome='SUPLEMENTOS ZX', ativo=True)
        db.session.add_all([estoque, grupo])
        db.session.flush()
        db.session.add(NutProduto(
            estoque_id=estoque.id, grupo_id=grupo.id, codigo='SUPZX',
            descricao='SUPLEMENTO CUSTO ZX', preco_medio=12.5, ativo=True,
        ))
        pac = NutPaciente(nome='Paciente Acomp ZX', clinica='CLINICA ACOMP ZX', ativo=True)
        db.session.add(pac)
        db.session.flush()
        db.session.add(NutMapaRefeicao(
            data_refeicao=hoje, nome='Ana ZX', clinica='CLINICA MAPA ZX', leito='1',
            dieta='BRANDA CUSTO ZX', fl_almoco=True, ativo=True,
            suplementos='SUPLEMENTO CUSTO ZX',
            substituicoes=json.dumps({
                'almoco': {'pares': [{'remover': 'FEIJAO', 'adicionar': 'SOPA'}]},
            }),
        ))
        db.session.add(NutMapaRefeicao(
            data_refeicao=hoje, nome='Alta ZX', clinica='CLINICA MAPA ZX', leito='2',
            dieta='BRANDA CUSTO ZX', fl_almoco=True, ativo=False,
            data_saida=hoje, motivo_saida='ALTA',
        ))
        db.session.add(NutMapaRefeicao(
            data_refeicao=hoje, nome='Ja Saiu ZX', clinica='CLINICA MAPA ZX', leito='3',
            dieta='BRANDA CUSTO ZX', fl_almoco=True, ativo=False,
            data_saida=hoje - timedelta(days=1), motivo_saida='ALTA',
        ))
        db.session.add(NutRefeicaoAcompanhante(
            nome_acompanhante='Acomp ZX', paciente_id=pac.id,
            refeicao='BRANDA CUSTO ZX', quantidade=2, data_refeicao=hoje,
            fl_almoco=True, fl_jantar=False, ativo=True,
        ))
        db.session.add(NutRefeicaoFuncionario(
            nome='Func ZX', refeicao='BRANDA CUSTO ZX', quantidade=1,
            data_refeicao=hoje, fl_almoco=True, fl_jantar=False, ativo=True,
        ))
        db.session.commit()

        with patch('nutricao_service.garantir_mapa_do_dia', return_value=0):
            rel = relatorio_analise_custos(hoje, hoje, ordenar='nome')

        self.assertEqual(rel['cards']['creditos'], 86.5)
        self.assertEqual(rel['cards']['debitos'], 12.5)
        self.assertEqual(rel['cards']['saldo'], 74.0)
        self.assertEqual(rel['cards']['refeicoes'], 5)
        self.assertEqual(rel['cards']['saidas'], 1)
        self.assertEqual(rel['evolucao']['labels'], [hoje.strftime('%d/%m')])
        self.assertEqual(rel['evolucao']['pacientes'], [2])
        self.assertEqual(rel['evolucao']['extras'], [3])
        mapa = next(c for c in rel['faturamento_mapa'] if c['clinica'] == 'CLINICA MAPA ZX')
        self.assertEqual(mapa['mapa'], 1)
        self.assertEqual(mapa['saidas'], 1)
        self.assertEqual(rel['substituicoes'][0]['adicionar'], 'SOPA')
        self.assertEqual(rel['substituicoes'][0]['remover'], 'FEIJAO')
        sup = rel['suplementos'][0]
        self.assertEqual(sup['item'], 'SUPLEMENTO CUSTO ZX')
        self.assertEqual(sup['despesa'], 12.5)
        self.assertEqual(sup['receita'], 12.5)
        fontes = {f['fonte']: f['quantidade'] for f in rel['fontes']}
        self.assertEqual(fontes['Paciente'], 3)
        self.assertEqual(fontes['Acompanhante'], 2)
        self.assertEqual(fontes['Funcionário'], 1)

    def test_pagina_nao_usa_numeros_fixos(self):
        html = self.app.test_client().get('/nutricao/relatorios').get_data(as_text=True)
        self.assertEqual(self.app.test_client().get('/nutricao/relatorios').status_code, 200)
        self.assertIn('chartEvolucaoCustos', html)
        self.assertIn('Pacientes', html)
        self.assertIn('/nutricao/api/analise-custos', html)
        self.assertNotIn('142.500', html)
        self.assertNotIn('98.300', html)
